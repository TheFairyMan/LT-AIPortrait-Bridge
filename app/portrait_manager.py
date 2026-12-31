"""Portrait folder resolution, saving, gallery listing, and safe single-file deletion.

Target path strictly follows Lilith's Throne custom artwork convention:
    <game_root>/data/images/<game_id>/characters/<character_id>/

Missing <game_id> and <character_id> directories are created automatically.
Exported-character folders (data/characters/<exportName>) are intentionally NOT used.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List, Optional

from app.png_metadata import GenerationMetadata, save_png_preserving_metadata

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def sanitize_folder_segment(segment: str) -> str:
    """Keep valid LT IDs (including commas like '42,EnforcerPatrol') intact; strip illegal chars."""
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if ch in bad else ch for ch in (segment or "").strip())
    cleaned = cleaned.rstrip(". ")
    if not cleaned or cleaned in {".", ".."}:
        return "unknown"
    return cleaned


def resolve_character_portrait_dir(
    game_root: Path,
    game_id: str,
    character_id: str,
) -> Path:
    """Return <game_root>/data/images/<game_id>/characters/<character_id>/."""
    safe_game_id = sanitize_folder_segment(game_id or "default")
    safe_char_id = sanitize_folder_segment(character_id or "unknown")
    return Path(game_root) / "data" / "images" / safe_game_id / "characters" / safe_char_id


def ensure_character_portrait_dir(
    game_root: Path,
    game_id: str,
    character_id: str,
) -> Path:
    """Create missing data/images/<game_id>/characters/<character_id>/ folders if needed."""
    target = resolve_character_portrait_dir(game_root, game_id, character_id)
    target.mkdir(parents=True, exist_ok=True)
    return target


def list_character_portraits(portrait_dir: Path) -> List[Path]:
    """List existing image files directly inside the character's portrait folder (newest first)."""
    if not portrait_dir or not portrait_dir.exists() or not portrait_dir.is_dir():
        return []
    files = [
        p for p in portrait_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def save_portrait_bytes(
    image_bytes: bytes,
    game_root: Path,
    game_id: str,
    character_id: str,
    prefix: str = "portrait",
    ext: str = ".png",
    metadata: Optional[GenerationMetadata] = None,
) -> Path:
    """Save generated image bytes to a unique filename in the character's artwork folder.

    Converts non-PNG output cleanly to PNG when ext is '.png' while preserving ALL
    native PNG metadata chunks (e.g., Forge/A1111 ``parameters``, ComfyUI ``prompt`` /
    ``workflow``, NovelAI ``Comment``) and embedding fallback metadata if absent.
    """
    target_dir = ensure_character_portrait_dir(game_root, game_id, character_id)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_prefix = sanitize_folder_segment(prefix)
    suffix = ext if ext.startswith(".") else f".{ext}"

    counter = 1
    while True:
        candidate = target_dir / f"{safe_prefix}_{timestamp}_{counter:03d}{suffix}"
        if not candidate.exists():
            break
        counter += 1

    if suffix.lower() == ".png":
        try:
            return save_png_preserving_metadata(image_bytes, candidate, fallback_meta=metadata)
        except Exception:
            # Fall back to writing raw bytes if Pillow cannot decode the stream.
            pass

    candidate.write_bytes(image_bytes)
    return candidate


def delete_single_portrait(image_path: Path, expected_dir: Optional[Path] = None) -> bool:
    """Safely delete ONLY a single image file inside expected_dir.

    Refuses to delete directories, symlinks, non-image files, or paths outside expected_dir.
    """
    target = Path(image_path)
    if not target.exists() or target.is_dir() or target.is_symlink():
        raise ValueError(f"Refusing to delete non-regular file: {target}")
    if target.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"Refusing to delete non-image file: {target.name}")

    resolved_target = target.resolve()
    if expected_dir is not None:
        resolved_dir = Path(expected_dir).resolve()
        if resolved_target.parent != resolved_dir:
            raise PermissionError(
                f"Refusing to delete file outside character portrait folder: {resolved_target}"
            )

    resolved_target.unlink()
    return True
