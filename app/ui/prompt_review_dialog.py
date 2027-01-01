"""Mandatory prompt review dialog shown before every image generation call.

Provides explicit Accept, Edit, Retry, and Cancel actions as required, plus an
editable Generation Parameters section (Seed, Sampler, Scheduler, Width × Height)
adapted to the currently active image backend.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.image_backends import DEFAULT_A1111_SCHEDULERS


class PromptReviewDialog(QDialog):
    """Modal dialog displaying the generated prompt & parameters for user approval before rendering."""

    ACTION_CANCEL = 0
    ACTION_ACCEPT = 1
    ACTION_RETRY = 2

    def __init__(
        self,
        character_label: str,
        positive_prompt: str,
        negative_prompt: str,
        source_label: str,
        style_label: str,
        clothing_label: str,
        quality_note: str,
        provider_label: str = "",
        provider_capabilities: Optional[Dict[str, bool]] = None,
        gen_params: Optional[Dict[str, Any]] = None,
        start_editing: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Review Portrait Prompt — {character_label}")
        self.setSizeGripEnabled(True)
        self.resize(780, 620)
        self.result_action = self.ACTION_CANCEL
        self._is_editing = False
        self._caps = dict(
            provider_capabilities
            if provider_capabilities is not None
            else {"seed": True, "sampler": True, "scheduler": True, "steps": True, "cfg": True, "size": True}
        )
        params = dict(gen_params or {})

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        meta = QLabel(
            f"<b>Character:</b> {character_label} &nbsp;|&nbsp; "
            f"<b>Source:</b> {source_label} &nbsp;|&nbsp; "
            f"<b>Style:</b> {style_label} &nbsp;|&nbsp; "
            f"<b>Clothing:</b> {clothing_label}"
        )
        meta.setWordWrap(True)
        layout.addWidget(meta)

        if quality_note:
            qn = QLabel(quality_note)
            qn.setObjectName("mutedLabel")
            qn.setWordWrap(True)
            layout.addWidget(qn)

        pos_label = QLabel("Final Positive Prompt (sent to image generator):")
        layout.addWidget(pos_label)

        self.pos_edit = QPlainTextEdit(positive_prompt)
        self.pos_edit.setReadOnly(True)
        self.pos_edit.setMinimumHeight(165)
        layout.addWidget(self.pos_edit, stretch=1)

        neg_label = QLabel("Negative Prompt:")
        layout.addWidget(neg_label)

        self.neg_edit = QPlainTextEdit(negative_prompt)
        self.neg_edit.setReadOnly(True)
        self.neg_edit.setMaximumHeight(85)
        layout.addWidget(self.neg_edit)

        # Editable Generation Parameters section (filtered by backend capabilities)
        group_title = (
            f"Generation Parameters ({provider_label})"
            if provider_label
            else "Generation Parameters"
        )
        self.params_group = QGroupBox(group_title)
        grid = QGridLayout(self.params_group)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        self.seed_edit = QLineEdit()
        self.seed_edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^-?\d*$"), self))
        self.seed_edit.setPlaceholderText("-1 (random)")
        seed_val = params.get("seed", -1)
        if seed_val is not None and str(seed_val).strip() != "":
            self.seed_edit.setText(str(seed_val).strip())
        self.seed_edit.setToolTip("Numeric seed for this generation (-1 or blank = random).")

        self.sampler_combo = QComboBox()
        self.sampler_combo.setEditable(True)
        self.sampler_combo.addItems(
            [
                "",
                "DPM++ 2M Karras",
                "DPM++ 2M",
                "DPM++ 2M SDE",
                "DPM++ SDE",
                "Euler a",
                "Euler",
                "DDIM",
                "UniPC",
                "k_euler_a",
                "k_euler",
                "dpmpp_2m",
                "euler_ancestral",
            ]
        )
        self.sampler_combo.setCurrentText(str(params.get("sampler", "") or "").strip())

        self.scheduler_combo = QComboBox()
        self.scheduler_combo.setEditable(True)
        self.scheduler_combo.addItem("")
        self.scheduler_combo.addItems(DEFAULT_A1111_SCHEDULERS)
        self.scheduler_combo.setCurrentText(str(params.get("scheduler", "") or "").strip())

        self.width_spin = QSpinBox()
        self.width_spin.setRange(64, 4096)
        self.width_spin.setSingleStep(8)
        self.width_spin.setValue(int(params.get("width") or 832))

        self.height_spin = QSpinBox()
        self.height_spin.setRange(64, 4096)
        self.height_spin.setSingleStep(8)
        self.height_spin.setValue(int(params.get("height") or 1216))

        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(1, 200)
        self.steps_spin.setValue(int(params.get("steps") or 24))

        self.cfg_spin = QDoubleSpinBox()
        self.cfg_spin.setRange(1.0, 30.0)
        self.cfg_spin.setSingleStep(0.5)
        self.cfg_spin.setDecimals(1)
        self.cfg_spin.setValue(float(params.get("cfg") if params.get("cfg") is not None else 6.5))

        has_any_cap = False
        row_idx = 0
        if self._caps.get("seed", False):
            grid.addWidget(QLabel("Seed:"), row_idx, 0)
            grid.addWidget(self.seed_edit, row_idx, 1)
            has_any_cap = True
        else:
            self.seed_edit.setVisible(False)

        if self._caps.get("size", False):
            size_row = QHBoxLayout()
            size_row.setContentsMargins(0, 0, 0, 0)
            size_row.addWidget(self.width_spin)
            size_row.addWidget(QLabel("×"))
            size_row.addWidget(self.height_spin)
            grid.addWidget(QLabel("Width × Height:"), row_idx, 2)
            grid.addLayout(size_row, row_idx, 3)
            has_any_cap = True
        else:
            self.width_spin.setVisible(False)
            self.height_spin.setVisible(False)

        if has_any_cap:
            row_idx += 1

        sampler_row_used = False
        if self._caps.get("sampler", False):
            grid.addWidget(QLabel("Sampler:"), row_idx, 0)
            grid.addWidget(self.sampler_combo, row_idx, 1)
            has_any_cap = True
            sampler_row_used = True
        else:
            self.sampler_combo.setVisible(False)

        if self._caps.get("scheduler", False):
            grid.addWidget(QLabel("Scheduler:"), row_idx, 2)
            grid.addWidget(self.scheduler_combo, row_idx, 3)
            has_any_cap = True
            sampler_row_used = True
        else:
            self.scheduler_combo.setVisible(False)

        if sampler_row_used:
            row_idx += 1

        if self._caps.get("steps", False):
            grid.addWidget(QLabel("Steps:"), row_idx, 0)
            grid.addWidget(self.steps_spin, row_idx, 1)
            has_any_cap = True
        else:
            self.steps_spin.setVisible(False)

        if self._caps.get("cfg", False):
            grid.addWidget(QLabel("CFG:"), row_idx, 2)
            grid.addWidget(self.cfg_spin, row_idx, 3)
            has_any_cap = True
        else:
            self.cfg_spin.setVisible(False)

        if has_any_cap:
            layout.addWidget(self.params_group)
        else:
            self.params_group.setVisible(False)

        self.mode_hint = QLabel(
            "Status: Review mode (prompt read-only; generation parameters above are editable). "
            "Click 'Edit' to modify prompt text."
        )
        self.mode_hint.setObjectName("mutedLabel")
        layout.addWidget(self.mode_hint)

        btn_row = QHBoxLayout()
        self.retry_btn = QPushButton("Retry Prompt")
        self.retry_btn.setToolTip("Rebuild / re-query the prompt with the current settings.")
        self.edit_btn = QPushButton("Edit")
        self.edit_btn.setCheckable(True)
        self.cancel_btn = QPushButton("Cancel")
        self.accept_btn = QPushButton("Accept && Generate")
        self.accept_btn.setObjectName("primaryButton")
        self.accept_btn.setDefault(True)

        btn_row.addWidget(self.retry_btn)
        btn_row.addWidget(self.edit_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.accept_btn)
        layout.addLayout(btn_row)

        self.edit_btn.toggled.connect(self._toggle_edit)
        self.accept_btn.clicked.connect(self._on_accept)
        self.retry_btn.clicked.connect(self._on_retry)
        self.cancel_btn.clicked.connect(self._on_cancel)

        if start_editing:
            self.edit_btn.setChecked(True)

    def _toggle_edit(self, checked: bool) -> None:
        self._is_editing = checked
        self.pos_edit.setReadOnly(not checked)
        self.neg_edit.setReadOnly(not checked)
        if checked:
            self.edit_btn.setText("Lock Edits")
            self.mode_hint.setText("Status: Editing enabled — adjust positive/negative prompt as desired.")
            self.pos_edit.setFocus()
        else:
            self.edit_btn.setText("Edit")
            self.mode_hint.setText("Status: Review mode (read-only). Your edits are kept.")

    def _on_accept(self) -> None:
        self.result_action = self.ACTION_ACCEPT
        self.accept()

    def _on_retry(self) -> None:
        self.result_action = self.ACTION_RETRY
        self.done(self.ACTION_RETRY)

    def _on_cancel(self) -> None:
        self.result_action = self.ACTION_CANCEL
        self.reject()

    @property
    def positive_prompt(self) -> str:
        return self.pos_edit.toPlainText().strip()

    @property
    def negative_prompt(self) -> str:
        return self.neg_edit.toPlainText().strip()

    @property
    def generation_overrides(self) -> Dict[str, Any]:
        """Return editable generation parameters supported by the current backend."""
        out: Dict[str, Any] = {}
        if self._caps.get("seed", False):
            raw_seed = self.seed_edit.text().strip()
            if not raw_seed or raw_seed == "-":
                out["seed"] = -1
            else:
                try:
                    out["seed"] = int(raw_seed)
                except ValueError:
                    out["seed"] = -1
        if self._caps.get("sampler", False):
            out["sampler"] = self.sampler_combo.currentText().strip()
        if self._caps.get("scheduler", False):
            out["scheduler"] = self.scheduler_combo.currentText().strip()
        if self._caps.get("steps", False):
            out["steps"] = int(self.steps_spin.value())
        if self._caps.get("cfg", False):
            out["cfg"] = float(self.cfg_spin.value())
        if self._caps.get("size", False):
            out["width"] = int(self.width_spin.value())
            out["height"] = int(self.height_spin.value())
        return out


class CustomOutfitPromptDialog(QDialog):
    """Modal dialog requesting a Custom Outfit when creating a clothed variant for a naked NPC."""

    def __init__(self, character_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Custom Outfit Required — {character_name}")
        self.setSizeGripEnabled(True)
        self.resize(520, 220)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        info = QLabel(
            f"<b>{character_name}</b> currently has no body clothing equipped in this save "
            "(naked, or only wearing head/hair/neck accessories).\n\n"
            "Enter the outfit you would like the LLM to dress them in while keeping the same "
            "pose and structure from the selected naked portrait:"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        outfit_label = QLabel("Custom Outfit:")
        layout.addWidget(outfit_label)

        self.outfit_edit = QLineEdit()
        self.outfit_edit.setPlaceholderText(
            "e.g., white button-up shirt, pleated dark skirt, black stockings, leather shoes..."
        )
        layout.addWidget(self.outfit_edit)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel")
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setEnabled(False)
        self.send_btn.setDefault(True)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.send_btn)
        layout.addLayout(btn_row)

        self.outfit_edit.textChanged.connect(self._on_text_changed)
        self.send_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)

    def _on_text_changed(self, text: str) -> None:
        self.send_btn.setEnabled(bool(text.strip()))

    @property
    def custom_outfit(self) -> str:
        return self.outfit_edit.text().strip()
