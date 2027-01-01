"""Background QThread workers so parsing, LLM calls, and image generation never freeze the UI."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QThread, Signal

from app.image_backends import generate_image_with_metadata
from app.llm_client import refine_prompt_with_llm
from app.models import LoraEntry, ParsedSave
from app.portrait_manager import save_portrait_bytes
from app.save_parser import DEFAULT_AGE_OFFSET, parse_save_file


class SaveParseWorker(QThread):
    finished_save = Signal(object)  # ParsedSave
    failed = Signal(str)

    def __init__(
        self,
        save_path: Path,
        include_player: bool = True,
        age_offset: int = DEFAULT_AGE_OFFSET,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.save_path = save_path
        self.include_player = include_player
        self.age_offset = max(0, int(age_offset))

    def run(self) -> None:
        try:
            parsed: ParsedSave = parse_save_file(
                self.save_path,
                include_player=self.include_player,
                age_offset=self.age_offset,
            )
            self.finished_save.emit(parsed)
        except Exception as exc:
            self.failed.emit(str(exc))


class LlmRefineWorker(QThread):
    finished_prompt = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        llm_cfg: Dict[str, Any],
        system_prompt: str,
        user_prompt: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.llm_cfg = llm_cfg
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt

    def run(self) -> None:
        try:
            text = refine_prompt_with_llm(self.llm_cfg, self.system_prompt, self.user_prompt)
            self.finished_prompt.emit(text)
        except Exception as exc:
            self.failed.emit(str(exc))


class ImageGenWorker(QThread):
    finished_image = Signal(str)  # saved file path
    failed = Signal(str)

    def __init__(
        self,
        provider: str,
        backend_cfg: Dict[str, Any],
        positive_prompt: str,
        negative_prompt: str,
        game_root: Path,
        game_id: str,
        character_id: str,
        loras: Optional[List[LoraEntry]] = None,
        filename_prefix: str = "clothed",
        filename_tag_suffix: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.provider = provider.lower()
        self.backend_cfg = backend_cfg
        self.positive_prompt = positive_prompt
        self.negative_prompt = negative_prompt
        self.game_root = game_root
        self.game_id = game_id
        self.character_id = character_id
        self.loras = loras or []
        self.filename_prefix = filename_prefix
        self.filename_tag_suffix = filename_tag_suffix

    def run(self) -> None:
        try:
            raw, gen_meta = generate_image_with_metadata(
                provider=self.provider,
                backend_cfg=self.backend_cfg,
                positive_prompt=self.positive_prompt,
                negative_prompt=self.negative_prompt,
                loras=self.loras,
            )
            saved_path = save_portrait_bytes(
                raw,
                game_root=self.game_root,
                game_id=self.game_id,
                character_id=self.character_id,
                prefix=self.filename_prefix,
                ext=".png",
                metadata=gen_meta,
                tag_suffix=self.filename_tag_suffix,
            )
            self.finished_image.emit(str(saved_path))
        except Exception as exc:
            self.failed.emit(str(exc))
