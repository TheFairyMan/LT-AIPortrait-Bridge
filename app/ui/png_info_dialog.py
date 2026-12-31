"""Modal PNG Info viewer dialog with Retry Generation support."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from app.png_metadata import GenerationMetadata


class PngInfoDialog(QDialog):
    """Displays saved image generation metadata and lets the user retry generation."""

    ACTION_CLOSE = 0
    ACTION_RETRY_GENERATION = 1

    def __init__(
        self,
        image_path: Path,
        metadata: GenerationMetadata,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.image_path = Path(image_path)
        self.metadata = metadata
        self.result_action = self.ACTION_CLOSE

        self.setWindowTitle(f"PNG Info — {self.image_path.name}")
        self.setSizeGripEnabled(True)
        self.resize(740, 580)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        header = QLabel(
            f"<b>File:</b> {self.image_path.name} &nbsp;|&nbsp; "
            f"<b>Source:</b> {metadata.source_format or 'Image Metadata'}"
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        # Structured parameters summary
        param_group = QGroupBox("Generation Parameters")
        pf = QFormLayout(param_group)
        size_txt = (
            f"{metadata.width} × {metadata.height}"
            if metadata.width and metadata.height
            else "—"
        )
        summary_pairs = [
            ("Seed:", str(metadata.seed) if metadata.seed is not None else "—"),
            ("Sampler:", metadata.sampler or "—"),
            ("Schedule Type / Scheduler:", metadata.scheduler or "—"),
            ("Steps / CFG:", f"{metadata.steps if metadata.steps is not None else '—'}  |  CFG: {metadata.cfg_scale:g}" if metadata.cfg_scale is not None else (str(metadata.steps) if metadata.steps is not None else "—")),
            ("Size:", size_txt),
            ("Model / Checkpoint:", metadata.model or "—"),
        ]
        for label, value in summary_pairs:
            val_lbl = QLabel(value)
            val_lbl.setWordWrap(True)
            pf.addRow(label, val_lbl)
        layout.addWidget(param_group)

        layout.addWidget(QLabel("Positive Prompt:"))
        self.pos_view = QPlainTextEdit(metadata.positive_prompt)
        self.pos_view.setReadOnly(True)
        self.pos_view.setMinimumHeight(110)
        layout.addWidget(self.pos_view, stretch=2)

        layout.addWidget(QLabel("Negative Prompt:"))
        self.neg_view = QPlainTextEdit(metadata.negative_prompt)
        self.neg_view.setReadOnly(True)
        self.neg_view.setMaximumHeight(80)
        layout.addWidget(self.neg_view)

        raw_blocks = [f"[{k}]\n{v}" for k, v in metadata.raw_chunks.items()]
        if raw_blocks:
            layout.addWidget(QLabel("Raw Saved Metadata:"))
            self.raw_view = QPlainTextEdit("\n\n".join(raw_blocks))
            self.raw_view.setReadOnly(True)
            self.raw_view.setMaximumHeight(110)
            layout.addWidget(self.raw_view)

        btn_row = QHBoxLayout()
        self.copy_prompt_btn = QPushButton("Copy Prompt")
        self.copy_seed_btn = QPushButton("Copy Seed")
        self.copy_seed_btn.setEnabled(metadata.seed is not None)
        self.retry_gen_btn = QPushButton("Retry Generation")
        self.retry_gen_btn.setObjectName("primaryButton")
        self.retry_gen_btn.setToolTip(
            "Open 'Review Portrait Prompt' pre-filled with this image's prompt and generation settings."
        )
        self.close_btn = QPushButton("Close")

        btn_row.addWidget(self.copy_prompt_btn)
        btn_row.addWidget(self.copy_seed_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.retry_gen_btn)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

        self.copy_prompt_btn.clicked.connect(self._copy_prompt)
        self.copy_seed_btn.clicked.connect(self._copy_seed)
        self.retry_gen_btn.clicked.connect(self._on_retry_generation)
        self.close_btn.clicked.connect(self.reject)

    def _copy_prompt(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.metadata.positive_prompt or self.pos_view.toPlainText())

    def _copy_seed(self) -> None:
        if self.metadata.seed is not None:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(str(self.metadata.seed))

    def _on_retry_generation(self) -> None:
        self.result_action = self.ACTION_RETRY_GENERATION
        self.accept()
