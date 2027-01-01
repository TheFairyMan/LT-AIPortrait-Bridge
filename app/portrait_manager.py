"""Portrait folder resolution, saving, gallery listing, and safe single-file deletion.

Target path strictly follows Lilith's Throne custom artwork convention:
    <game_root>/data/images/<game_id>/characters/<character_id>/

Missing <game_id> and <character_id> directories are created automatically.
Exported-character folders (data/characters/<exportName>) are intentionally NOT used.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Iterable, List, Optional, Set, Tuple

from app.png_metadata import GenerationMetadata, save_png_preserving_metadata

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
LT_PORTRAIT_PREFIXES = ("clothed", "partial", "naked")

_NUDE_PROMPT_RE = re.compile(r"(?<!not\s)\b(?:naked|nude)\b", re.IGNORECASE)
_PREG_PROMPT_RE = re.compile(r"(?<!not\s)\bpregnant\b", re.IGNORECASE)
_EXPOSED_GENITAL_PROMPT_RE = re.compile(
    r"\b(?:penis|pussy|vagina|full-package futanari|smooth crotch|featureless crotch|ken doll anatomy|exposed genitals)\b",
    re.IGNORECASE,
)
_CATEGORY_SORT_ORDER = {"clothed": 0, "partial": 1, "naked": 2}


def classify_portrait_filename(image_path: Path | str) -> str:
    """Classify a portrait filename into 'clothed', 'partial', or 'naked'.

    Matches Lilith's Throne ``Artwork.java`` convention:
      - stem starts with 'naked'   -> 'naked'
      - stem starts with 'partial' -> 'partial'
      - anything else              -> 'clothed'
    """
    stem = Path(image_path).stem.lower()
    if stem.startswith("naked"):
        return "naked"
    if stem.startswith("partial"):
        return "partial"
    return "clothed"


def determine_portrait_filename_parts(
    positive_prompt: str,
    has_clothes: bool = True,
    has_exposed_genitals: bool = False,
) -> Tuple[str, str]:
    """Return ``(prefix, tag_suffix)`` following Lilith's Throne character artwork naming.

    - ``prefix``:
        * ``"naked"``   when ``naked`` or ``nude`` is present in ``positive_prompt``
                        (or character has no clothes and genitals are exposed).
        * ``"partial"`` when the character has clothes AND genitals are exposed
                        (either via ``has_exposed_genitals`` or explicit genital tags in the prompt).
        * ``"clothed"`` otherwise.
    - ``tag_suffix``:
        * ``"#preg"``   when ``pregnant`` is present in ``positive_prompt`` (placed after the number).
        * ``""``        otherwise.
    """
    prompt_text = positive_prompt or ""
    is_nude = bool(_NUDE_PROMPT_RE.search(prompt_text))
    prompt_has_genitals = bool(_EXPOSED_GENITAL_PROMPT_RE.search(prompt_text))

    if is_nude:
        prefix = "naked"
    elif has_exposed_genitals or prompt_has_genitals:
        prefix = "partial" if has_clothes else "naked"
    else:
        prefix = "clothed"

    tag_suffix = "#preg" if _PREG_PROMPT_RE.search(prompt_text) else ""
    return prefix, tag_suffix


def natural_portrait_sort_key(path: Path) -> Tuple[int, Tuple[Tuple[int, object], ...]]:
    """Sort portraits by category (clothed -> partial -> naked) and natural numeric sequence."""
    cat = classify_portrait_filename(path)
    cat_rank = _CATEGORY_SORT_ORDER.get(cat, 99)
    tokens: List[Tuple[int, object]] = []
    for part in re.split(r"(\d+)", path.name.lower()):
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part)))
        else:
            tokens.append((1, part))
    return (cat_rank, tuple(tokens))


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


def has_character_portraits(portrait_dir: Optional[Path]) -> bool:
    """Fast modular check returning True if ``portrait_dir`` contains at least one portrait image."""
    if not portrait_dir or not portrait_dir.exists() or not portrait_dir.is_dir():
        return False
    try:
        for entry in portrait_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS:
                return True
    except OSError:
        return False
    return False


def character_has_portraits(
    game_root: Optional[Path],
    game_id: str,
    character_id: str,
) -> bool:
    """Return True if the character already has at least one saved portrait image."""
    if not game_root or not character_id:
        return False
    portrait_dir = resolve_character_portrait_dir(game_root, game_id, character_id)
    return has_character_portraits(portrait_dir)


def get_characters_with_portraits(
    game_root: Optional[Path],
    game_id: str,
    character_ids: Iterable[str],
) -> Set[str]:
    """Batch-check which character IDs already have at least one saved portrait image."""
    if not game_root:
        return set()
    chars_root = Path(game_root) / "data" / "images" / sanitize_folder_segment(game_id or "default") / "characters"
    if not chars_root.is_dir():
        return set()
    found: Set[str] = set()
    for cid in character_ids:
        if not cid:
            continue
        safe_cid = sanitize_folder_segment(cid)
        if has_character_portraits(chars_root / safe_cid):
            found.add(cid)
    return found


def list_character_portraits(
    portrait_dir: Path,
    category: str = "all",
) -> List[Path]:
    """List existing image files inside the character's portrait folder in numeric sequence.

    ``category`` may be ``"all"``, ``"clothed"``, ``"partial"``, or ``"naked"``.
    """
    if not portrait_dir or not portrait_dir.exists() or not portrait_dir.is_dir():
        return []
    cat_filter = (category or "all").strip().lower()
    files = [
        p for p in portrait_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    if cat_filter in _CATEGORY_SORT_ORDER:
        files = [p for p in files if classify_portrait_filename(p) == cat_filter]
    files.sort(key=natural_portrait_sort_key)
    return files


def _next_sequential_number(target_dir: Path, prefix: str) -> int:
    """Return the next unused increasing integer for ``<prefix><N>[#tags].<ext>`` in ``target_dir``."""
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)(?:#.*)?$", re.IGNORECASE)
    highest = 0
    if target_dir.exists() and target_dir.is_dir():
        for entry in target_dir.iterdir():
            if not entry.is_file():
                continue
            m = pattern.match(entry.stem)
            if m:
                try:
                    num = int(m.group(1))
                    if num > highest:
                        highest = num
                except ValueError:
                    pass
    return highest + 1


def save_portrait_bytes(
    image_bytes: bytes,
    game_root: Path,
    game_id: str,
    character_id: str,
    prefix: str = "clothed",
    ext: str = ".png",
    metadata: Optional[GenerationMetadata] = None,
    tag_suffix: str = "",
) -> Path:
    """Save generated image bytes to a unique filename in the character's artwork folder.

    When ``prefix`` is one of Lilith's Throne's standard artwork categories
    (``clothed``, ``partial``, ``naked``), names files sequentially as
    ``<prefix><N><tag_suffix><ext>`` (e.g., ``clothed1.png``, ``naked2#preg.png``)
    so Lilith's Throne applies native clothed/naked visibility and condition filtering
    without ever overwriting existing portraits.

    Converts non-PNG output cleanly to PNG when ext is '.png' while preserving ALL
    native PNG metadata chunks (e.g., Forge/A1111 ``parameters``, ComfyUI ``prompt`` /
    ``workflow``, NovelAI ``Comment``) and embedding fallback metadata if absent.
    """
    target_dir = ensure_character_portrait_dir(game_root, game_id, character_id)
    safe_prefix = sanitize_folder_segment(prefix)
    suffix = ext if ext.startswith(".") else f".{ext}"
    clean_tag = (tag_suffix or "").strip()
    if clean_tag:
        clean_tag = sanitize_folder_segment(clean_tag)

    if safe_prefix.lower() in LT_PORTRAIT_PREFIXES:
        lt_prefix = safe_prefix.lower()
        num = _next_sequential_number(target_dir, lt_prefix)
        while True:
            candidate = target_dir / f"{lt_prefix}{num}{clean_tag}{suffix}"
            if not candidate.exists():
                break
            num += 1
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        counter = 1
        while True:
            candidate = target_dir / f"{safe_prefix}_{timestamp}_{counter:03d}{clean_tag}{suffix}"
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
