"""Mandatory prompt review dialog shown before every image generation call.

Provides explicit Accept, Edit, Retry, and Cancel actions as required.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)


class PromptReviewDialog(QDialog):
    """Modal dialog displaying the generated prompt for user approval before rendering."""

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
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Review Portrait Prompt — {character_label}")
        self.resize(760, 520)
        self.result_action = self.ACTION_CANCEL
        self._is_editing = False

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
        self.pos_edit.setMinimumHeight(190)
        layout.addWidget(self.pos_edit, stretch=1)

        neg_label = QLabel("Negative Prompt:")
        layout.addWidget(neg_label)

        self.neg_edit = QPlainTextEdit(negative_prompt)
        self.neg_edit.setReadOnly(True)
        self.neg_edit.setMaximumHeight(95)
        layout.addWidget(self.neg_edit)

        self.mode_hint = QLabel("Status: Review mode (read-only). Click 'Edit' to modify text before accepting.")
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
