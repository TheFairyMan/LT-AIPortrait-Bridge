"""Tabbed Settings dialog for LLM, Prompts & Custom Styles, Image Backends, and Paths."""
from __future__ import annotations

from copy import deepcopy
from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config_store import (
    BUILTIN_BASE_PROMPTS,
    BUILTIN_STYLES,
    ConfigStore,
    DEFAULT_BASE_PROMPT,
    make_base_prompt_key,
    make_style_key,
)
from app.image_backends import (
    DEFAULT_A1111_SCHEDULERS,
    fetch_a1111_checkpoints,
    fetch_a1111_loras,
    fetch_a1111_samplers,
    fetch_a1111_schedulers,
    test_a1111_connection,
    test_comfyui_connection,
)
from app.llm_client import (
    OPENAI_COMPAT_DEFAULT_MODELS,
    OPENAI_COMPAT_PRESET_URLS,
    REASONING_EFFORT_OPTIONS,
    list_openai_models,
    normalize_reasoning_effort,
    test_llm_connection,
)
from app.models import BasePromptPreset, LoraEntry, RacePromptEntry, StylePreset
from app.save_parser import DEFAULT_AGE_OFFSET, read_min_age_from_properties


class SettingsDialog(QDialog):
    """Comprehensive settings editor backed by ConfigStore."""

    def __init__(self, config: ConfigStore, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("LT-AIPortrait-Bridge — Settings")
        self.setSizeGripEnabled(True)
        self.setMinimumSize(640, 440)
        target_w, target_h = 840, 680
        screen = self.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_w = min(target_w, max(640, int(avail.width() * 0.9)))
            target_h = min(target_h, max(440, int(avail.height() * 0.88)))
        self.resize(target_w, target_h)
        self.config = config
        self._working = deepcopy(config.data)
        self._custom_styles: List[StylePreset] = [
            s for s in config.get_all_styles() if not s.built_in
        ]
        self._race_prompts: List[RacePromptEntry] = list(config.get_race_prompts())
        self._base_prompts: List[BasePromptPreset] = config.get_all_base_prompts()
        self._active_bp_key: str = str(
            self._working.get("prompt", {}).get("base_prompt_key", "default_priority")
        )
        # Preserve edited text per base-prompt key while switching dropdown selections.
        self._bp_drafts = {p.key: p.text for p in self._base_prompts}
        saved_bp_text = self._working.get("prompt", {}).get("base_prompt")
        if saved_bp_text and self._active_bp_key in self._bp_drafts:
            self._bp_drafts[self._active_bp_key] = str(saved_bp_text)

        main_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs, stretch=1)

        self._build_prompt_styles_tab()
        self._build_race_prompts_tab()
        self._build_llm_tab()
        self._build_image_backend_tab()
        self._build_game_settings_tab()
        self._build_paths_tab()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        main_layout.addWidget(buttons)

    # ------------------------------------------------------------------
    # Tab 1: Base Prompt & Custom Styles
    # ------------------------------------------------------------------
    def _build_prompt_styles_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        base_group = QGroupBox("Editable Base Prompt (System Instructions for Local LLM)")
        bg_layout = QVBoxLayout(base_group)

        bp_selector_row = QHBoxLayout()
        bp_selector_row.addWidget(QLabel("Base Prompt Preset:"))
        self.base_prompt_combo = QComboBox()
        self.base_prompt_combo.setMinimumWidth(260)
        self.bp_new_btn = QPushButton("Save As New...")
        self.bp_rename_btn = QPushButton("Rename...")
        self.bp_delete_btn = QPushButton("Delete")
        self.bp_delete_btn.setObjectName("dangerButton")
        bp_selector_row.addWidget(self.base_prompt_combo, stretch=1)
        bp_selector_row.addWidget(self.bp_new_btn)
        bp_selector_row.addWidget(self.bp_rename_btn)
        bp_selector_row.addWidget(self.bp_delete_btn)
        bg_layout.addLayout(bp_selector_row)

        self.base_prompt_edit = QPlainTextEdit()
        self.base_prompt_edit.setMinimumHeight(140)
        bg_layout.addWidget(self.base_prompt_edit)
        reset_row = QHBoxLayout()
        hint = QLabel(
            "Priority order: identity/gender/otoko no ko/age/race/skin -> hair/exact eyes/face -> "
            "relative stature/build/ass -> clothing by slot (omits weapons). Blank Quality & Art Style attaches fallback."
        )
        hint.setObjectName("mutedLabel")
        hint.setWordWrap(True)
        self.bp_reset_btn = QPushButton("Reset Selected Default")
        reset_row.addWidget(hint, stretch=1)
        reset_row.addWidget(self.bp_reset_btn)
        bg_layout.addLayout(reset_row)
        layout.addWidget(base_group)

        self.base_prompt_combo.currentIndexChanged.connect(self._on_base_prompt_changed)
        self.bp_new_btn.clicked.connect(self._add_custom_base_prompt)
        self.bp_rename_btn.clicked.connect(self._rename_custom_base_prompt)
        self.bp_delete_btn.clicked.connect(self._delete_custom_base_prompt)
        self.bp_reset_btn.clicked.connect(self._reset_selected_base_prompt)
        self._refresh_base_prompt_combo(self._active_bp_key)

        style_group = QGroupBox("Custom Prompt Styles (Added alongside Built-in Presets)")
        sg_layout = QHBoxLayout(style_group)

        left_col = QVBoxLayout()
        self.style_list = QListWidget()
        left_col.addWidget(self.style_list, stretch=1)
        s_btns = QHBoxLayout()
        self.add_style_btn = QPushButton("Add New")
        self.del_style_btn = QPushButton("Delete")
        self.del_style_btn.setObjectName("dangerButton")
        s_btns.addWidget(self.add_style_btn)
        s_btns.addWidget(self.del_style_btn)
        left_col.addLayout(s_btns)
        sg_layout.addLayout(left_col, stretch=1)

        right_form = QFormLayout()
        self.style_name_edit = QLineEdit()
        self.style_mode_combo = QComboBox()
        self.style_mode_combo.addItem("Natural English (direct fallback)", "natural")
        self.style_mode_combo.addItem("Danbooru Tags (direct fallback)", "tags")
        self.style_mode_combo.addItem("Mixed (direct fallback)", "mixed")
        self.style_desc_edit = QLineEdit()
        self.style_instr_edit = QPlainTextEdit()
        self.style_instr_edit.setMinimumHeight(90)
        self.save_style_btn = QPushButton("Apply Changes to Selected Style")

        right_form.addRow("Style Name:", self.style_name_edit)
        right_form.addRow("Direct Fallback Mode:", self.style_mode_combo)
        right_form.addRow("Short Description:", self.style_desc_edit)
        right_form.addRow("LLM Formatting Instruction:", self.style_instr_edit)
        right_form.addRow("", self.save_style_btn)
        sg_layout.addLayout(right_form, stretch=2)

        layout.addWidget(style_group, stretch=1)
        self.tabs.addTab(self._wrap_scroll(tab), "Prompt & Styles")

        self.style_list.currentRowChanged.connect(self._load_selected_style)
        self.add_style_btn.clicked.connect(self._add_custom_style)
        self.del_style_btn.clicked.connect(self._delete_custom_style)
        self.save_style_btn.clicked.connect(self._apply_custom_style_edits)
        self._refresh_style_list()

    def _refresh_base_prompt_combo(self, selected_key: str) -> None:
        self.base_prompt_combo.blockSignals(True)
        self.base_prompt_combo.clear()
        for preset in self._base_prompts:
            label = preset.name if preset.built_in else f"{preset.name} (Custom)"
            self.base_prompt_combo.addItem(label, preset.key)
        idx = self.base_prompt_combo.findData(selected_key)
        if idx < 0:
            idx = 0
        self.base_prompt_combo.setCurrentIndex(idx)
        self.base_prompt_combo.blockSignals(False)
        self._apply_active_base_prompt_to_ui()

    def _current_base_prompt_preset(self) -> BasePromptPreset | None:
        key = str(self.base_prompt_combo.currentData() or "")
        for p in self._base_prompts:
            if p.key == key:
                return p
        return self._base_prompts[0] if self._base_prompts else None

    def _apply_active_base_prompt_to_ui(self) -> None:
        preset = self._current_base_prompt_preset()
        if preset is None:
            self.base_prompt_edit.clear()
            self.bp_rename_btn.setEnabled(False)
            self.bp_delete_btn.setEnabled(False)
            self.bp_reset_btn.setEnabled(False)
            return
        self._active_bp_key = preset.key
        self.base_prompt_edit.setPlainText(self._bp_drafts.get(preset.key, preset.text))
        self.bp_rename_btn.setEnabled(not preset.built_in)
        self.bp_delete_btn.setEnabled(not preset.built_in)
        self.bp_reset_btn.setEnabled(preset.built_in)

    def _on_base_prompt_changed(self, _index: int) -> None:
        # Save current editor text into the previous key's draft before switching.
        if self._active_bp_key:
            self._bp_drafts[self._active_bp_key] = self.base_prompt_edit.toPlainText()
        self._apply_active_base_prompt_to_ui()

    def _add_custom_base_prompt(self) -> None:
        name, ok = QInputDialog.getText(self, "New Base Prompt Preset", "Preset name:")
        if not ok or not name.strip():
            return
        clean_name = name.strip()
        base_key = make_base_prompt_key(clean_name)
        existing_keys = {p.key for p in self._base_prompts}
        key = base_key
        counter = 2
        while key in existing_keys:
            key = f"{base_key}_{counter}"
            counter += 1
        current_text = self.base_prompt_edit.toPlainText()
        preset = BasePromptPreset(key=key, name=clean_name, text=current_text, built_in=False)
        self._base_prompts.append(preset)
        self._bp_drafts[key] = current_text
        self._refresh_base_prompt_combo(key)

    def _rename_custom_base_prompt(self) -> None:
        preset = self._current_base_prompt_preset()
        if preset is None or preset.built_in:
            return
        name, ok = QInputDialog.getText(
            self, "Rename Base Prompt Preset", "New name:", text=preset.name
        )
        if not ok or not name.strip():
            return
        preset.name = name.strip()
        self._bp_drafts[preset.key] = self.base_prompt_edit.toPlainText()
        self._refresh_base_prompt_combo(preset.key)

    def _delete_custom_base_prompt(self) -> None:
        preset = self._current_base_prompt_preset()
        if preset is None or preset.built_in:
            return
        self._base_prompts = [p for p in self._base_prompts if p.key != preset.key]
        self._bp_drafts.pop(preset.key, None)
        self._refresh_base_prompt_combo("default_priority")

    def _reset_selected_base_prompt(self) -> None:
        preset = self._current_base_prompt_preset()
        if preset is None or not preset.built_in:
            return
        default_text = DEFAULT_BASE_PROMPT
        for raw in BUILTIN_BASE_PROMPTS:
            if raw["key"] == preset.key:
                default_text = str(raw["text"])
                break
        self._bp_drafts[preset.key] = default_text
        self.base_prompt_edit.setPlainText(default_text)

    def _refresh_style_list(self) -> None:
        self.style_list.clear()
        for preset in self._custom_styles:
            item = QListWidgetItem(preset.name)
            item.setData(Qt.ItemDataRole.UserRole, preset.key)
            self.style_list.addItem(item)
        if self._custom_styles:
            self.style_list.setCurrentRow(0)

    def _load_selected_style(self, row: int) -> None:
        if 0 <= row < len(self._custom_styles):
            s = self._custom_styles[row]
            self.style_name_edit.setText(s.name)
            idx = self.style_mode_combo.findData(s.mode)
            self.style_mode_combo.setCurrentIndex(max(0, idx))
            self.style_desc_edit.setText(s.description)
            self.style_instr_edit.setPlainText(s.llm_instruction)
        else:
            self.style_name_edit.clear()
            self.style_desc_edit.clear()
            self.style_instr_edit.clear()

    @staticmethod
    def _default_instruction_for_mode(mode: str) -> str:
        """Return the built-in style formatting instruction matching a fallback mode."""
        mode_key = (mode or "natural").strip().lower()
        for raw in BUILTIN_STYLES:
            if str(raw.get("mode", "")).lower() == mode_key:
                return str(raw.get("llm_instruction", "")).strip()
        return str(BUILTIN_STYLES[0].get("llm_instruction", "")).strip()

    def _add_custom_style(self) -> None:
        name = f"Custom Style {len(self._custom_styles) + 1}"
        default_mode = "natural"
        preset = StylePreset(
            key=make_style_key(name),
            name=name,
            description="User-defined prompt style.",
            llm_instruction=self._default_instruction_for_mode(default_mode),
            mode=default_mode,
            built_in=False,
        )
        self._custom_styles.append(preset)
        self._refresh_style_list()
        self.style_list.setCurrentRow(len(self._custom_styles) - 1)
        self.style_name_edit.setFocus()
        self.style_name_edit.selectAll()

    def _apply_custom_style_edits(self) -> None:
        row = self.style_list.currentRow()
        if not (0 <= row < len(self._custom_styles)):
            return
        name = self.style_name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Invalid Name", "Style name cannot be empty.")
            return
        s = self._custom_styles[row]
        s.name = name
        s.key = make_style_key(name)
        s.mode = str(self.style_mode_combo.currentData())
        s.description = self.style_desc_edit.text().strip()
        s.llm_instruction = self.style_instr_edit.toPlainText().strip()
        self._refresh_style_list()
        self.style_list.setCurrentRow(row)

    def _delete_custom_style(self) -> None:
        row = self.style_list.currentRow()
        if 0 <= row < len(self._custom_styles):
            del self._custom_styles[row]
            self._refresh_style_list()

    # ------------------------------------------------------------------
    # Tab 2: Race Prompts (User-Editable Per-Race / Per-Subspecies Snippets)
    # ------------------------------------------------------------------
    def _build_race_prompts_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        prompt_cfg = self._working.get("prompt", {})
        self.race_prompts_enabled_chk = QCheckBox("Enable Per-Race Prompt Snippets")
        self.race_prompts_enabled_chk.setChecked(bool(prompt_cfg.get("race_prompts_enabled", True)))
        layout.addWidget(self.race_prompts_enabled_chk)

        hint = QLabel(
            "Add custom race/subspecies entries (vanilla or modded). By default, entries are sent "
            "ONLY to the Local LLM as an extra guide; check 'Include in Direct Mode (no-LLM prompt)' "
            "to inject a snippet directly without an LLM. You can keep separate entries for the same race. "
            "Matching is flexible and case-insensitive (e.g., 'SLIME', 'cat-morph', 'CAT_MORPH')."
        )
        hint.setObjectName("mutedLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        group = QGroupBox("Configured Race / Subspecies Prompts")
        gl = QHBoxLayout(group)

        left_col = QVBoxLayout()
        self.race_prompt_list = QListWidget()
        left_col.addWidget(self.race_prompt_list, stretch=1)
        r_btns = QHBoxLayout()
        self.add_race_btn = QPushButton("Add Race Prompt")
        self.del_race_btn = QPushButton("Delete")
        self.del_race_btn.setObjectName("dangerButton")
        r_btns.addWidget(self.add_race_btn)
        r_btns.addWidget(self.del_race_btn)
        left_col.addLayout(r_btns)
        gl.addLayout(left_col, stretch=1)

        right_form = QFormLayout()
        self.race_enabled_chk = QCheckBox("Enabled for this race/subspecies")
        self.race_enabled_chk.setChecked(True)
        mode_row = QHBoxLayout()
        self.race_llm_chk = QCheckBox("Send to LLM (as extra guide)")
        self.race_llm_chk.setChecked(True)
        self.race_direct_chk = QCheckBox("Include in Direct Mode (no-LLM prompt)")
        self.race_direct_chk.setChecked(False)
        mode_row.addWidget(self.race_llm_chk)
        mode_row.addSpacing(10)
        mode_row.addWidget(self.race_direct_chk)
        mode_row.addStretch()

        self.race_key_edit = QLineEdit()
        self.race_key_edit.setPlaceholderText("e.g., SLIME, CAT_MORPH, innoxia_raptor_subspecies_falcon")
        self.race_label_edit = QLineEdit()
        self.race_label_edit.setPlaceholderText("Optional friendly label (e.g., Slime LLM Guide)")
        self.race_snippet_edit = QPlainTextEdit()
        self.race_snippet_edit.setPlaceholderText(
            "e.g., translucent glossy slime body, semi-transparent gooey skin, subtle liquid highlights"
        )
        self.race_snippet_edit.setMinimumHeight(110)
        self.save_race_btn = QPushButton("Apply Changes to Selected Race")

        right_form.addRow("", self.race_enabled_chk)
        right_form.addRow("Use In:", mode_row)
        right_form.addRow("Race / Subspecies Key:", self.race_key_edit)
        right_form.addRow("Display Label:", self.race_label_edit)
        right_form.addRow("Prompt Snippet:", self.race_snippet_edit)
        right_form.addRow("", self.save_race_btn)
        gl.addLayout(right_form, stretch=2)

        layout.addWidget(group, stretch=1)
        self.tabs.addTab(self._wrap_scroll(tab), "Race Prompts")

        self.race_prompt_list.currentRowChanged.connect(self._load_selected_race_prompt)
        self.add_race_btn.clicked.connect(self._add_race_prompt)
        self.del_race_btn.clicked.connect(self._delete_race_prompt)
        self.save_race_btn.clicked.connect(self._apply_race_prompt_edits)
        self._refresh_race_prompt_list()

    def _format_race_entry_badge(self, entry: RacePromptEntry) -> str:
        if not entry.enabled:
            return "[OFF]"
        if entry.include_in_llm and entry.include_in_direct:
            return "[ON | LLM+Direct]"
        if entry.include_in_llm:
            return "[ON | LLM]"
        if entry.include_in_direct:
            return "[ON | Direct]"
        return "[ON | Inactive]"

    def _refresh_race_prompt_list(self) -> None:
        self.race_prompt_list.blockSignals(True)
        self.race_prompt_list.clear()
        for entry in self._race_prompts:
            status = self._format_race_entry_badge(entry)
            display = f"{status} {entry.label or entry.race_key}"
            if entry.label and entry.label.lower() != entry.race_key.lower():
                display += f" ({entry.race_key})"
            self.race_prompt_list.addItem(QListWidgetItem(display))
        self.race_prompt_list.blockSignals(False)
        if self._race_prompts:
            self.race_prompt_list.setCurrentRow(0)
            self._load_selected_race_prompt(0)
        else:
            self._load_selected_race_prompt(-1)

    def _load_selected_race_prompt(self, row: int) -> None:
        widgets = (
            self.race_enabled_chk,
            self.race_llm_chk,
            self.race_direct_chk,
            self.race_key_edit,
            self.race_label_edit,
            self.race_snippet_edit,
            self.save_race_btn,
        )
        if 0 <= row < len(self._race_prompts):
            entry = self._race_prompts[row]
            self.race_enabled_chk.setChecked(entry.enabled)
            self.race_llm_chk.setChecked(entry.include_in_llm)
            self.race_direct_chk.setChecked(entry.include_in_direct)
            self.race_key_edit.setText(entry.race_key)
            self.race_label_edit.setText(entry.label)
            self.race_snippet_edit.setPlainText(entry.prompt_snippet)
            for w in widgets:
                w.setEnabled(True)
        else:
            self.race_enabled_chk.setChecked(True)
            self.race_llm_chk.setChecked(True)
            self.race_direct_chk.setChecked(False)
            self.race_key_edit.clear()
            self.race_label_edit.clear()
            self.race_snippet_edit.clear()
            for w in widgets:
                w.setEnabled(False)

    def _add_race_prompt(self) -> None:
        entry = RacePromptEntry(
            race_key=f"RACE_{len(self._race_prompts) + 1}",
            label="",
            prompt_snippet="",
            enabled=True,
            include_in_llm=True,
            include_in_direct=False,
        )
        self._race_prompts.append(entry)
        self._refresh_race_prompt_list()
        idx = len(self._race_prompts) - 1
        self.race_prompt_list.setCurrentRow(idx)
        self.race_key_edit.setFocus()
        self.race_key_edit.selectAll()

    def _apply_race_prompt_edits(self, show_warning: bool = True) -> None:
        row = self.race_prompt_list.currentRow()
        if not (0 <= row < len(self._race_prompts)):
            return
        key = self.race_key_edit.text().strip()
        if not key:
            if show_warning:
                QMessageBox.warning(self, "Invalid Key", "Race / subspecies key cannot be empty.")
            return
        entry = self._race_prompts[row]
        entry.enabled = bool(self.race_enabled_chk.isChecked())
        entry.include_in_llm = bool(self.race_llm_chk.isChecked())
        entry.include_in_direct = bool(self.race_direct_chk.isChecked())
        entry.race_key = key
        entry.label = self.race_label_edit.text().strip()
        entry.prompt_snippet = self.race_snippet_edit.toPlainText().strip()
        self._refresh_race_prompt_list()
        self.race_prompt_list.setCurrentRow(row)

    def _delete_race_prompt(self) -> None:
        row = self.race_prompt_list.currentRow()
        if 0 <= row < len(self._race_prompts):
            del self._race_prompts[row]
            self._refresh_race_prompt_list()

    # ------------------------------------------------------------------
    # Tab 2: Local LLM
    # ------------------------------------------------------------------
    def _build_llm_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        llm_cfg = self._working.get("llm", {})

        prov_group = QGroupBox("LLM Provider")
        pf = QFormLayout(prov_group)
        self.llm_provider_combo = QComboBox()
        self.llm_provider_combo.addItem("OpenAI-Compatible API (LM Studio, Ollama, vLLM, etc.)", "openai")
        self.llm_provider_combo.addItem("KoboldCpp (/api/v1/generate)", "koboldcpp")
        self.llm_provider_combo.addItem("OpenRouter (Cloud — untested live)", "openrouter")
        self.llm_provider_combo.addItem("DeepSeek (Cloud — untested live)", "deepseek")
        self.llm_provider_combo.addItem("NovelAI Text (Cloud — untested live)", "novelai_text")
        self.llm_provider_combo.addItem("OpenAI API (Cloud — untested live)", "openai_cloud")
        self.llm_provider_combo.addItem("Anthropic Claude (Cloud — untested live)", "anthropic")
        self.llm_provider_combo.addItem("Google Gemini (Cloud — untested live)", "gemini")
        self.llm_provider_combo.addItem("AI Horde / Kobold Horde Text (Cloud — untested live)", "aihorde_text")
        idx = self.llm_provider_combo.findData(llm_cfg.get("provider", "openai"))
        self.llm_provider_combo.setCurrentIndex(max(0, idx))
        pf.addRow("Backend:", self.llm_provider_combo)
        layout.addWidget(prov_group)

        oa_group = QGroupBox("OpenAI-Compatible Settings")
        of = QFormLayout(oa_group)
        self.oa_url_edit = QLineEdit(str(llm_cfg.get("openai_base_url", "http://127.0.0.1:1234/v1")))
        self.oa_key_edit = QLineEdit(str(llm_cfg.get("openai_api_key", "")))
        self.oa_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        model_row = QHBoxLayout()
        self.oa_model_combo = QComboBox()
        self.oa_model_combo.setEditable(True)
        self.oa_model_combo.setCurrentText(str(llm_cfg.get("openai_model", "")))
        self.oa_refresh_btn = QPushButton("Fetch Models")
        self.oa_refresh_btn.clicked.connect(self._fetch_openai_models)
        model_row.addWidget(self.oa_model_combo, stretch=1)
        model_row.addWidget(self.oa_refresh_btn)
        of.addRow("Base URL:", self.oa_url_edit)
        of.addRow("API Key (optional):", self.oa_key_edit)
        of.addRow("Model:", model_row)
        layout.addWidget(oa_group)

        kb_group = QGroupBox("KoboldCpp Settings")
        kf = QFormLayout(kb_group)
        self.kb_url_edit = QLineEdit(str(llm_cfg.get("kobold_base_url", "http://127.0.0.1:5001")))
        kf.addRow("Server URL:", self.kb_url_edit)
        layout.addWidget(kb_group)

        cloud_cfg = llm_cfg.get("cloud", {}) if isinstance(llm_cfg.get("cloud"), dict) else {}
        cloud_group = QGroupBox("External / Cloud LLM Settings (Implemented from API docs — untested live)")
        clf = QFormLayout(cloud_group)
        self.cloud_llm_key_edit = QLineEdit(str(cloud_cfg.get("api_key", "")))
        self.cloud_llm_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_llm_url_edit = QLineEdit(str(cloud_cfg.get("base_url", "")))
        self.cloud_llm_url_edit.setPlaceholderText("Leave blank for provider default endpoint")
        self.cloud_llm_model_edit = QLineEdit(str(cloud_cfg.get("model", "")))
        self.cloud_llm_model_edit.setPlaceholderText("Leave blank for provider default model")
        self.cloud_anthropic_ver_edit = QLineEdit(str(cloud_cfg.get("anthropic_version", "2023-06-01")))
        self.cloud_horde_key_edit = QLineEdit(str(cloud_cfg.get("horde_api_key", "0000000000")))
        self.cloud_horde_url_edit = QLineEdit(str(cloud_cfg.get("horde_base_url", "https://aihorde.net")))
        cloud_note = QLabel(
            "Disclaimer: External/commercial LLM providers may moderate, refuse, or block NSFW/adult prompts. "
            "OpenRouter/DeepSeek/NovelAI/OpenAI/Claude/Gemini/AI Horde clients were written from API docs "
            "without live end-to-end testing."
        )
        cloud_note.setObjectName("mutedLabel")
        cloud_note.setWordWrap(True)
        clf.addRow("API Key / Token:", self.cloud_llm_key_edit)
        clf.addRow("Base URL (optional override):", self.cloud_llm_url_edit)
        clf.addRow("Model (optional override):", self.cloud_llm_model_edit)
        clf.addRow("Anthropic Version Header:", self.cloud_anthropic_ver_edit)
        clf.addRow("AI Horde API Key:", self.cloud_horde_key_edit)
        clf.addRow("AI Horde Server URL:", self.cloud_horde_url_edit)
        clf.addRow("", cloud_note)
        layout.addWidget(cloud_group)

        param_group = QGroupBox("Sampling Parameters")
        pmf = QFormLayout(param_group)
        self.llm_use_default_sampling_chk = QCheckBox(
            "Use Backend / Model Default Sampling Settings"
        )
        self.llm_use_default_sampling_chk.setChecked(
            bool(llm_cfg.get("use_default_sampling", False))
        )
        self.llm_sampling_hint = QLabel("")
        self.llm_sampling_hint.setObjectName("mutedLabel")
        self.llm_sampling_hint.setWordWrap(True)

        self.llm_temp_spin = QDoubleSpinBox()
        self.llm_temp_spin.setRange(0.0, 2.0)
        self.llm_temp_spin.setSingleStep(0.05)
        self.llm_temp_spin.setValue(float(llm_cfg.get("temperature", 0.4)))

        self.llm_top_p_spin = QDoubleSpinBox()
        self.llm_top_p_spin.setRange(0.05, 1.0)
        self.llm_top_p_spin.setSingleStep(0.05)
        self.llm_top_p_spin.setValue(float(llm_cfg.get("top_p", 0.9)))

        self.llm_max_tokens_spin = QSpinBox()
        self.llm_max_tokens_spin.setRange(32, 16384)
        self.llm_max_tokens_spin.setValue(int(llm_cfg.get("max_tokens", 1024)))

        self.llm_reasoning_combo = QComboBox()
        for label, key in REASONING_EFFORT_OPTIONS:
            self.llm_reasoning_combo.addItem(label, key)
        saved_reasoning = normalize_reasoning_effort(llm_cfg.get("reasoning_effort", "default"))
        r_idx = self.llm_reasoning_combo.findData(saved_reasoning)
        self.llm_reasoning_combo.setCurrentIndex(r_idx if r_idx >= 0 else 0)

        reasoning_tooltip = (
            "Reasoning / thinking effort sent to providers that support it:\n"
            "• Default: Omit reasoning parameters and use the backend/model's default.\n"
            "• Off: Disable reasoning where supported (omitted on generic OpenAI-compatible\n"
            "  endpoints so models that reject unknown fields won't error).\n"
            "• Low: Light reasoning ('low').\n"
            "• Normal: Balanced reasoning ('medium').\n"
            "• High: Deeper reasoning ('high').\n"
            "• Xhigh: Maximum reasoning ('xhigh' on OpenAI/OpenRouter; mapped to 'high' on\n"
            "  Anthropic/Gemini where xhigh is unavailable).\n\n"
            "Note: Reasoning/thinking tokens count toward Max Tokens. Higher levels can\n"
            "consume most of the token budget and truncate or empty the final prompt if\n"
            "Max Tokens is too low (1024+ is recommended for reasoning models)."
        )
        self.llm_reasoning_info_label = QLabel("ⓘ")
        self.llm_reasoning_info_label.setToolTip(reasoning_tooltip)
        self.llm_reasoning_info_label.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.llm_reasoning_info_label.setStyleSheet(
            "font-size: 13px; font-weight: bold; padding: 0 4px; color: #8ab4f8;"
        )
        self.llm_reasoning_info_label.setAccessibleName("Reasoning effort information")
        self.llm_reasoning_combo.setToolTip(reasoning_tooltip)

        reasoning_row = QHBoxLayout()
        reasoning_row.setContentsMargins(0, 0, 0, 0)
        reasoning_row.addWidget(self.llm_reasoning_combo, stretch=1)
        reasoning_row.addWidget(self.llm_reasoning_info_label)

        self.llm_timeout_spin = QSpinBox()
        self.llm_timeout_spin.setRange(5, 2000)
        self.llm_timeout_spin.setValue(int(llm_cfg.get("timeout_seconds", 300)))

        pmf.addRow("", self.llm_use_default_sampling_chk)
        pmf.addRow("", self.llm_sampling_hint)
        pmf.addRow("Temperature:", self.llm_temp_spin)
        pmf.addRow("Top-P:", self.llm_top_p_spin)
        pmf.addRow("Max Tokens:", self.llm_max_tokens_spin)
        pmf.addRow("Reasoning:", reasoning_row)
        pmf.addRow("Timeout (s):", self.llm_timeout_spin)
        layout.addWidget(param_group)

        self.llm_use_default_sampling_chk.toggled.connect(self._update_llm_sampling_state)
        self._update_llm_sampling_state(self.llm_use_default_sampling_chk.isChecked())

        test_row = QHBoxLayout()
        self.llm_test_btn = QPushButton("Test LLM Connection")
        self.llm_status_label = QLabel("")
        self.llm_status_label.setWordWrap(True)
        self.llm_test_btn.clicked.connect(self._test_llm)
        test_row.addWidget(self.llm_test_btn)
        test_row.addWidget(self.llm_status_label, stretch=1)
        layout.addLayout(test_row)
        layout.addStretch()

        self.tabs.addTab(self._wrap_scroll(tab), "LLM Providers")

    def _update_llm_sampling_state(self, use_defaults: bool) -> None:
        self.llm_temp_spin.setEnabled(not use_defaults)
        self.llm_top_p_spin.setEnabled(not use_defaults)
        # Keep Max Tokens, Reasoning, and Timeout (s) editable regardless of toggle state.
        self.llm_max_tokens_spin.setEnabled(True)
        self.llm_reasoning_combo.setEnabled(True)
        self.llm_timeout_spin.setEnabled(True)
        if use_defaults:
            self.llm_sampling_hint.setText(
                "Backend / model defaults active — temperature and top_p will be omitted from API requests."
            )
        else:
            self.llm_sampling_hint.setText(
                "Custom sampling active — temperature and top_p below will be sent with each API request."
            )

    def _collect_llm_cfg(self) -> dict:
        return {
            "enabled": bool(self._working.get("llm", {}).get("enabled", False)),
            "provider": str(self.llm_provider_combo.currentData()),
            "openai_base_url": self.oa_url_edit.text().strip(),
            "openai_api_key": self.oa_key_edit.text().strip(),
            "openai_model": self.oa_model_combo.currentText().strip(),
            "kobold_base_url": self.kb_url_edit.text().strip(),
            "cloud": {
                "api_key": self.cloud_llm_key_edit.text().strip(),
                "base_url": self.cloud_llm_url_edit.text().strip(),
                "model": self.cloud_llm_model_edit.text().strip(),
                "anthropic_version": self.cloud_anthropic_ver_edit.text().strip() or "2023-06-01",
                "horde_api_key": self.cloud_horde_key_edit.text().strip() or "0000000000",
                "horde_base_url": self.cloud_horde_url_edit.text().strip() or "https://aihorde.net",
            },
            "use_default_sampling": bool(self.llm_use_default_sampling_chk.isChecked()),
            "temperature": float(self.llm_temp_spin.value()),
            "top_p": float(self.llm_top_p_spin.value()),
            "max_tokens": int(self.llm_max_tokens_spin.value()),
            "reasoning_effort": str(self.llm_reasoning_combo.currentData() or "default"),
            "timeout_seconds": int(self.llm_timeout_spin.value()),
        }

    def _fetch_openai_models(self) -> None:
        try:
            models = list_openai_models(
                self.oa_url_edit.text().strip(),
                api_key=self.oa_key_edit.text().strip(),
            )
            current = self.oa_model_combo.currentText()
            self.oa_model_combo.clear()
            self.oa_model_combo.addItems(models)
            if current:
                self.oa_model_combo.setCurrentText(current)
            self.llm_status_label.setText(f"Loaded {len(models)} model(s).")
        except Exception as exc:
            self.llm_status_label.setText(f"Failed to fetch models: {exc}")

    def _test_llm(self) -> None:
        ok, msg = test_llm_connection(self._collect_llm_cfg())
        self.llm_status_label.setText(("✅ " if ok else "❌ ") + msg)

    # ------------------------------------------------------------------
    # Tab 3: Image Backends (ComfyUI & A1111 / Forge-neo)
    # ------------------------------------------------------------------
    def _build_image_backend_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        img_cfg = self._working.get("image_backend", {})
        comfy = img_cfg.get("comfyui", {})
        a1111 = img_cfg.get("a1111", {})

        prov_row = QHBoxLayout()
        prov_row.addWidget(QLabel("Active Image Generator:"))
        self.img_provider_combo = QComboBox()
        self.img_provider_combo.addItem("ComfyUI / ComfyUI Desktop", "comfyui")
        self.img_provider_combo.addItem("A1111 / Forge-neo", "a1111")
        self.img_provider_combo.addItem("AI Horde / Stable Horde (Cloud — untested live)", "aihorde")
        self.img_provider_combo.addItem("NovelAI Image (Cloud — untested live)", "novelai")
        self.img_provider_combo.addItem("OpenAI Images (Cloud — untested live)", "openai_images")
        self.img_provider_combo.addItem("Google Imagen / Gemini (Cloud — untested live)", "gemini_imagen")
        idx = self.img_provider_combo.findData(img_cfg.get("provider", "comfyui"))
        self.img_provider_combo.setCurrentIndex(max(0, idx))
        prov_row.addWidget(self.img_provider_combo, stretch=1)
        layout.addLayout(prov_row)

        sub_tabs = QTabWidget()
        layout.addWidget(sub_tabs, stretch=1)

        # --- ComfyUI ---
        c_tab = QWidget()
        cf = QFormLayout(c_tab)
        self.c_url_edit = QLineEdit(str(comfy.get("base_url", "http://127.0.0.1:8188")))
        wf_row = QHBoxLayout()
        self.c_wf_edit = QLineEdit(str(comfy.get("workflow_path", "")))
        wf_browse = QPushButton("Browse JSON...")
        wf_browse.clicked.connect(self._browse_comfy_workflow)
        wf_row.addWidget(self.c_wf_edit, stretch=1)
        wf_row.addWidget(wf_browse)

        self.c_pos_node = QLineEdit(str(comfy.get("positive_node_id", "")))
        self.c_pos_node.setPlaceholderText("Auto-detect or {{POSITIVE_PROMPT}}")
        self.c_neg_node = QLineEdit(str(comfy.get("negative_node_id", "")))
        self.c_neg_node.setPlaceholderText("Auto-detect or {{NEGATIVE_PROMPT}}")
        self.c_samp_node = QLineEdit(str(comfy.get("sampler_node_id", "")))
        self.c_samp_node.setPlaceholderText("Auto-detect KSampler")

        c_dims = QHBoxLayout()
        self.c_width = QSpinBox(); self.c_width.setRange(256, 2048); self.c_width.setSingleStep(64); self.c_width.setValue(int(comfy.get("width", 832)))
        self.c_height = QSpinBox(); self.c_height.setRange(256, 2048); self.c_height.setSingleStep(64); self.c_height.setValue(int(comfy.get("height", 1216)))
        self.c_steps = QSpinBox(); self.c_steps.setRange(1, 150); self.c_steps.setValue(int(comfy.get("steps", 24)))
        self.c_cfg = QDoubleSpinBox(); self.c_cfg.setRange(1.0, 30.0); self.c_cfg.setSingleStep(0.5); self.c_cfg.setValue(float(comfy.get("cfg", 6.5)))
        self.c_seed = QSpinBox(); self.c_seed.setRange(-1, 2147483647); self.c_seed.setValue(int(comfy.get("seed", -1)))
        for lbl, w in (("W:", self.c_width), ("H:", self.c_height), ("Steps:", self.c_steps), ("CFG:", self.c_cfg), ("Seed (-1=rand):", self.c_seed)):
            c_dims.addWidget(QLabel(lbl))
            c_dims.addWidget(w)

        c_test_row = QHBoxLayout()
        self.c_test_btn = QPushButton("Test ComfyUI Connection")
        self.c_status = QLabel("")
        self.c_status.setWordWrap(True)
        self.c_test_btn.clicked.connect(self._test_comfy)
        c_test_row.addWidget(self.c_test_btn)
        c_test_row.addWidget(self.c_status, stretch=1)

        cf.addRow("ComfyUI URL:", self.c_url_edit)
        cf.addRow("API Workflow JSON:", wf_row)
        cf.addRow("Positive Node ID:", self.c_pos_node)
        cf.addRow("Negative Node ID:", self.c_neg_node)
        cf.addRow("Sampler Node ID:", self.c_samp_node)
        cf.addRow("Parameters:", c_dims)
        cf.addRow("", c_test_row)
        sub_tabs.addTab(self._wrap_scroll(c_tab), "ComfyUI / Desktop")

        # --- A1111 / Forge-neo ---
        a_tab = QWidget()
        av = QVBoxLayout(a_tab)
        af = QFormLayout()
        self.a_url_edit = QLineEdit(str(a1111.get("base_url", "http://127.0.0.1:7860")))

        ckpt_row = QHBoxLayout()
        self.a_ckpt_combo = QComboBox(); self.a_ckpt_combo.setEditable(True)
        self.a_ckpt_combo.setCurrentText(str(a1111.get("checkpoint", "")))
        a_fetch_btn = QPushButton("Refresh from Server")
        a_fetch_btn.clicked.connect(self._refresh_a1111_assets)
        ckpt_row.addWidget(self.a_ckpt_combo, stretch=1)
        ckpt_row.addWidget(a_fetch_btn)

        sampler_row = QHBoxLayout()
        self.a_sampler_combo = QComboBox(); self.a_sampler_combo.setEditable(True)
        self.a_sampler_combo.addItems(["DPM++ 2M Karras", "DPM++ 2M", "Euler a", "Euler", "DPM++ SDE Karras"])
        self.a_sampler_combo.setCurrentText(str(a1111.get("sampler_name", "DPM++ 2M Karras")))
        self.a_scheduler_combo = QComboBox(); self.a_scheduler_combo.setEditable(True)
        self.a_scheduler_combo.addItems(DEFAULT_A1111_SCHEDULERS)
        self.a_scheduler_combo.setCurrentText(str(a1111.get("scheduler", "Automatic")))
        sampler_row.addWidget(self.a_sampler_combo, stretch=1)
        sampler_row.addWidget(QLabel("Schedule Type:"))
        sampler_row.addWidget(self.a_scheduler_combo, stretch=1)

        a_dims = QHBoxLayout()
        self.a_width = QSpinBox(); self.a_width.setRange(256, 2048); self.a_width.setSingleStep(64); self.a_width.setValue(int(a1111.get("width", 832)))
        self.a_height = QSpinBox(); self.a_height.setRange(256, 2048); self.a_height.setSingleStep(64); self.a_height.setValue(int(a1111.get("height", 1216)))
        self.a_steps = QSpinBox(); self.a_steps.setRange(1, 150); self.a_steps.setValue(int(a1111.get("steps", 24)))
        self.a_cfg = QDoubleSpinBox(); self.a_cfg.setRange(1.0, 30.0); self.a_cfg.setSingleStep(0.5); self.a_cfg.setValue(float(a1111.get("cfg_scale", 6.5)))
        self.a_seed = QSpinBox(); self.a_seed.setRange(-1, 2147483647); self.a_seed.setValue(int(a1111.get("seed", -1)))
        for lbl, w in (("W:", self.a_width), ("H:", self.a_height), ("Steps:", self.a_steps), ("CFG:", self.a_cfg), ("Seed (-1=rand):", self.a_seed)):
            a_dims.addWidget(QLabel(lbl))
            a_dims.addWidget(w)

        af.addRow("WebUI URL:", self.a_url_edit)
        af.addRow("Checkpoint:", ckpt_row)
        af.addRow("Sampler:", sampler_row)
        af.addRow("Parameters:", a_dims)
        av.addLayout(af)

        lora_group = QGroupBox("LoRA List & Weights")
        lv = QVBoxLayout(lora_group)
        self.lora_table = QTableWidget(0, 3)
        self.lora_table.setHorizontalHeaderLabels(["Enabled", "LoRA Name", "Weight"])
        self.lora_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lv.addWidget(self.lora_table)
        lb_row = QHBoxLayout()
        add_lora_btn = QPushButton("Add LoRA Row")
        rem_lora_btn = QPushButton("Remove Selected")
        fetch_lora_btn = QPushButton("Pick From Server...")
        add_lora_btn.clicked.connect(lambda: self._add_lora_row(True, "", 1.0))
        rem_lora_btn.clicked.connect(self._remove_selected_lora)
        fetch_lora_btn.clicked.connect(self._pick_a1111_lora)
        lb_row.addWidget(add_lora_btn)
        lb_row.addWidget(rem_lora_btn)
        lb_row.addWidget(fetch_lora_btn)
        lb_row.addStretch()
        lv.addLayout(lb_row)
        av.addWidget(lora_group)

        for raw in a1111.get("loras", []):
            if isinstance(raw, dict):
                e = LoraEntry.from_dict(raw)
                self._add_lora_row(e.enabled, e.name, e.weight)

        a_test_row = QHBoxLayout()
        a_test_btn = QPushButton("Test A1111 / Forge-neo")
        self.a_status = QLabel("")
        self.a_status.setWordWrap(True)
        a_test_btn.clicked.connect(self._test_a1111)
        a_test_row.addWidget(a_test_btn)
        a_test_row.addWidget(self.a_status, stretch=1)
        av.addLayout(a_test_row)

        sub_tabs.addTab(self._wrap_scroll(a_tab), "A1111 / Forge-neo")

        # --- External / Cloud APIs ---
        ext_tab = QWidget()
        ev = QVBoxLayout(ext_tab)

        disclaimer = QLabel(
            "DISCLAIMER (External / Paid Image Services): Third-party and commercial providers "
            "(OpenAI Images, Google Imagen, NovelAI, AI Horde workers, etc.) enforce their own "
            "content policies and may restrict, filter, refuse, or block NSFW, adult, or risqué "
            "content. These cloud integrations were implemented from API docs without live "
            "end-to-end testing."
        )
        disclaimer.setWordWrap(True)
        disclaimer.setStyleSheet(
            "background-color: #3a2626; border: 1px solid #8a4343; border-radius: 5px; "
            "padding: 8px 10px; color: #ffd9d9; font-weight: 500;"
        )
        ev.addWidget(disclaimer)
        self.cloud_nsfw_disclaimer = disclaimer

        horde_cfg = img_cfg.get("aihorde", {})
        h_group = QGroupBox("AI Horde / Stable Horde (Async v2)")
        hf = QFormLayout(h_group)
        self.horde_url_edit = QLineEdit(str(horde_cfg.get("base_url", "https://aihorde.net")))
        self.horde_key_edit = QLineEdit(str(horde_cfg.get("api_key", "0000000000")))
        self.horde_model_edit = QLineEdit(str(horde_cfg.get("model", "")))
        self.horde_model_edit.setPlaceholderText("Optional model name (blank = worker default)")
        self.horde_nsfw_chk = QCheckBox("Allow NSFW requests (subject to worker availability)")
        self.horde_nsfw_chk.setChecked(bool(horde_cfg.get("nsfw", True)))
        hf.addRow("Base URL:", self.horde_url_edit)
        hf.addRow("API Key (0000000000 = anon):", self.horde_key_edit)
        hf.addRow("Model:", self.horde_model_edit)
        hf.addRow("", self.horde_nsfw_chk)
        ev.addWidget(h_group)

        nai_cfg = img_cfg.get("novelai", {})
        n_group = QGroupBox("NovelAI Image (image.novelai.net)")
        nf = QFormLayout(n_group)
        self.nai_url_edit = QLineEdit(str(nai_cfg.get("base_url", "https://image.novelai.net")))
        self.nai_key_edit = QLineEdit(str(nai_cfg.get("api_key", "")))
        self.nai_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.nai_model_edit = QLineEdit(str(nai_cfg.get("model", "nai-diffusion-4-5-curated")))
        nf.addRow("Base URL:", self.nai_url_edit)
        nf.addRow("Bearer Token / API Key:", self.nai_key_edit)
        nf.addRow("Model:", self.nai_model_edit)
        ev.addWidget(n_group)

        oai_img = img_cfg.get("openai_images", {})
        oi_group = QGroupBox("OpenAI Images API")
        oif = QFormLayout(oi_group)
        self.oai_img_key_edit = QLineEdit(str(oai_img.get("api_key", "")))
        self.oai_img_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.oai_img_model_edit = QLineEdit(str(oai_img.get("model", "gpt-image-1")))
        self.oai_img_size_edit = QLineEdit(str(oai_img.get("size", "1024x1536")))
        oif.addRow("API Key:", self.oai_img_key_edit)
        oif.addRow("Model:", self.oai_img_model_edit)
        oif.addRow("Size:", self.oai_img_size_edit)
        ev.addWidget(oi_group)

        gem_img = img_cfg.get("gemini_imagen", {})
        gi_group = QGroupBox("Google Imagen (Gemini API Key)")
        gif = QFormLayout(gi_group)
        self.gem_img_key_edit = QLineEdit(str(gem_img.get("api_key", "")))
        self.gem_img_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gem_img_model_edit = QLineEdit(str(gem_img.get("model", "imagen-3.0-generate-002")))
        self.gem_img_ratio_edit = QLineEdit(str(gem_img.get("aspect_ratio", "3:4")))
        gif.addRow("API Key:", self.gem_img_key_edit)
        gif.addRow("Model:", self.gem_img_model_edit)
        gif.addRow("Aspect Ratio:", self.gem_img_ratio_edit)
        ev.addWidget(gi_group)
        ev.addStretch()

        sub_tabs.addTab(self._wrap_scroll(ext_tab), "External / Cloud APIs")
        self.tabs.addTab(tab, "Image Backends")

    def _browse_comfy_workflow(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select ComfyUI API Workflow JSON", "", "JSON Files (*.json)"
        )
        if path:
            self.c_wf_edit.setText(path)

    def _test_comfy(self) -> None:
        ok, msg = test_comfyui_connection({"base_url": self.c_url_edit.text().strip()})
        self.c_status.setText(("✅ " if ok else "❌ ") + msg)

    def _populate_combo_preserve_text(self, combo: QComboBox, items: List[str]) -> None:
        current = combo.currentText().strip()
        combo.clear()
        combo.addItems(items)
        if current:
            combo.setCurrentText(current)

    def _test_a1111(self) -> None:
        cfg = {"base_url": self.a_url_edit.text().strip()}
        ok, msg = test_a1111_connection(cfg, probe_schedulers=False)
        if ok:
            schedulers = fetch_a1111_schedulers(cfg, timeout=5)
            if schedulers:
                self._populate_combo_preserve_text(self.a_scheduler_combo, schedulers)
                if msg.endswith("found)."):
                    msg = msg[:-7] + f"found, {len(schedulers)} scheduler(s))."
        self.a_status.setText(("✅ " if ok else "❌ ") + msg)

    def _refresh_a1111_assets(self) -> None:
        cfg = {"base_url": self.a_url_edit.text().strip()}
        try:
            ckpts = fetch_a1111_checkpoints(cfg)
            self._populate_combo_preserve_text(self.a_ckpt_combo, ckpts)

            samplers = fetch_a1111_samplers(cfg)
            if samplers:
                self._populate_combo_preserve_text(self.a_sampler_combo, samplers)

            schedulers = fetch_a1111_schedulers(cfg)
            if schedulers:
                self._populate_combo_preserve_text(self.a_scheduler_combo, schedulers)
                sched_msg = f", {len(schedulers)} scheduler(s)"
            else:
                sched_msg = " (schedulers endpoint unavailable; using fallback list)"

            self.a_status.setText(
                f"Loaded {len(ckpts)} checkpoint(s), {len(samplers)} sampler(s){sched_msg}."
            )
        except Exception as exc:
            self.a_status.setText(f"Failed to refresh server assets: {exc}")

    def _add_lora_row(self, enabled: bool, name: str, weight: float) -> None:
        row = self.lora_table.rowCount()
        self.lora_table.insertRow(row)
        chk = QCheckBox()
        chk.setChecked(enabled)
        self.lora_table.setCellWidget(row, 0, chk)
        self.lora_table.setItem(row, 1, QTableWidgetItem(name))
        self.lora_table.setItem(row, 2, QTableWidgetItem(f"{weight:.2f}"))

    def _remove_selected_lora(self) -> None:
        row = self.lora_table.currentRow()
        if row >= 0:
            self.lora_table.removeRow(row)

    def _pick_a1111_lora(self) -> None:
        try:
            names = fetch_a1111_loras({"base_url": self.a_url_edit.text().strip()})
        except Exception as exc:
            QMessageBox.warning(self, "LoRA Fetch Failed", str(exc))
            return
        if not names:
            QMessageBox.information(self, "No LoRAs", "Server returned no LoRAs.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Add LoRA from Server")
        dlg.resize(360, 420)
        vl = QVBoxLayout(dlg)
        lw = QListWidget()
        lw.addItems(names)
        vl.addWidget(lw)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        vl.addWidget(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted and lw.currentItem():
            self._add_lora_row(True, lw.currentItem().text(), 1.0)

    def _collect_loras(self) -> List[dict]:
        out: List[dict] = []
        for r in range(self.lora_table.rowCount()):
            chk = self.lora_table.cellWidget(r, 0)
            enabled = bool(chk.isChecked()) if isinstance(chk, QCheckBox) else True
            name_item = self.lora_table.item(r, 1)
            weight_item = self.lora_table.item(r, 2)
            name = name_item.text().strip() if name_item else ""
            if not name:
                continue
            try:
                weight = float(weight_item.text()) if weight_item else 1.0
            except ValueError:
                weight = 1.0
            out.append({"name": name, "weight": weight, "enabled": enabled})
        return out

    # ------------------------------------------------------------------
    # Tab 5: Game Settings (Lilith's Throne & Fork-Specific Options)
    # ------------------------------------------------------------------
    def _build_game_settings_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        game_cfg = self._working.get("game", {})
        self._age_offset_initialized = bool(game_cfg.get("age_offset_initialized", False))
        self._age_offset_user_edited = False

        age_group = QGroupBox("Character Age Calculation (Vanilla & Forks)")
        age_form = QFormLayout(age_group)

        self.game_age_offset_spin = QSpinBox()
        self.game_age_offset_spin.setRange(0, 100)
        try:
            init_offset = max(0, int(game_cfg.get("age_offset", DEFAULT_AGE_OFFSET)))
        except (TypeError, ValueError):
            init_offset = DEFAULT_AGE_OFFSET
        self.game_age_offset_spin.setValue(init_offset)
        self.game_age_offset_spin.valueChanged.connect(self._on_age_offset_manually_changed)

        self.fetch_min_age_btn = QPushButton("Fetch from properties.xml")
        self.fetch_min_age_btn.clicked.connect(lambda _checked=False: self._fetch_min_age_from_properties())

        offset_row = QHBoxLayout()
        offset_row.addWidget(self.game_age_offset_spin)
        offset_row.addWidget(self.fetch_min_age_btn)
        offset_row.addStretch()

        self.age_offset_status_label = QLabel("")
        self.age_offset_status_label.setWordWrap(True)

        self.age_offset_info_label = QLabel(
            "What this is for: Lilith's Throne calculates NPC ages by adding a minimum-age offset to "
            "(current in-game year − birth year), and clamps both actual and apparent ages to at least this value. "
            "Standard Lilith's Throne uses 18, while some forks store a custom <minAge value=\"...\"/> inside "
            "<Game Root>/data/properties.xml (for example, 3).\n"
            "When to change it: Leave at 18 for standard Lilith's Throne. If you play a fork or modded build "
            "and NPC ages in LT-AIPortrait-Bridge don't match in-game ages, click 'Fetch from properties.xml' "
            "or compare an NPC's in-game age against their birth year and enter the difference here."
        )
        self.age_offset_info_label.setObjectName("mutedLabel")
        self.age_offset_info_label.setWordWrap(True)

        age_form.addRow("Age Offset (minAge):", offset_row)
        age_form.addRow("", self.age_offset_status_label)
        age_form.addRow("", self.age_offset_info_label)
        layout.addWidget(age_group)
        layout.addStretch()

        self.tabs.addTab(self._wrap_scroll(tab), "Game Settings")

    def _on_age_offset_manually_changed(self, _value: int) -> None:
        self._age_offset_user_edited = True

    def _set_age_offset_status(self, message: str, ok: bool) -> None:
        colour = "#4ade80" if ok else "#f87171"
        self.age_offset_status_label.setStyleSheet(f"color: {colour}; font-weight: 500;")
        self.age_offset_status_label.setText(message)

    def _fetch_min_age_from_properties(self, game_folder_override: str | None = None) -> None:
        if isinstance(game_folder_override, str) and game_folder_override.strip():
            game_folder = game_folder_override.strip()
        elif hasattr(self, "game_dir_edit") and self.game_dir_edit.text().strip():
            game_folder = self.game_dir_edit.text().strip()
        else:
            game_folder = str(self._working.get("game_folder", "")).strip()
            if not game_folder and hasattr(self, "save_dir_edit") and self.save_dir_edit.text().strip():
                game_folder = self.save_dir_edit.text().strip()
        if not game_folder:
            self._set_age_offset_status(
                "No Game Root Folder is configured yet. Set your Game Root Folder in the Paths tab, "
                "or check the age offset manually in-game by comparing an NPC's birth year to their actual age "
                "and using the difference as the Age Offset.",
                ok=False,
            )
            return

        result = read_min_age_from_properties(game_folder)
        if result.status == "found" and result.min_age is not None:
            self.game_age_offset_spin.blockSignals(True)
            self.game_age_offset_spin.setValue(result.min_age)
            self.game_age_offset_spin.blockSignals(False)
            self._age_offset_initialized = True
            self._age_offset_user_edited = True
            self._set_age_offset_status(
                f"Fetched <minAge value=\"{result.min_age}\"/> from data/properties.xml — "
                f"Age Offset set to {result.min_age}.",
                ok=True,
            )
        elif result.status == "missing_tag":
            self._set_age_offset_status(
                "<minAge> was not found in data/properties.xml (standard Lilith's Throne does not include this setting; "
                "default offset is 18). If ages still look off, check the age offset manually in-game by comparing "
                "an NPC's birth year to their actual age and using the difference as the Age Offset.",
                ok=False,
            )
        elif result.status == "missing_file":
            self._set_age_offset_status(
                "Could not find data/properties.xml in the selected Game Root Folder. Verify your Game Root Folder "
                "in the Paths tab, or check the age offset manually in-game by comparing an NPC's birth year to their "
                "actual age and using the difference as the Age Offset.",
                ok=False,
            )
        else:
            self._set_age_offset_status(
                f"Failed to read <minAge> from data/properties.xml ({result.error}). Please check the age offset "
                "manually in-game by comparing an NPC's birth year to their actual age and using the difference as "
                "the Age Offset.",
                ok=False,
            )

    # ------------------------------------------------------------------
    # Tab 6: Game & Save Paths
    # ------------------------------------------------------------------
    def _build_paths_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)

        self.game_dir_edit = QLineEdit(str(self._working.get("game_folder", "")))
        gd_btn = QPushButton("Browse...")
        gd_btn.clicked.connect(self._pick_game_root_dir)
        gd_row = QHBoxLayout(); gd_row.addWidget(self.game_dir_edit, stretch=1); gd_row.addWidget(gd_btn)

        self.save_dir_edit = QLineEdit(str(self._working.get("save_folder", "")))
        sd_btn = QPushButton("Browse...")
        sd_btn.clicked.connect(lambda: self._pick_dir(self.save_dir_edit, "Select Saves Folder"))
        sd_row = QHBoxLayout(); sd_row.addWidget(self.save_dir_edit, stretch=1); sd_row.addWidget(sd_btn)

        self.include_player_chk = QCheckBox("Include <playerCharacter> in character list")
        self.include_player_chk.setChecked(bool(self._working.get("include_player", True)))

        form.addRow("Game Root Folder:", gd_row)
        form.addRow("Save Folder (optional override):", sd_row)
        form.addRow("", self.include_player_chk)

        note = QLabel(
            "Portraits are always saved inside <Game Root>/data/images/<game_id>/characters/<character_id>/.\n"
            "Missing <game_id> and <character_id> folders are created automatically when saving."
        )
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        form.addRow("", note)
        self.tabs.addTab(self._wrap_scroll(tab), "Paths")

    def _pick_game_root_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Select Lilith's Throne Game Folder", self.game_dir_edit.text() or ""
        )
        if not chosen:
            return
        self.game_dir_edit.setText(chosen)
        # First-time automatic check when the game folder is selected for the first time.
        if not self._age_offset_initialized and not self._age_offset_user_edited:
            result = read_min_age_from_properties(chosen)
            self.game_age_offset_spin.blockSignals(True)
            if result.status == "found" and result.min_age is not None:
                self.game_age_offset_spin.setValue(result.min_age)
                self._set_age_offset_status(
                    f"Auto-fetched <minAge value=\"{result.min_age}\"/> from data/properties.xml — "
                    f"Age Offset set to {result.min_age}.",
                    ok=True,
                )
            else:
                self.game_age_offset_spin.setValue(DEFAULT_AGE_OFFSET)
            self.game_age_offset_spin.blockSignals(False)
            self._age_offset_initialized = True

    @staticmethod
    def _wrap_scroll(content: QWidget) -> QScrollArea:
        """Wrap a tab page in a resizable scroll area so dialogs never overflow smaller screens."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(content)
        return scroll

    def _pick_dir(self, target: QLineEdit, title: str) -> None:
        chosen = QFileDialog.getExistingDirectory(self, title, target.text() or "")
        if chosen:
            target.setText(chosen)

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------
    def _on_save(self) -> None:
        if self._active_bp_key:
            self._bp_drafts[self._active_bp_key] = self.base_prompt_edit.toPlainText()
        for preset in self._base_prompts:
            if not preset.built_in and preset.key in self._bp_drafts:
                preset.text = self._bp_drafts[preset.key]

        prompt_section = self._working.setdefault("prompt", {})
        prompt_section["base_prompt_key"] = self._active_bp_key
        prompt_section["base_prompt"] = self.base_prompt_edit.toPlainText()
        prompt_section["race_prompts_enabled"] = bool(self.race_prompts_enabled_chk.isChecked())
        # Commit any active edits in the Race Prompts editor before saving.
        self._apply_race_prompt_edits(show_warning=False)
        self._working["llm"] = self._collect_llm_cfg()
        self._working["image_backend"] = {
            "provider": str(self.img_provider_combo.currentData()),
            "comfyui": {
                "base_url": self.c_url_edit.text().strip(),
                "workflow_path": self.c_wf_edit.text().strip(),
                "positive_node_id": self.c_pos_node.text().strip(),
                "negative_node_id": self.c_neg_node.text().strip(),
                "sampler_node_id": self.c_samp_node.text().strip(),
                "width": int(self.c_width.value()),
                "height": int(self.c_height.value()),
                "steps": int(self.c_steps.value()),
                "cfg": float(self.c_cfg.value()),
                "seed": int(self.c_seed.value()),
                "poll_interval": float(
                    self._working.get("image_backend", {}).get("comfyui", {}).get("poll_interval", 1.0)
                ),
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("comfyui", {}).get("timeout_seconds", 180)
                ),
            },
            "a1111": {
                "base_url": self.a_url_edit.text().strip(),
                "checkpoint": self.a_ckpt_combo.currentText().strip(),
                "sampler_name": self.a_sampler_combo.currentText().strip(),
                "scheduler": self.a_scheduler_combo.currentText().strip(),
                "width": int(self.a_width.value()),
                "height": int(self.a_height.value()),
                "steps": int(self.a_steps.value()),
                "cfg_scale": float(self.a_cfg.value()),
                "seed": int(self.a_seed.value()),
                "loras": self._collect_loras(),
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("a1111", {}).get("timeout_seconds", 180)
                ),
            },
            "aihorde": {
                "base_url": self.horde_url_edit.text().strip() or "https://aihorde.net",
                "api_key": self.horde_key_edit.text().strip() or "0000000000",
                "model": self.horde_model_edit.text().strip(),
                "sampler_name": str(
                    self._working.get("image_backend", {}).get("aihorde", {}).get("sampler_name", "k_euler_a")
                ),
                "width": int(self._working.get("image_backend", {}).get("aihorde", {}).get("width", 832)),
                "height": int(self._working.get("image_backend", {}).get("aihorde", {}).get("height", 1216)),
                "steps": int(self._working.get("image_backend", {}).get("aihorde", {}).get("steps", 25)),
                "cfg_scale": float(self._working.get("image_backend", {}).get("aihorde", {}).get("cfg_scale", 6.5)),
                "seed": str(self._working.get("image_backend", {}).get("aihorde", {}).get("seed", "")),
                "nsfw": bool(self.horde_nsfw_chk.isChecked()),
                "poll_interval": float(
                    self._working.get("image_backend", {}).get("aihorde", {}).get("poll_interval", 2.0)
                ),
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("aihorde", {}).get("timeout_seconds", 240)
                ),
            },
            "novelai": {
                "base_url": self.nai_url_edit.text().strip() or "https://image.novelai.net",
                "api_key": self.nai_key_edit.text().strip(),
                "model": self.nai_model_edit.text().strip() or "nai-diffusion-4-5-curated",
                "sampler": str(
                    self._working.get("image_backend", {}).get("novelai", {}).get("sampler", "k_euler")
                ),
                "width": int(self._working.get("image_backend", {}).get("novelai", {}).get("width", 832)),
                "height": int(self._working.get("image_backend", {}).get("novelai", {}).get("height", 1216)),
                "steps": int(self._working.get("image_backend", {}).get("novelai", {}).get("steps", 28)),
                "scale": float(self._working.get("image_backend", {}).get("novelai", {}).get("scale", 5.0)),
                "seed": int(self._working.get("image_backend", {}).get("novelai", {}).get("seed", -1)),
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("novelai", {}).get("timeout_seconds", 120)
                ),
            },
            "openai_images": {
                "base_url": str(
                    self._working.get("image_backend", {}).get("openai_images", {}).get("base_url", "https://api.openai.com/v1")
                ),
                "api_key": self.oai_img_key_edit.text().strip(),
                "model": self.oai_img_model_edit.text().strip() or "gpt-image-1",
                "size": self.oai_img_size_edit.text().strip() or "1024x1536",
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("openai_images", {}).get("timeout_seconds", 120)
                ),
            },
            "gemini_imagen": {
                "base_url": str(
                    self._working.get("image_backend", {}).get("gemini_imagen", {}).get("base_url", "https://generativelanguage.googleapis.com/v1beta")
                ),
                "api_key": self.gem_img_key_edit.text().strip(),
                "model": self.gem_img_model_edit.text().strip() or "imagen-3.0-generate-002",
                "aspect_ratio": self.gem_img_ratio_edit.text().strip() or "3:4",
                "timeout_seconds": int(
                    self._working.get("image_backend", {}).get("gemini_imagen", {}).get("timeout_seconds", 120)
                ),
            },
        }
        game_folder_val = self.game_dir_edit.text().strip()
        self._working["game_folder"] = game_folder_val
        self._working["save_folder"] = self.save_dir_edit.text().strip()
        self._working["include_player"] = bool(self.include_player_chk.isChecked())

        # If a game folder was typed/set for the very first time without manual offset edits,
        # auto-fetch <minAge> once; otherwise preserve the user's configured value.
        age_offset_val = int(self.game_age_offset_spin.value())
        age_init = bool(self._age_offset_initialized or self._age_offset_user_edited)
        if game_folder_val and not age_init:
            result = read_min_age_from_properties(game_folder_val)
            age_offset_val = (
                result.min_age
                if (result.status == "found" and result.min_age is not None)
                else DEFAULT_AGE_OFFSET
            )
            age_init = True
        self._working["game"] = {
            "age_offset": max(0, age_offset_val),
            "age_offset_initialized": age_init,
        }

        self.config.data = self._working
        self.config.set_custom_styles(self._custom_styles)
        self.config.set_custom_base_prompts([p for p in self._base_prompts if not p.built_in])
        self.config.set_race_prompts(self._race_prompts)
        self.config.save()
        self.accept()
