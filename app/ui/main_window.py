"""Main PySide6 desktop window for LT-AIPortrait-Bridge."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from PySide6.QtCore import QRegularExpression, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from app.config_store import ConfigStore, DEFAULT_BASE_PROMPT
from app.image_backends import get_provider_capabilities
from app.lt_enums import femininity_descriptor, format_gender_identity, format_subspecies
from app.models import CharacterRecord, ParsedSave, SaveFileInfo
from app.png_metadata import GenerationMetadata, read_image_metadata
from app.portrait_manager import (
    character_has_portraits,
    classify_portrait_filename,
    delete_single_portrait,
    determine_portrait_filename_parts,
    get_characters_with_portraits,
    list_character_portraits,
    resolve_character_portrait_dir,
)
from app.prompt_builder import (
    apply_quality_placement,
    build_direct_prompt,
    build_disambiguation_summary,
    build_llm_messages,
    build_llm_variant_rewrite_messages,
    character_has_body_clothing,
    check_genital_visibility,
    make_naked_character_copy,
)
from app.save_parser import infer_game_folder_from_save, scan_save_files
from app.ui.png_info_dialog import PngInfoDialog
from app.ui.prompt_review_dialog import CustomOutfitPromptDialog, PromptReviewDialog
from app.ui.settings_dialog import SettingsDialog
from app.ui.workers import ImageGenWorker, LlmRefineWorker, SaveParseWorker


PORTRAIT_INDICATOR_ICON = "🖼️"


class MainWindow(QMainWindow):
    """Primary desktop interface combining save browser, character disambiguation, prompt builder, and portrait gallery."""

    def __init__(self, config: ConfigStore) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle("LT-AIPortrait-Bridge — Lilith's Throne Portrait Generator")
        self.resize(1380, 860)

        self._save_files: List[SaveFileInfo] = []
        self._parsed_save: Optional[ParsedSave] = None
        self._filtered_chars: List[CharacterRecord] = []
        self._selected_char: Optional[CharacterRecord] = None
        self._active_portrait_dir: Optional[Path] = None
        self._chars_with_portraits: Set[str] = set()
        self._all_gallery_files: List[Path] = []
        self._gallery_files: List[Path] = []
        self._parse_worker: Optional[SaveParseWorker] = None
        self._llm_worker: Optional[LlmRefineWorker] = None
        self._img_worker: Optional[ImageGenWorker] = None
        self._last_prompt_source = "Direct"
        self._last_gen_positive = ""
        self._last_gen_negative = ""
        self._last_gen_overrides: Dict[str, Any] = {}
        self._pending_review_negative: Optional[str] = None
        self._pending_review_overrides: Optional[Dict[str, Any]] = None
        self._pending_clothing_label: Optional[str] = None
        self._pending_variant_context: Optional[Dict[str, Any]] = None
        self._last_workflow_retry_fn = self._start_prompt_workflow

        self._build_ui()
        self._load_controls_from_config()
        self._initial_scan()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 6)
        root.setSpacing(8)

        # --- Top Save Bar ---
        save_bar = QGroupBox("Save File & Game Folder")
        sb = QHBoxLayout(save_bar)

        self.save_combo = QComboBox()
        self.save_combo.setMinimumWidth(340)
        self.save_combo.setToolTip("Automatically selects the most recently modified save when scanning.")
        self.refresh_saves_btn = QPushButton("Refresh")
        self.browse_folder_btn = QPushButton("Select Save / Game Folder")
        self.browse_file_btn = QPushButton("Open Save XML...")
        self.game_id_badge = QLabel("Game ID: —")
        self.game_id_badge.setObjectName("badgeLabel")
        self.settings_btn = QPushButton("Settings")

        sb.addWidget(QLabel("Save:"))
        sb.addWidget(self.save_combo, stretch=2)
        sb.addWidget(self.refresh_saves_btn)
        sb.addWidget(self.browse_folder_btn)
        sb.addWidget(self.browse_file_btn)
        sb.addWidget(self.game_id_badge)
        sb.addWidget(self.settings_btn)
        root.addWidget(save_bar)

        # --- 3-Column Splitter ---
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        # LEFT: Character search & list
        left_panel = QWidget()
        lv = QVBoxLayout(left_panel)
        lv.setContentsMargins(0, 0, 4, 0)
        char_group = QGroupBox("Characters")
        cg = QVBoxLayout(char_group)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search by name, ID, race, trait, outfit...")
        self.search_edit.setClearButtonEnabled(True)

        char_hdr_row = QHBoxLayout()
        char_hdr_row.setContentsMargins(0, 0, 0, 0)
        self.char_count_label = QLabel("No save loaded.")
        self.char_count_label.setObjectName("mutedLabel")
        self.hide_unique_chk = QCheckBox("Hide Unique")
        self.hide_unique_chk.setToolTip(
            "Hide pre-made unique NPCs (IDs starting with '-1,') from the character list."
        )
        char_hdr_row.addWidget(self.char_count_label, stretch=1)
        char_hdr_row.addWidget(self.hide_unique_chk)

        self.char_list = QListWidget()
        cg.addWidget(self.search_edit)
        cg.addLayout(char_hdr_row)
        cg.addWidget(self.char_list, stretch=1)
        lv.addWidget(char_group)
        splitter.addWidget(left_panel)

        # CENTER: Disambiguation metadata + prompt controls
        center_panel = QWidget()
        cv = QVBoxLayout(center_panel)
        cv.setContentsMargins(4, 0, 4, 0)

        details_group = QGroupBox("Character Disambiguation Details")
        dg = QVBoxLayout(details_group)
        self.details_text = QPlainTextEdit()
        self.details_text.setReadOnly(True)
        self.details_text.setPlaceholderText("Select a character from the list to inspect ID, race, appearance, and equipped clothing.")
        self.details_text.setMinimumHeight(210)
        dg.addWidget(self.details_text)
        cv.addWidget(details_group, stretch=2)

        prompt_group = QGroupBox("Prompt Generation Controls")
        pg = QVBoxLayout(prompt_group)

        top_opts = QHBoxLayout()
        self.llm_toggle = QCheckBox("Use Local LLM Prompt Refinement")
        self.llm_toggle.setToolTip("When OFF, builds the prompt directly in code using the same priority order and style rules.")
        top_opts.addWidget(self.llm_toggle)
        top_opts.addStretch()
        self.backend_badge = QLabel("Image Backend: ComfyUI")
        self.backend_badge.setObjectName("badgeLabel")
        top_opts.addWidget(self.backend_badge)
        pg.addLayout(top_opts)

        pf = QFormLayout()
        self.style_combo = QComboBox()
        pf.addRow("Prompt Style:", self.style_combo)

        qa_row = QHBoxLayout()
        self.qa_edit = QLineEdit()
        self.qa_edit.setPlaceholderText("Blank = ask LLM to add quality/art-style tags (fallback instruction)")
        self.qa_placement_combo = QComboBox()
        self.qa_placement_combo.addItem("Prefix", "prefix")
        self.qa_placement_combo.addItem("Postfix", "postfix")
        self.qa_placement_combo.setMaximumWidth(100)
        qa_row.addWidget(self.qa_edit, stretch=1)
        qa_row.addWidget(self.qa_placement_combo)
        pf.addRow("Quality & Art Style:", qa_row)

        cloth_mode_row = QHBoxLayout()
        self.cloth_equipped_rb = QRadioButton("Equipped Clothes")
        self.cloth_custom_rb = QRadioButton("Custom Clothes (skip equipped)")
        self.cloth_btn_group = QButtonGroup(self)
        self.cloth_btn_group.addButton(self.cloth_equipped_rb)
        self.cloth_btn_group.addButton(self.cloth_custom_rb)
        self.cloth_equipped_rb.setChecked(True)
        cloth_mode_row.addWidget(self.cloth_equipped_rb)
        cloth_mode_row.addWidget(self.cloth_custom_rb)
        cloth_mode_row.addStretch()
        pf.addRow("Clothing Mode:", cloth_mode_row)

        self.custom_clothes_edit = QLineEdit()
        self.custom_clothes_edit.setPlaceholderText("e.g., tavern apron over a white linen blouse, leather boots")
        self.custom_clothes_edit.setEnabled(False)
        pf.addRow("Custom Outfit:", self.custom_clothes_edit)

        toggles_row = QHBoxLayout()
        self.include_genitals_chk = QCheckBox("Include Exposed Genitals in Prompts")
        self.include_genitals_chk.setToolTip(
            "When ON, includes penis/vagina anatomy ONLY if uncovered/exposed by equipped clothing "
            "(or displaced garment states) and visible in the portrait."
        )
        self.include_weapons_chk = QCheckBox("Include Equipped Weapons")
        self.include_weapons_chk.setToolTip(
            "When ON, includes the character's equipped weapons alongside appearance and clothing."
        )
        toggles_row.addWidget(self.include_genitals_chk)
        toggles_row.addSpacing(12)
        toggles_row.addWidget(self.include_weapons_chk)
        toggles_row.addStretch()
        pf.addRow("", toggles_row)

        self.extra_notes_edit = QLineEdit()
        self.extra_notes_edit.setPlaceholderText("Optional pose, lighting, or expression notes...")
        pf.addRow("Extra Notes:", self.extra_notes_edit)

        self.neg_prompt_edit = QLineEdit()
        pf.addRow("Negative Prompt:", self.neg_prompt_edit)
        pg.addLayout(pf)

        action_row = QHBoxLayout()
        self.generate_btn = QPushButton("Build Prompt && Review / Generate Portrait")
        self.generate_btn.setObjectName("primaryButton")
        self.generate_btn.setEnabled(False)
        self.edit_base_btn = QPushButton("Edit Base Prompt / Styles...")
        action_row.addWidget(self.edit_base_btn)
        action_row.addStretch()
        action_row.addWidget(self.generate_btn)
        pg.addLayout(action_row)

        cv.addWidget(prompt_group, stretch=2)
        splitter.addWidget(center_panel)

        # RIGHT: Portrait Gallery
        right_panel = QWidget()
        rv = QVBoxLayout(right_panel)
        rv.setContentsMargins(4, 0, 0, 0)
        gal_group = QGroupBox("Character Portrait Gallery")
        gg = QVBoxLayout(gal_group)

        # Header row: folder path on left, compact numeric Seed Override + Reuse Seed button on top-right
        gal_top_row = QHBoxLayout()
        gal_top_row.setSpacing(6)
        self.folder_label = QLabel("Folder: —")
        self.folder_label.setObjectName("mutedLabel")
        self.folder_label.setWordWrap(True)

        self.seed_override_edit = QLineEdit()
        self.seed_override_edit.setPlaceholderText("seed override")
        self.seed_override_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"^\d*$"), self)
        )
        self.seed_override_edit.setFixedWidth(122)
        self.seed_override_edit.setToolTip(
            "Seed override — takes priority over the configured generation seed for the next image "
            "whenever this field is not empty. Leave empty to use your Settings seed."
        )

        self.reuse_seed_btn = QPushButton("↻")
        self.reuse_seed_btn.setFixedSize(30, 28)
        self.reuse_seed_btn.setStyleSheet(
            "QPushButton { padding: 0px; font-size: 16px; font-weight: bold; }"
        )
        self.reuse_seed_btn.setToolTip("Reuse Seed from selected picture.")

        gal_top_row.addWidget(self.folder_label, stretch=1)
        gal_top_row.addWidget(self.seed_override_edit)
        gal_top_row.addWidget(self.reuse_seed_btn)
        gg.addLayout(gal_top_row)

        self.preview_label = QLabel("No portrait selected")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(280, 340)
        self.preview_label.setStyleSheet(
            "background-color: #14161b; border: 1px solid #2d323e; border-radius: 5px; color: #7c8599;"
        )
        gg.addWidget(self.preview_label, stretch=3)

        self.gallery_tabs = QTabBar()
        self.gallery_tabs.setExpanding(False)
        self.gallery_tabs.setDrawBase(False)
        for tab_label, tab_key in (
            ("All", "all"),
            ("Clothed", "clothed"),
            ("Partial", "partial"),
            ("Naked", "naked"),
        ):
            t_idx = self.gallery_tabs.addTab(tab_label)
            self.gallery_tabs.setTabData(t_idx, tab_key)
        gg.addWidget(self.gallery_tabs)

        self.gallery_list = QListWidget()
        self.gallery_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.gallery_list.setIconSize(QSize(78, 108))
        self.gallery_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.gallery_list.setMovement(QListWidget.Movement.Static)
        self.gallery_list.setMinimumHeight(140)
        self.gallery_list.setSpacing(6)
        gg.addWidget(self.gallery_list, stretch=1)

        g_btns_top = QHBoxLayout()
        self.refresh_gal_btn = QPushButton("Refresh")
        self.png_info_btn = QPushButton("PNG Info")
        self.png_info_btn.setToolTip("View saved prompt, seed, and generation parameters from the selected image.")
        self.variant_btn = QPushButton("Create Nude Variant")
        self.variant_btn.setToolTip(
            "Create a nude variant (from the selected portrait's seed/structure, "
            "or a fresh nude portrait if no image is selected)."
        )
        self.png_info_btn.setEnabled(False)
        self.variant_btn.setEnabled(False)
        g_btns_top.addWidget(self.refresh_gal_btn)
        g_btns_top.addWidget(self.png_info_btn)
        g_btns_top.addWidget(self.variant_btn)
        g_btns_top.addStretch()
        gg.addLayout(g_btns_top)

        g_btns_bottom = QHBoxLayout()
        self.open_folder_btn = QPushButton("Open Folder")
        self.delete_img_btn = QPushButton("Delete Image")
        self.delete_img_btn.setObjectName("dangerButton")
        self.delete_img_btn.setEnabled(False)
        self.open_folder_btn.setEnabled(False)
        g_btns_bottom.addWidget(self.open_folder_btn)
        g_btns_bottom.addStretch()
        g_btns_bottom.addWidget(self.delete_img_btn)
        gg.addLayout(g_btns_bottom)

        rv.addWidget(gal_group)
        splitter.addWidget(right_panel)

        splitter.setSizes([310, 620, 410])

        # --- Signal wiring ---
        self.refresh_saves_btn.clicked.connect(self._scan_configured_folder)
        self.browse_folder_btn.clicked.connect(self._choose_save_or_game_folder)
        self.browse_file_btn.clicked.connect(self._open_single_save_file)
        self.save_combo.currentIndexChanged.connect(self._on_save_combo_changed)
        self.settings_btn.clicked.connect(self._open_settings)
        self.edit_base_btn.clicked.connect(self._open_settings)

        self.search_edit.textChanged.connect(self._apply_character_filter)
        self.hide_unique_chk.toggled.connect(self._apply_character_filter)
        self.char_list.currentRowChanged.connect(self._on_character_selected)

        self.cloth_custom_rb.toggled.connect(self._on_clothing_mode_toggled)
        self.include_genitals_chk.toggled.connect(self._persist_quick_controls)
        self.include_weapons_chk.toggled.connect(self._on_weapons_toggle_changed)
        self.llm_toggle.toggled.connect(self._persist_quick_controls)
        self.style_combo.currentIndexChanged.connect(self._persist_quick_controls)
        self.qa_placement_combo.currentIndexChanged.connect(self._persist_quick_controls)
        self.qa_edit.editingFinished.connect(self._persist_quick_controls)
        self.neg_prompt_edit.editingFinished.connect(self._persist_quick_controls)
        self.custom_clothes_edit.editingFinished.connect(self._persist_quick_controls)
        self.extra_notes_edit.editingFinished.connect(self._persist_quick_controls)

        self.generate_btn.clicked.connect(self._start_prompt_workflow)
        self.gallery_tabs.currentChanged.connect(self._on_gallery_tab_changed)
        self.gallery_list.currentRowChanged.connect(self._on_gallery_item_selected)
        self.open_folder_btn.clicked.connect(self._open_portrait_folder)
        self.refresh_gal_btn.clicked.connect(lambda _checked=False: self._refresh_gallery())
        self.png_info_btn.clicked.connect(self._show_selected_png_info)
        self.variant_btn.clicked.connect(self._start_variant_workflow)
        self.reuse_seed_btn.clicked.connect(self._reuse_seed_from_selected_image)
        self.delete_img_btn.clicked.connect(self._delete_selected_image)

        self.statusBar().showMessage("Ready. Select a Lilith's Throne game/save folder or open a save XML file.")

    # ------------------------------------------------------------------
    # Config sync
    # ------------------------------------------------------------------
    def _load_controls_from_config(self) -> None:
        prompt_cfg = self.config.data.get("prompt", {})
        llm_cfg = self.config.data.get("llm", {})
        img_cfg = self.config.data.get("image_backend", {})

        self.llm_toggle.blockSignals(True)
        self.llm_toggle.setChecked(bool(llm_cfg.get("enabled", False)))
        self.llm_toggle.blockSignals(False)

        self._reload_style_combo(str(prompt_cfg.get("style_key", "natural_english")))

        self.qa_edit.setText(str(prompt_cfg.get("quality_style", "")))
        p_idx = self.qa_placement_combo.findData(str(prompt_cfg.get("quality_placement", "prefix")))
        self.qa_placement_combo.setCurrentIndex(max(0, p_idx))

        mode = str(prompt_cfg.get("clothing_mode", "equipped")).lower()
        self.cloth_custom_rb.setChecked(mode == "custom")
        self.cloth_equipped_rb.setChecked(mode != "custom")
        self.custom_clothes_edit.setEnabled(mode == "custom")
        self.custom_clothes_edit.setText(str(prompt_cfg.get("custom_clothes", "")))
        self.include_genitals_chk.blockSignals(True)
        self.include_genitals_chk.setChecked(bool(prompt_cfg.get("include_exposed_genitals", False)))
        self.include_genitals_chk.blockSignals(False)
        self.include_weapons_chk.blockSignals(True)
        self.include_weapons_chk.setChecked(bool(prompt_cfg.get("include_equipped_weapons", False)))
        self.include_weapons_chk.blockSignals(False)
        self.extra_notes_edit.setText(str(prompt_cfg.get("extra_notes", "")))
        self.neg_prompt_edit.setText(str(prompt_cfg.get("negative_prompt", "")))

        provider = str(img_cfg.get("provider", "comfyui")).lower()
        provider_labels = {
            "comfyui": "ComfyUI",
            "a1111": "A1111 / Forge-neo",
            "aihorde": "AI Horde (Cloud)",
            "novelai": "NovelAI (Cloud)",
            "openai_images": "OpenAI Images (Cloud)",
            "gemini_imagen": "Google Imagen (Cloud)",
        }
        self.backend_badge.setText(f"Image Backend: {provider_labels.get(provider, provider)}")

    def _reload_style_combo(self, selected_key: str) -> None:
        self.style_combo.blockSignals(True)
        self.style_combo.clear()
        for preset in self.config.get_all_styles():
            label = preset.name if preset.built_in else f"{preset.name} (Custom)"
            self.style_combo.addItem(label, preset.key)
            idx = self.style_combo.count() - 1
            self.style_combo.setItemData(idx, preset.description, Qt.ItemDataRole.ToolTipRole)
        found = self.style_combo.findData(selected_key)
        self.style_combo.setCurrentIndex(max(0, found))
        self.style_combo.blockSignals(False)

    def _persist_quick_controls(self) -> None:
        self.config.data.setdefault("llm", {})["enabled"] = bool(self.llm_toggle.isChecked())
        p = self.config.data.setdefault("prompt", {})
        if self.style_combo.currentData():
            p["style_key"] = str(self.style_combo.currentData())
        p["quality_style"] = self.qa_edit.text().strip()
        p["quality_placement"] = str(self.qa_placement_combo.currentData())
        p["clothing_mode"] = "custom" if self.cloth_custom_rb.isChecked() else "equipped"
        p["custom_clothes"] = self.custom_clothes_edit.text().strip()
        p["include_exposed_genitals"] = bool(self.include_genitals_chk.isChecked())
        p["include_equipped_weapons"] = bool(self.include_weapons_chk.isChecked())
        p["extra_notes"] = self.extra_notes_edit.text().strip()
        p["negative_prompt"] = self.neg_prompt_edit.text().strip()
        self.config.save()

    def _on_clothing_mode_toggled(self, is_custom: bool) -> None:
        self.custom_clothes_edit.setEnabled(is_custom)
        self._persist_quick_controls()

    def _on_weapons_toggle_changed(self, _checked: bool) -> None:
        self._persist_quick_controls()
        if self._selected_char is not None:
            self.details_text.setPlainText(
                build_disambiguation_summary(
                    self._selected_char,
                    include_equipped_weapons=bool(self.include_weapons_chk.isChecked()),
                )
            )

    def _open_settings(self) -> None:
        self._persist_quick_controls()
        prev_offset = self.config.get_age_offset()
        prev_include_player = bool(self.config.data.get("include_player", True))
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self._load_controls_from_config()
            if self._parsed_save:
                offset_changed = self.config.get_age_offset() != prev_offset
                player_changed = bool(self.config.data.get("include_player", True)) != prev_include_player
                if (offset_changed or player_changed) and self._parsed_save.save_path.exists():
                    self._load_save_file(self._parsed_save.save_path)
                else:
                    self._refresh_gallery()
            self.statusBar().showMessage("Settings saved.")

    # ------------------------------------------------------------------
    # Save scanning & loading
    # ------------------------------------------------------------------
    def _initial_scan(self) -> None:
        save_folder = self.config.data.get("save_folder", "").strip()
        game_folder = self.config.data.get("game_folder", "").strip()
        last_save = self.config.data.get("last_save_file", "").strip()
        if save_folder or game_folder:
            self._scan_configured_folder()
        elif last_save and Path(last_save).exists():
            self._load_save_file(Path(last_save))

    def _maybe_auto_init_age_offset(self, game_folder: str | Path) -> bool:
        """Auto-fetch <minAge> on first game folder selection only (never on startup).

        Returns True if age_offset changed from its previous value.
        """
        prev = self.config.get_age_offset()
        result = self.config.initialize_age_offset_from_game_folder(game_folder)
        if result is None:
            return False
        self.config.save()
        if result.status == "found" and result.min_age is not None:
            self.statusBar().showMessage(
                f"Auto-detected Age Offset = {result.min_age} from data/properties.xml."
            )
        return self.config.get_age_offset() != prev

    def _choose_save_or_game_folder(self) -> None:
        start = self.config.data.get("save_folder") or self.config.data.get("game_folder") or ""
        chosen = QFileDialog.getExistingDirectory(
            self, "Select Lilith's Throne Game Folder or data/saves Folder", start
        )
        if not chosen:
            return
        folder = Path(chosen)
        resolved_game_root: Optional[Path] = None
        if (folder / "data" / "saves").is_dir():
            self.config.data["game_folder"] = str(folder)
            self.config.data["save_folder"] = str(folder / "data" / "saves")
            resolved_game_root = folder
        else:
            self.config.data["save_folder"] = str(folder)
            inferred = infer_game_folder_from_save(folder / "dummy.xml")
            if inferred:
                self.config.data["game_folder"] = str(inferred)
                resolved_game_root = inferred
        if resolved_game_root:
            self._maybe_auto_init_age_offset(resolved_game_root)
        self.config.save()
        self._scan_configured_folder()

    def _scan_configured_folder(self) -> None:
        folder_str = self.config.data.get("save_folder") or self.config.data.get("game_folder") or ""
        if not folder_str:
            self.statusBar().showMessage("No save/game folder selected yet. Click 'Select Save / Game Folder'.")
            return
        folder = Path(folder_str)
        saves = scan_save_files(folder)
        self._save_files = saves

        self.save_combo.blockSignals(True)
        self.save_combo.clear()
        for info in saves:
            self.save_combo.addItem(info.label, str(info.path))
        self.save_combo.blockSignals(False)

        if not saves:
            self.statusBar().showMessage(f"No .xml save files found in {folder}.")
            return

        # Always auto-select the newest modified save on scan/refresh (index 0).
        self.save_combo.setCurrentIndex(0)
        self._load_save_file(saves[0].path)

    def _open_single_save_file(self) -> None:
        start = self.config.data.get("save_folder") or self.config.data.get("game_folder") or ""
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Open Lilith's Throne Save XML", start, "XML Files (*.xml)"
        )
        if not path_str:
            return
        path = Path(path_str)
        inferred = infer_game_folder_from_save(path)
        if inferred and not self.config.data.get("game_folder"):
            self.config.data["game_folder"] = str(inferred)
            self._maybe_auto_init_age_offset(inferred)
        self.config.data["last_save_file"] = str(path)
        self.config.save()

        self.save_combo.blockSignals(True)
        existing = self.save_combo.findData(str(path))
        if existing < 0:
            self.save_combo.insertItem(0, f"[Manual] {path.name}", str(path))
            existing = 0
        self.save_combo.setCurrentIndex(existing)
        self.save_combo.blockSignals(False)
        self._load_save_file(path)

    def _on_save_combo_changed(self, idx: int) -> None:
        if idx < 0:
            return
        data = self.save_combo.itemData(idx)
        if data:
            self._load_save_file(Path(str(data)))

    def _load_save_file(self, save_path: Path) -> None:
        if not save_path.exists():
            self.statusBar().showMessage(f"Save file not found: {save_path}")
            return
        self.config.data["last_save_file"] = str(save_path)
        self.config.save()

        self.statusBar().showMessage(f"Parsing save file: {save_path.name} ...")
        self.char_count_label.setText("Loading characters...")
        self._set_generation_buttons_enabled(False)

        include_player = bool(self.config.data.get("include_player", True))
        age_offset = self.config.get_age_offset()
        self._parse_worker = SaveParseWorker(
            save_path,
            include_player=include_player,
            age_offset=age_offset,
            parent=self,
        )
        self._parse_worker.finished_save.connect(self._on_save_parsed)
        self._parse_worker.failed.connect(self._on_save_parse_failed)
        self._parse_worker.start()

    def _on_save_parsed(self, parsed: ParsedSave) -> None:
        self._parsed_save = parsed
        inferred = infer_game_folder_from_save(parsed.save_path)
        if inferred:
            self.config.data["game_folder"] = str(inferred)
            changed = self._maybe_auto_init_age_offset(inferred)
            self.config.save()
            if changed:
                self._load_save_file(parsed.save_path)
                return

        gid_display = parsed.game_id or "default"
        ver_display = f" (v{parsed.game_version})" if parsed.game_version else ""
        date_display = f" | Date: {parsed.game_date}" if parsed.game_date else ""
        self.game_id_badge.setText(f"Game ID: {gid_display}{ver_display}{date_display}")
        self._apply_character_filter()
        self.statusBar().showMessage(
            f"Loaded {len(parsed.characters)} character(s) from {parsed.save_path.name}."
        )

    def _on_save_parse_failed(self, err: str) -> None:
        self.char_count_label.setText("Failed to parse save.")
        self.statusBar().showMessage(f"Save parse error: {err}")
        QMessageBox.critical(self, "Save Parse Error", err)

    # ------------------------------------------------------------------
    # Character search & selection
    # ------------------------------------------------------------------
    @staticmethod
    def _format_character_list_text(char: CharacterRecord, has_portrait: bool) -> str:
        species = format_subspecies(char.subspecies)
        gender = format_gender_identity(char.gender_identity, char.femininity)
        fem = femininity_descriptor(char.femininity)
        icon_prefix = f"{PORTRAIT_INDICATOR_ICON} " if has_portrait else ""
        line1 = f"{icon_prefix}{char.display_name}  —  {char.char_id}"
        line2 = f"{species} | {gender} ({fem}) | {len(char.equipped_clothing)} item(s)"
        return f"{line1}\n{line2}"

    def _refresh_portrait_indicators_cache(self) -> None:
        if not self._parsed_save:
            self._chars_with_portraits = set()
            return
        game_root = self._current_game_root()
        game_id = self._parsed_save.game_id or "default"
        self._chars_with_portraits = get_characters_with_portraits(
            game_root,
            game_id,
            (c.char_id for c in self._parsed_save.characters),
        )

    def _sync_character_portrait_indicator(self, char_id: str, has_portrait: bool) -> None:
        if has_portrait:
            self._chars_with_portraits.add(char_id)
        else:
            self._chars_with_portraits.discard(char_id)
        for idx, c in enumerate(self._filtered_chars):
            if c.char_id == char_id:
                item = self.char_list.item(idx)
                if item is not None:
                    item.setText(self._format_character_list_text(c, has_portrait))
                break

    def _apply_character_filter(self) -> None:
        if not self._parsed_save:
            self.char_list.clear()
            self._filtered_chars = []
            self._chars_with_portraits = set()
            return
        self._refresh_portrait_indicators_cache()
        prev_char_id = self._selected_char.char_id if self._selected_char is not None else None
        query = self.search_edit.text().strip().lower()
        hide_unique = bool(self.hide_unique_chk.isChecked())
        chars = self._parsed_save.characters

        filtered = [c for c in chars if not (hide_unique and c.is_unique_npc)]
        if query:
            terms = query.split()
            filtered = [c for c in filtered if all(t in c.search_blob() for t in terms)]

        self._filtered_chars = filtered
        self.char_list.blockSignals(True)
        self.char_list.clear()
        for c in filtered:
            has_img = c.char_id in self._chars_with_portraits
            item = QListWidgetItem(self._format_character_list_text(c, has_img))
            self.char_list.addItem(item)

        self.char_count_label.setText(f"Showing {len(filtered)} of {len(chars)} character(s)")
        if filtered:
            keep_row = -1
            if prev_char_id is not None:
                for idx, c in enumerate(filtered):
                    if c.char_id == prev_char_id:
                        keep_row = idx
                        break
            target_row = keep_row if keep_row >= 0 else 0
            self.char_list.setCurrentRow(target_row)
            self.char_list.blockSignals(False)
            # Only refresh details/gallery if selection actually changed (or refreshed save object)
            if keep_row < 0 or self._selected_char is not filtered[target_row]:
                self._on_character_selected(target_row)
        else:
            self.char_list.blockSignals(False)
            self._selected_char = None
            self.details_text.clear()
            self._set_generation_buttons_enabled(False)
            self._refresh_gallery()

    def _on_character_selected(self, row: int) -> None:
        if not (0 <= row < len(self._filtered_chars)):
            self._selected_char = None
            self.details_text.clear()
            self._set_generation_buttons_enabled(False)
            self._refresh_gallery()
            return
        char = self._filtered_chars[row]
        self._selected_char = char
        self.details_text.setPlainText(
            build_disambiguation_summary(
                char,
                include_equipped_weapons=bool(self.include_weapons_chk.isChecked()),
            )
        )
        self._set_generation_buttons_enabled(True)
        self._refresh_gallery()

    def _set_generation_buttons_enabled(self, enabled: bool) -> None:
        allow = bool(enabled and self._selected_char is not None)
        self.generate_btn.setEnabled(allow)
        self.variant_btn.setEnabled(allow)

    # ------------------------------------------------------------------
    # Portrait path & gallery management
    # ------------------------------------------------------------------
    def _current_game_root(self) -> Optional[Path]:
        configured = str(self.config.data.get("game_folder", "")).strip()
        if configured:
            return Path(configured)
        if self._parsed_save:
            inferred = infer_game_folder_from_save(self._parsed_save.save_path)
            if inferred:
                return inferred
            return self._parsed_save.save_path.parent
        return None

    def _active_gallery_category(self) -> str:
        idx = self.gallery_tabs.currentIndex()
        data = self.gallery_tabs.tabData(idx)
        return str(data) if data else "all"

    def _update_gallery_tab_counts(self) -> None:
        counts = {"all": len(self._all_gallery_files), "clothed": 0, "partial": 0, "naked": 0}
        for p in self._all_gallery_files:
            cat = classify_portrait_filename(p)
            if cat in counts:
                counts[cat] += 1
        base_labels = {"all": "All", "clothed": "Clothed", "partial": "Partial", "naked": "Naked"}
        for idx in range(self.gallery_tabs.count()):
            key = str(self.gallery_tabs.tabData(idx) or "all")
            label = base_labels.get(key, key.capitalize())
            cnt = counts.get(key, 0)
            self.gallery_tabs.setTabText(idx, f"{label} ({cnt})" if self._all_gallery_files else label)

    def _populate_gallery_for_active_tab(self, preserve_path: Optional[Path] = None) -> None:
        cat = self._active_gallery_category()
        if cat in {"clothed", "partial", "naked"}:
            files = [p for p in self._all_gallery_files if classify_portrait_filename(p) == cat]
        else:
            files = list(self._all_gallery_files)

        self.gallery_list.blockSignals(True)
        self.gallery_list.clear()
        self._gallery_files = files
        for img_path in files:
            pix = QPixmap(str(img_path))
            icon = QIcon(pix.scaled(78, 108, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            item = QListWidgetItem(icon, img_path.name)
            item.setToolTip(str(img_path))
            self.gallery_list.addItem(item)
        self.gallery_list.blockSignals(False)

        if files:
            target_row = 0
            if preserve_path is not None:
                for idx, p in enumerate(files):
                    if p == preserve_path:
                        target_row = idx
                        break
            self.gallery_list.setCurrentRow(target_row)
            self._on_gallery_item_selected(target_row)
        else:
            self.preview_label.setPixmap(QPixmap())
            self.delete_img_btn.setEnabled(False)
            self.png_info_btn.setEnabled(False)
            if not self._all_gallery_files:
                self.preview_label.setText(
                    "No existing portraits yet.\nGenerate one to create this folder automatically."
                )
            else:
                self.preview_label.setText(f"No '{cat}' portraits in this character's folder.")
            self._update_variant_button_state()

    def _on_gallery_tab_changed(self, _index: int) -> None:
        prev = self._selected_gallery_image_path()
        self._populate_gallery_for_active_tab(preserve_path=prev)

    def _update_variant_button_state(self) -> None:
        img_path = self._selected_gallery_image_path()
        if img_path is not None and classify_portrait_filename(img_path) == "naked":
            self.variant_btn.setText("Create Clothed Variant")
            self.variant_btn.setToolTip(
                "Create a clothed variant from this naked portrait (reuses its seed, parameters, and pose/structure)."
            )
        else:
            self.variant_btn.setText("Create Nude Variant")
            self.variant_btn.setToolTip(
                "Create a nude variant (from the selected portrait's seed/structure, "
                "or a fresh nude portrait if no image is selected)."
            )

    def _refresh_gallery(self, select_path: Optional[Path] = None) -> None:
        safe_select = select_path if isinstance(select_path, Path) else None
        prev_selected = safe_select or self._selected_gallery_image_path()
        self.gallery_list.blockSignals(True)
        self.gallery_list.clear()
        self._all_gallery_files = []
        self._gallery_files = []
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("No portrait selected")
        self.delete_img_btn.setEnabled(False)
        self.png_info_btn.setEnabled(False)
        self.open_folder_btn.setEnabled(False)

        if not self._selected_char or not self._parsed_save:
            self.folder_label.setText("Folder: —")
            self._active_portrait_dir = None
            self.gallery_list.blockSignals(False)
            self._update_gallery_tab_counts()
            self._update_variant_button_state()
            return

        game_root = self._current_game_root()
        if not game_root:
            self.folder_label.setText("Folder: (Set Game Root Folder in Settings)")
            self._active_portrait_dir = None
            self.gallery_list.blockSignals(False)
            self._update_gallery_tab_counts()
            self._update_variant_button_state()
            return

        game_id = self._parsed_save.game_id or "default"
        portrait_dir = resolve_character_portrait_dir(game_root, game_id, self._selected_char.char_id)
        self._active_portrait_dir = portrait_dir
        self.folder_label.setText(f"Folder: {portrait_dir}")
        self.open_folder_btn.setEnabled(portrait_dir.exists())

        self._all_gallery_files = list_character_portraits(portrait_dir, category="all")
        self.gallery_list.blockSignals(False)
        self._sync_character_portrait_indicator(
            self._selected_char.char_id,
            bool(self._all_gallery_files),
        )
        self._update_gallery_tab_counts()
        self._populate_gallery_for_active_tab(preserve_path=prev_selected)

    def _on_gallery_item_selected(self, row: int) -> None:
        if not (0 <= row < len(self._gallery_files)):
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("No portrait selected")
            self.delete_img_btn.setEnabled(False)
            self.png_info_btn.setEnabled(False)
            self._update_variant_button_state()
            return
        img_path = self._gallery_files[row]
        pix = QPixmap(str(img_path))
        if pix.isNull():
            self.preview_label.setText(f"Unable to preview:\n{img_path.name}")
        else:
            scaled = pix.scaled(
                max(260, self.preview_label.width() - 12),
                max(300, self.preview_label.height() - 12),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)
        self.delete_img_btn.setEnabled(True)
        self.png_info_btn.setEnabled(True)
        self._update_variant_button_state()

    def _selected_gallery_image_path(self) -> Optional[Path]:
        row = self.gallery_list.currentRow()
        if 0 <= row < len(self._gallery_files):
            return self._gallery_files[row]
        return None

    @staticmethod
    def _metadata_to_overrides(meta: Optional[GenerationMetadata]) -> Dict[str, Any]:
        overrides: Dict[str, Any] = {}
        if meta is None:
            return overrides
        if meta.seed is not None:
            overrides["seed"] = meta.seed
        if meta.sampler:
            overrides["sampler"] = meta.sampler
        if meta.scheduler:
            overrides["scheduler"] = meta.scheduler
        if meta.steps is not None:
            overrides["steps"] = meta.steps
        if meta.cfg_scale is not None:
            overrides["cfg"] = meta.cfg_scale
        if meta.width and meta.height:
            overrides["width"] = meta.width
            overrides["height"] = meta.height
        return overrides

    def _show_selected_png_info(self) -> None:
        img_path = self._selected_gallery_image_path()
        if img_path is None:
            QMessageBox.warning(self, "PNG Info", "No portrait image is currently selected.")
            return
        meta = read_image_metadata(img_path)
        if meta is None:
            QMessageBox.warning(
                self,
                "No Metadata Found",
                f"No generation metadata was found in '{img_path.name}'.\n\n"
                "The image may have been saved without PNG/EXIF metadata or uses an image format "
                "that does not contain generation parameters.",
            )
            return

        dlg = PngInfoDialog(img_path, meta, parent=self)
        dlg.exec()
        if dlg.result_action == PngInfoDialog.ACTION_RETRY_GENERATION:
            self._last_prompt_source = f"PNG Info ({img_path.name})"
            self._pending_variant_context = None
            self._last_workflow_retry_fn = self._start_prompt_workflow
            overrides = self._metadata_to_overrides(meta)
            self._show_prompt_review(
                positive_prompt=meta.positive_prompt,
                negative_prompt=meta.negative_prompt,
                param_overrides=overrides,
            )

    def _reuse_seed_from_selected_image(self) -> None:
        img_path = self._selected_gallery_image_path()
        if img_path is None:
            QApplication.beep()
            self.statusBar().showMessage("No portrait selected — cannot reuse seed.")
            return
        meta = read_image_metadata(img_path)
        if meta is None or meta.seed is None:
            QApplication.beep()
            self.statusBar().showMessage(
                f"No seed metadata found in '{img_path.name}'."
            )
            return
        self.seed_override_edit.setText(str(meta.seed))
        self.statusBar().showMessage(
            f"Seed override set to {meta.seed} from '{img_path.name}'."
        )

    def _open_portrait_folder(self) -> None:
        if self._active_portrait_dir and self._active_portrait_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._active_portrait_dir)))

    def _delete_selected_image(self) -> None:
        row = self.gallery_list.currentRow()
        if not (0 <= row < len(self._gallery_files)) or not self._active_portrait_dir:
            return
        target = self._gallery_files[row]
        reply = QMessageBox.question(
            self,
            "Delete Single Portrait Image",
            f"Delete ONLY this image file?\n\n{target.name}\n\n"
            "The character folder and all other portraits will NOT be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_single_portrait(target, expected_dir=self._active_portrait_dir)
            self.statusBar().showMessage(f"Deleted image: {target.name}")
            self._refresh_gallery()
        except Exception as exc:
            QMessageBox.critical(self, "Delete Failed", str(exc))

    # ------------------------------------------------------------------
    # Prompt building -> Mandatory Review -> Image Generation
    # ------------------------------------------------------------------
    def _start_prompt_workflow(self) -> None:
        if not self._selected_char:
            return
        self._persist_quick_controls()
        self._pending_review_negative = None
        self._pending_review_overrides = None
        self._pending_clothing_label = None
        self._pending_variant_context = None
        self._last_workflow_retry_fn = self._start_prompt_workflow

        char = self._selected_char
        prompt_cfg = self.config.data.get("prompt", {})
        style = self.config.get_style_by_key(str(prompt_cfg.get("style_key", "natural_english")))
        clothing_mode = str(prompt_cfg.get("clothing_mode", "equipped"))
        custom_clothes = str(prompt_cfg.get("custom_clothes", ""))
        quality_style = str(prompt_cfg.get("quality_style", ""))
        quality_placement = str(prompt_cfg.get("quality_placement", "prefix"))
        include_exposed_genitals = bool(prompt_cfg.get("include_exposed_genitals", False))
        include_equipped_weapons = bool(prompt_cfg.get("include_equipped_weapons", False))
        race_prompts_enabled = bool(prompt_cfg.get("race_prompts_enabled", True))
        race_prompts = self.config.get_race_prompts()
        extra_notes = str(prompt_cfg.get("extra_notes", ""))

        if self.llm_toggle.isChecked():
            base_prompt = str(prompt_cfg.get("base_prompt", DEFAULT_BASE_PROMPT))
            sys_prompt, usr_prompt = build_llm_messages(
                char=char,
                base_prompt=base_prompt,
                style=style,
                clothing_mode=clothing_mode,
                custom_clothes=custom_clothes,
                quality_style=quality_style,
                extra_notes=extra_notes,
                include_exposed_genitals=include_exposed_genitals,
                include_equipped_weapons=include_equipped_weapons,
                race_prompts=race_prompts,
                race_prompts_enabled=race_prompts_enabled,
            )
            self._set_generation_buttons_enabled(False)
            self.statusBar().showMessage("Requesting prompt refinement from local LLM...")
            self._llm_worker = LlmRefineWorker(
                llm_cfg=dict(self.config.data.get("llm", {})),
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                parent=self,
            )
            self._llm_worker.finished_prompt.connect(self._on_llm_prompt_ready)
            self._llm_worker.failed.connect(self._on_llm_failed)
            self._llm_worker.start()
        else:
            direct = build_direct_prompt(
                char=char,
                style=style,
                clothing_mode=clothing_mode,
                custom_clothes=custom_clothes,
                quality_style=quality_style,
                quality_placement=quality_placement,
                extra_notes=extra_notes,
                include_exposed_genitals=include_exposed_genitals,
                include_equipped_weapons=include_equipped_weapons,
                race_prompts=race_prompts,
                race_prompts_enabled=race_prompts_enabled,
            )
            self._last_prompt_source = "Direct (No LLM)"
            self._show_prompt_review(direct)

    def _start_variant_workflow(self) -> None:
        """Build a Nude Variant (from clothed/partial or no selection) or Clothed Variant (from naked)."""
        if not self._selected_char:
            return
        self._persist_quick_controls()
        char = self._selected_char
        prompt_cfg = self.config.data.get("prompt", {})
        style = self.config.get_style_by_key(str(prompt_cfg.get("style_key", "natural_english")))
        clothing_mode = str(prompt_cfg.get("clothing_mode", "equipped"))
        custom_clothes = str(prompt_cfg.get("custom_clothes", ""))
        quality_style = str(prompt_cfg.get("quality_style", ""))
        quality_placement = str(prompt_cfg.get("quality_placement", "prefix"))
        include_exposed_genitals = bool(prompt_cfg.get("include_exposed_genitals", False))
        include_equipped_weapons = bool(prompt_cfg.get("include_equipped_weapons", False))
        race_prompts_enabled = bool(prompt_cfg.get("race_prompts_enabled", True))
        race_prompts = self.config.get_race_prompts()
        extra_notes = str(prompt_cfg.get("extra_notes", ""))
        base_prompt = str(prompt_cfg.get("base_prompt", DEFAULT_BASE_PROMPT))

        selected_img = self._selected_gallery_image_path()
        is_clothed_variant = (
            selected_img is not None and classify_portrait_filename(selected_img) == "naked"
        )
        meta = read_image_metadata(selected_img) if selected_img is not None else None
        copied_overrides = self._metadata_to_overrides(meta) if selected_img is not None else None
        copied_neg = meta.negative_prompt if (meta is not None and meta.negative_prompt) else None
        ref_positive = (meta.positive_prompt or "").strip() if meta is not None else ""

        self._last_workflow_retry_fn = self._start_variant_workflow

        if not is_clothed_variant:
            # --- CREATE NUDE VARIANT ---
            naked_char = make_naked_character_copy(char)
            self._pending_variant_context = {"mode": "naked"}
            self._pending_clothing_label = "Nude Variant (No Gear)"
            if self.llm_toggle.isChecked():
                if selected_img is not None and ref_positive:
                    sys_prompt, usr_prompt = build_llm_variant_rewrite_messages(
                        char=char,
                        reference_prompt=ref_positive,
                        variant_target="naked",
                        base_prompt=base_prompt,
                        style=style,
                        clothing_mode="equipped",
                        custom_clothes="",
                        quality_style=quality_style,
                        extra_notes=extra_notes,
                        include_exposed_genitals=True,
                        include_equipped_weapons=include_equipped_weapons,
                        race_prompts=race_prompts,
                        race_prompts_enabled=race_prompts_enabled,
                    )
                    self._pending_review_overrides = copied_overrides or None
                    self._pending_review_negative = copied_neg
                    self.statusBar().showMessage(
                        f"Rewriting '{selected_img.name}' into a nude variant via LLM..."
                    )
                else:
                    # No image selected (or selected image had no prompt metadata): standard naked generation
                    sys_prompt, usr_prompt = build_llm_messages(
                        char=naked_char,
                        base_prompt=base_prompt,
                        style=style,
                        clothing_mode="equipped",
                        custom_clothes="",
                        quality_style=quality_style,
                        extra_notes=extra_notes,
                        include_exposed_genitals=True,
                        include_equipped_weapons=include_equipped_weapons,
                        race_prompts=race_prompts,
                        race_prompts_enabled=race_prompts_enabled,
                    )
                    self._pending_review_overrides = copied_overrides if selected_img is not None else None
                    self._pending_review_negative = copied_neg if selected_img is not None else None
                    self.statusBar().showMessage("Requesting nude portrait prompt from LLM...")

                self._set_generation_buttons_enabled(False)
                self._llm_worker = LlmRefineWorker(
                    llm_cfg=dict(self.config.data.get("llm", {})),
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    parent=self,
                )
                self._llm_worker.finished_prompt.connect(self._on_llm_prompt_ready)
                self._llm_worker.failed.connect(self._on_llm_failed)
                self._llm_worker.start()
            else:
                direct = build_direct_prompt(
                    char=naked_char,
                    style=style,
                    clothing_mode="equipped",
                    custom_clothes="",
                    quality_style=quality_style,
                    quality_placement=quality_placement,
                    extra_notes=extra_notes,
                    include_exposed_genitals=True,
                    include_equipped_weapons=include_equipped_weapons,
                    race_prompts=race_prompts,
                    race_prompts_enabled=race_prompts_enabled,
                )
                self._last_prompt_source = (
                    f"Direct Nude Variant ({selected_img.name})"
                    if selected_img is not None
                    else "Direct Nude Variant"
                )
                self._show_prompt_review(
                    direct,
                    negative_prompt=copied_neg if selected_img is not None else None,
                    param_overrides=copied_overrides if selected_img is not None else None,
                    clothing_label_override="Nude Variant (No Gear)",
                )
            return

        # --- CREATE CLOTHED VARIANT (from selected naked* image) ---
        is_custom_active = (clothing_mode == "custom" and bool(custom_clothes.strip()))
        has_body_gear = character_has_body_clothing(char)
        needs_outfit_prompt = (not is_custom_active) and (not has_body_gear)
        self._pending_variant_context = {"mode": "clothed"}

        if self.llm_toggle.isChecked():
            eff_mode = clothing_mode
            eff_custom = custom_clothes
            cloth_lbl = "Clothed Variant (Custom Outfit)" if is_custom_active else "Clothed Variant (Equipped)"

            if needs_outfit_prompt:
                outfit_dlg = CustomOutfitPromptDialog(char.display_name, parent=self)
                if outfit_dlg.exec() != CustomOutfitPromptDialog.DialogCode.Accepted:
                    self.statusBar().showMessage("Clothed variant cancelled.")
                    return
                eff_mode = "custom"
                eff_custom = outfit_dlg.custom_outfit
                cloth_lbl = "Clothed Variant (Custom Outfit)"

            self._pending_clothing_label = cloth_lbl
            self._pending_review_overrides = copied_overrides or None
            self._pending_review_negative = copied_neg

            if ref_positive:
                sys_prompt, usr_prompt = build_llm_variant_rewrite_messages(
                    char=char,
                    reference_prompt=ref_positive,
                    variant_target="clothed",
                    base_prompt=base_prompt,
                    style=style,
                    clothing_mode=eff_mode,
                    custom_clothes=eff_custom,
                    quality_style=quality_style,
                    extra_notes=extra_notes,
                    include_exposed_genitals=include_exposed_genitals,
                    include_equipped_weapons=include_equipped_weapons,
                    race_prompts=race_prompts,
                    race_prompts_enabled=race_prompts_enabled,
                )
                self.statusBar().showMessage(
                    f"Rewriting '{selected_img.name}' into a clothed variant via LLM..."
                )
            else:
                sys_prompt, usr_prompt = build_llm_messages(
                    char=char,
                    base_prompt=base_prompt,
                    style=style,
                    clothing_mode=eff_mode,
                    custom_clothes=eff_custom,
                    quality_style=quality_style,
                    extra_notes=extra_notes,
                    include_exposed_genitals=include_exposed_genitals,
                    include_equipped_weapons=include_equipped_weapons,
                    race_prompts=race_prompts,
                    race_prompts_enabled=race_prompts_enabled,
                )
                self.statusBar().showMessage("Requesting clothed portrait prompt from LLM...")

            self._set_generation_buttons_enabled(False)
            self._llm_worker = LlmRefineWorker(
                llm_cfg=dict(self.config.data.get("llm", {})),
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                parent=self,
            )
            self._llm_worker.finished_prompt.connect(self._on_llm_prompt_ready)
            self._llm_worker.failed.connect(self._on_llm_failed)
            self._llm_worker.start()
        else:
            start_edit = False
            if needs_outfit_prompt:
                QMessageBox.warning(
                    self,
                    "Character Is Naked by Default",
                    f"{char.display_name} currently has no body clothing equipped in this save "
                    "(naked, or only wearing head/hair/neck accessories).\n\n"
                    "Please edit the prompt manually in the Review Portrait Prompt window to add "
                    "clothing — otherwise the same naked image will be generated again.",
                )
                start_edit = True

            direct = build_direct_prompt(
                char=char,
                style=style,
                clothing_mode=clothing_mode,
                custom_clothes=custom_clothes,
                quality_style=quality_style,
                quality_placement=quality_placement,
                extra_notes=extra_notes,
                include_exposed_genitals=include_exposed_genitals,
                include_equipped_weapons=include_equipped_weapons,
                race_prompts=race_prompts,
                race_prompts_enabled=race_prompts_enabled,
            )
            self._last_prompt_source = f"Direct Clothed Variant ({selected_img.name})"
            self._show_prompt_review(
                direct,
                negative_prompt=copied_neg,
                param_overrides=copied_overrides or None,
                clothing_label_override="Clothed Variant",
                start_editing=start_edit,
            )

    def _on_llm_prompt_ready(self, llm_text: str) -> None:
        self._set_generation_buttons_enabled(True)
        prompt_cfg = self.config.data.get("prompt", {})
        quality_style = str(prompt_cfg.get("quality_style", ""))
        quality_placement = str(prompt_cfg.get("quality_placement", "prefix"))
        # Only wrap Q&A if the user provided one (otherwise fallback instruction let LLM include them).
        final_prompt = apply_quality_placement(llm_text, quality_style, quality_placement)
        provider = self.config.data.get("llm", {}).get("provider", "openai")
        if self._pending_variant_context:
            v_mode = str(self._pending_variant_context.get("mode", "variant")).capitalize()
            self._last_prompt_source = f"LLM {v_mode} Variant ({provider})"
        else:
            self._last_prompt_source = f"LLM ({provider})"

        neg_override = self._pending_review_negative
        param_overrides = self._pending_review_overrides
        cloth_override = self._pending_clothing_label
        self._pending_review_negative = None
        self._pending_review_overrides = None
        self._pending_clothing_label = None

        self.statusBar().showMessage(f"Prompt received from LLM ({provider}) — awaiting user review.")
        self._show_prompt_review(
            final_prompt,
            negative_prompt=neg_override,
            param_overrides=param_overrides,
            clothing_label_override=cloth_override,
        )

    def _on_llm_failed(self, err: str) -> None:
        self._set_generation_buttons_enabled(True)
        self._pending_review_negative = None
        self._pending_review_overrides = None
        self._pending_clothing_label = None
        self.statusBar().showMessage(f"LLM failed: {err}")
        QMessageBox.warning(
            self,
            "Local LLM Error",
            f"Could not generate prompt via local LLM:\n\n{err}\n\n"
            "You can turn off 'Use Local LLM' to use the direct code prompt builder instead.",
        )

    def _current_generation_params(
        self,
        param_overrides: Optional[Dict[str, Any]] = None,
    ) -> tuple[str, Dict[str, bool], Dict[str, Any]]:
        """Build (provider_label, capabilities, initial_params) for PromptReviewDialog."""
        img_cfg = self.config.data.get("image_backend", {})
        provider = str(img_cfg.get("provider", "comfyui")).lower()
        backend_cfg = dict(img_cfg.get(provider, img_cfg.get("comfyui", {})))
        caps = get_provider_capabilities(provider)
        provider_labels = {
            "comfyui": "ComfyUI",
            "a1111": "A1111 / Forge-neo",
            "aihorde": "AI Horde",
            "novelai": "NovelAI",
            "openai_images": "OpenAI Images",
            "gemini_imagen": "Google Imagen",
        }

        width = backend_cfg.get("width", 832)
        height = backend_cfg.get("height", 1216)
        if provider == "openai_images" and isinstance(backend_cfg.get("size"), str) and "x" in backend_cfg["size"].lower():
            parts = backend_cfg["size"].lower().split("x", 1)
            try:
                width, height = int(parts[0]), int(parts[1])
            except ValueError:
                pass

        cfg_raw = backend_cfg.get("cfg_scale", backend_cfg.get("cfg", backend_cfg.get("scale", 6.5)))
        params: Dict[str, Any] = {
            "seed": backend_cfg.get("seed", -1),
            "sampler": str(backend_cfg.get("sampler_name") or backend_cfg.get("sampler") or "").strip(),
            "scheduler": str(backend_cfg.get("scheduler", "") or "").strip(),
            "steps": int(backend_cfg.get("steps") or 24),
            "cfg": float(cfg_raw if cfg_raw is not None else 6.5),
            "width": int(width or 832),
            "height": int(height or 1216),
        }

        # Main-window Seed Override field takes priority over backend settings when non-empty
        override_seed_txt = self.seed_override_edit.text().strip()
        if override_seed_txt.isdigit() and caps.get("seed", False):
            params["seed"] = int(override_seed_txt)

        # Explicit overrides (e.g., PNG Info Retry or Generation Failure Retry) take top priority
        if param_overrides:
            for k, v in param_overrides.items():
                if v is not None and v != "":
                    params[k] = v

        return provider_labels.get(provider, provider), caps, params

    @staticmethod
    def _apply_generation_overrides(
        provider: str,
        backend_cfg: Dict[str, Any],
        overrides: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Apply per-generation PromptReview overrides onto a copy of backend_cfg."""
        cfg = dict(backend_cfg)
        if not overrides:
            return cfg
        prov = (provider or "comfyui").lower()
        if "seed" in overrides and overrides["seed"] is not None:
            if prov == "aihorde":
                cfg["seed"] = "" if int(overrides["seed"]) < 0 else str(int(overrides["seed"]))
            else:
                cfg["seed"] = int(overrides["seed"])
        if "sampler" in overrides and str(overrides["sampler"]).strip():
            samp = str(overrides["sampler"]).strip()
            if prov == "novelai":
                cfg["sampler"] = samp
            else:
                cfg["sampler_name"] = samp
        if "scheduler" in overrides:
            sched = str(overrides["scheduler"]).strip()
            if sched or prov == "a1111":
                cfg["scheduler"] = sched
        if "steps" in overrides and overrides["steps"] is not None:
            cfg["steps"] = int(overrides["steps"])
        if "cfg" in overrides and overrides["cfg"] is not None:
            cfg_val = float(overrides["cfg"])
            if prov == "comfyui":
                cfg["cfg"] = cfg_val
            elif prov == "novelai":
                cfg["scale"] = cfg_val
            else:
                cfg["cfg_scale"] = cfg_val
        if "width" in overrides and "height" in overrides:
            w, h = int(overrides["width"]), int(overrides["height"])
            if prov == "openai_images":
                cfg["size"] = f"{w}x{h}"
            else:
                cfg["width"] = w
                cfg["height"] = h
        return cfg

    def _show_prompt_review(
        self,
        positive_prompt: str,
        negative_prompt: Optional[str] = None,
        param_overrides: Optional[Dict[str, Any]] = None,
        clothing_label_override: Optional[str] = None,
        start_editing: bool = False,
    ) -> None:
        if not self._selected_char:
            return
        prompt_cfg = self.config.data.get("prompt", {})
        style = self.config.get_style_by_key(str(prompt_cfg.get("style_key", "natural_english")))
        clothing_label = (
            clothing_label_override
            if clothing_label_override
            else ("Custom Clothes" if prompt_cfg.get("clothing_mode") == "custom" else "Equipped Clothes")
        )
        qa = str(prompt_cfg.get("quality_style", "")).strip()
        placement = str(prompt_cfg.get("quality_placement", "prefix")).capitalize()
        quality_note = (
            f"Quality & Art Style ({placement}): {qa}"
            if qa
            else "Quality & Art Style is blank — fallback instruction asked the LLM to include quality/style tags."
        )
        neg_val = (
            negative_prompt
            if negative_prompt is not None
            else str(prompt_cfg.get("negative_prompt", ""))
        )
        provider_label, caps, gen_params = self._current_generation_params(param_overrides)

        dlg = PromptReviewDialog(
            character_label=f"{self._selected_char.display_name} ({self._selected_char.char_id})",
            positive_prompt=positive_prompt,
            negative_prompt=neg_val,
            source_label=self._last_prompt_source,
            style_label=style.name,
            clothing_label=clothing_label,
            quality_note=quality_note,
            provider_label=provider_label,
            provider_capabilities=caps,
            gen_params=gen_params,
            start_editing=start_editing,
            parent=self,
        )
        dlg.exec()

        if dlg.result_action == PromptReviewDialog.ACTION_RETRY:
            retry_fn = self._last_workflow_retry_fn or self._start_prompt_workflow
            retry_fn()
            return
        if dlg.result_action == PromptReviewDialog.ACTION_ACCEPT:
            self._start_image_generation(
                dlg.positive_prompt,
                dlg.negative_prompt,
                generation_overrides=dlg.generation_overrides,
            )
            return
        self._pending_variant_context = None
        self.statusBar().showMessage("Prompt review cancelled — no image generated.")

    def _start_image_generation(
        self,
        positive_prompt: str,
        negative_prompt: str,
        generation_overrides: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not self._selected_char or not self._parsed_save:
            return
        self._last_gen_positive = positive_prompt
        self._last_gen_negative = negative_prompt
        self._last_gen_overrides = dict(generation_overrides or {})
        game_root = self._current_game_root()
        if not game_root:
            QMessageBox.warning(
                self,
                "Missing Game Folder",
                "Please set the Lilith's Throne Game Root Folder in Settings so portraits can be saved to "
                "data/images/<game_id>/characters/<character_id>/.",
            )
            return

        img_cfg = self.config.data.get("image_backend", {})
        provider = str(img_cfg.get("provider", "comfyui")).lower()
        base_backend_cfg = dict(img_cfg.get(provider, img_cfg.get("comfyui", {})))
        backend_cfg = self._apply_generation_overrides(provider, base_backend_cfg, generation_overrides)
        loras = self.config.get_loras() if provider == "a1111" else []

        # Determine Lilith's Throne filename prefix (clothed/partial/naked) + optional #preg tag
        prompt_cfg = self.config.data.get("prompt", {})
        clothing_mode = str(prompt_cfg.get("clothing_mode", "equipped"))
        custom_clothes = str(prompt_cfg.get("custom_clothes", ""))
        include_genitals = bool(prompt_cfg.get("include_exposed_genitals", False))

        variant_mode = (self._pending_variant_context or {}).get("mode", "")
        if variant_mode == "naked":
            has_clothes = False
            has_exposed_genitals = True
        elif variant_mode == "clothed":
            has_clothes = True
            has_exposed_genitals = False
        else:
            has_clothes = (
                bool(custom_clothes.strip())
                if clothing_mode == "custom"
                else character_has_body_clothing(self._selected_char)
            )
            vis = check_genital_visibility(
                self._selected_char,
                clothing_mode=clothing_mode,
                custom_clothes=custom_clothes,
            )
            has_exposed_genitals = bool(include_genitals and (vis.any_exposed or vis.groin_exposed))

        fn_prefix, fn_tag_suffix = determine_portrait_filename_parts(
            positive_prompt=positive_prompt,
            has_clothes=has_clothes,
            has_exposed_genitals=has_exposed_genitals,
        )
        self._pending_variant_context = None

        self._set_generation_buttons_enabled(False)
        self.statusBar().showMessage(
            f"Generating portrait for {self._selected_char.display_name} via {provider}..."
        )
        self._img_worker = ImageGenWorker(
            provider=provider,
            backend_cfg=backend_cfg,
            positive_prompt=positive_prompt,
            negative_prompt=negative_prompt,
            game_root=game_root,
            game_id=self._parsed_save.game_id or "default",
            character_id=self._selected_char.char_id,
            loras=loras,
            filename_prefix=fn_prefix,
            filename_tag_suffix=fn_tag_suffix,
            parent=self,
        )
        self._img_worker.finished_image.connect(self._on_image_saved)
        self._img_worker.failed.connect(self._on_image_failed)
        self._img_worker.start()

    def _on_image_saved(self, saved_path: str) -> None:
        self._set_generation_buttons_enabled(True)
        self.statusBar().showMessage(f"Portrait saved: {saved_path}")
        self._refresh_gallery(select_path=Path(saved_path))

    def _on_image_failed(self, err: str) -> None:
        self._set_generation_buttons_enabled(True)
        self.statusBar().showMessage(f"Image generation failed: {err}")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Image Generation Error")
        box.setText(f"Image generation failed:\n\n{err}")
        box.setInformativeText(
            "Click Retry to reopen 'Review Portrait Prompt' with your prompt intact so you can resend or copy it."
        )
        retry_btn = box.addButton("Retry", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.setDefaultButton(retry_btn)
        box.exec()
        if box.clickedButton() is retry_btn and self._selected_char is not None:
            self._show_prompt_review(
                self._last_gen_positive,
                negative_prompt=self._last_gen_negative,
                param_overrides=self._last_gen_overrides,
            )
