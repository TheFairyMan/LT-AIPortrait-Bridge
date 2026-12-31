"""Modular PNG / EXIF generation metadata reader, parser, and embedder.

Supports:
- Reading & preserving native PNG text chunks (`parameters`, `prompt`, `workflow`,
  `Comment`, `Description`, `Software`, `Source`, etc.).
- Reading JPEG / WebP EXIF `UserComment` / `ImageDescription` metadata when present.
- Parsing A1111 / Forge-neo `parameters`, ComfyUI `prompt` JSON, and NovelAI `Comment`.
- Formatting & embedding standard A1111-compatible `parameters` PNG text chunks when
  the backend does not embed them natively.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, PngImagePlugin


@dataclass
class GenerationMetadata:
    """Normalized image generation metadata extracted from or written to a portrait."""
    positive_prompt: str = ""
    negative_prompt: str = ""
    seed: Optional[int] = None
    sampler: str = ""
    scheduler: str = ""
    steps: Optional[int] = None
    cfg_scale: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    model: str = ""
    provider: str = ""
    source_format: str = ""
    raw_chunks: Dict[str, str] = field(default_factory=dict)

    @property
    def has_any_info(self) -> bool:
        return bool(
            self.positive_prompt
            or self.negative_prompt
            or self.seed is not None
            or self.sampler
            or self.scheduler
            or self.model
            or self.raw_chunks
        )


def format_a1111_parameters(meta: GenerationMetadata) -> str:
    """Format a GenerationMetadata object into standard A1111 / Forge PNG Info text."""
    lines: List[str] = []
    if meta.positive_prompt.strip():
        lines.append(meta.positive_prompt.strip())
    if meta.negative_prompt.strip():
        lines.append(f"Negative prompt: {meta.negative_prompt.strip()}")

    kv: List[str] = []
    if meta.steps is not None:
        kv.append(f"Steps: {meta.steps}")
    if meta.sampler.strip():
        kv.append(f"Sampler: {meta.sampler.strip()}")
    if meta.scheduler.strip():
        kv.append(f"Schedule type: {meta.scheduler.strip()}")
    if meta.cfg_scale is not None:
        kv.append(f"CFG scale: {meta.cfg_scale:g}")
    if meta.seed is not None:
        kv.append(f"Seed: {meta.seed}")
    if meta.width and meta.height:
        kv.append(f"Size: {meta.width}x{meta.height}")
    if meta.model.strip():
        kv.append(f"Model: {meta.model.strip()}")
    if meta.provider.strip():
        kv.append(f"Generator: LT-AIPortrait-Bridge ({meta.provider.strip()})")

    if kv:
        lines.append(", ".join(kv))
    return "\n".join(lines).strip()


def _parse_int(raw: str) -> Optional[int]:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _parse_float(raw: str) -> Optional[float]:
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return None


def parse_a1111_parameters(text: str) -> GenerationMetadata:
    """Parse standard A1111 / Forge-neo `parameters` text into GenerationMetadata."""
    meta = GenerationMetadata(source_format="A1111 / Forge PNG Parameters")
    cleaned = (text or "").replace("\r\n", "\n").strip()
    if not cleaned:
        return meta
    meta.raw_chunks["parameters"] = cleaned

    lines = cleaned.split("\n")
    params_line = ""
    # In A1111/Forge format, the last line holds `Steps: ..., Sampler: ..., Seed: ...`.
    if lines and re.search(r"\b(?:Steps|Seed|Sampler|Size|CFG scale)\s*:", lines[-1]):
        params_line = lines.pop().strip()

    prompt_block = "\n".join(lines).strip()
    neg_marker = re.search(r"(?:^|\n)Negative prompt:\s*", prompt_block)
    if neg_marker:
        meta.positive_prompt = prompt_block[:neg_marker.start()].strip()
        meta.negative_prompt = prompt_block[neg_marker.end():].strip()
    else:
        meta.positive_prompt = prompt_block

    if params_line:
        # Parse `Key: Value` pairs while preserving quoted values containing commas.
        for match in re.finditer(r'([^,:]+):\s*("(?:[^"\\]|\\.)*"|[^,]+)(?:,\s*|$)', params_line):
            key = match.group(1).strip().lower()
            val = match.group(2).strip()
            if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
                val = val[1:-1]
            if key == "steps":
                meta.steps = _parse_int(val)
            elif key == "sampler":
                meta.sampler = val
            elif key in {"schedule type", "scheduler"}:
                meta.scheduler = val
            elif key in {"cfg scale", "cfg"}:
                meta.cfg_scale = _parse_float(val)
            elif key == "seed":
                meta.seed = _parse_int(val)
            elif key == "size" and "x" in val.lower():
                parts = val.lower().split("x", 1)
                meta.width = _parse_int(parts[0])
                meta.height = _parse_int(parts[1])
            elif key in {"model", "checkpoint"}:
                meta.model = val
            elif key == "generator":
                meta.provider = val

    return meta


def parse_comfyui_prompt_json(prompt_text: str) -> GenerationMetadata:
    """Best-effort extraction of prompts, seed, sampler, scheduler, model, and size from ComfyUI JSON."""
    meta = GenerationMetadata(source_format="ComfyUI Workflow PNG")
    meta.raw_chunks["prompt"] = prompt_text
    try:
        wf = json.loads(prompt_text)
    except ValueError:
        return meta
    if not isinstance(wf, dict):
        return meta

    def _node_text(node_ref: Any) -> str:
        if isinstance(node_ref, list) and node_ref:
            node = wf.get(str(node_ref[0]))
            if isinstance(node, dict):
                inp = node.get("inputs", {})
                if isinstance(inp, dict):
                    return str(inp.get("text") or inp.get("text_g") or inp.get("text_l") or "").strip()
        return ""

    for node in wf.values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", "")).lower()
        inputs = node.get("inputs", {})
        if not isinstance(inputs, dict):
            continue

        if "ksampler" in cls:
            if meta.seed is None:
                seed_raw = inputs.get("seed", inputs.get("noise_seed"))
                if isinstance(seed_raw, (int, float, str)):
                    meta.seed = _parse_int(str(seed_raw))
            if meta.steps is None and "steps" in inputs:
                meta.steps = _parse_int(str(inputs.get("steps")))
            if meta.cfg_scale is None and "cfg" in inputs:
                meta.cfg_scale = _parse_float(str(inputs.get("cfg")))
            if not meta.sampler and inputs.get("sampler_name"):
                meta.sampler = str(inputs["sampler_name"])
            if not meta.scheduler and inputs.get("scheduler"):
                meta.scheduler = str(inputs["scheduler"])
            if not meta.positive_prompt:
                meta.positive_prompt = _node_text(inputs.get("positive"))
            if not meta.negative_prompt:
                meta.negative_prompt = _node_text(inputs.get("negative"))
        elif "emptylatentimage" in cls:
            if meta.width is None and "width" in inputs:
                meta.width = _parse_int(str(inputs.get("width")))
            if meta.height is None and "height" in inputs:
                meta.height = _parse_int(str(inputs.get("height")))
        elif "checkpointloader" in cls and not meta.model:
            if inputs.get("ckpt_name"):
                meta.model = str(inputs["ckpt_name"])

    return meta


def parse_novelai_comment_json(comment_text: str, description: str = "", source: str = "") -> GenerationMetadata:
    """Parse NovelAI PNG `Comment` JSON + `Description` chunks."""
    meta = GenerationMetadata(source_format="NovelAI PNG Metadata")
    meta.raw_chunks["Comment"] = comment_text
    if description:
        meta.raw_chunks["Description"] = description
    if source:
        meta.raw_chunks["Source"] = source
        meta.model = source
    try:
        data = json.loads(comment_text)
    except ValueError:
        meta.positive_prompt = description
        return meta
    if not isinstance(data, dict):
        return meta
    meta.positive_prompt = str(data.get("prompt") or description or "").strip()
    meta.negative_prompt = str(data.get("uc") or "").strip()
    meta.seed = _parse_int(str(data.get("seed", "")))
    meta.steps = _parse_int(str(data.get("steps", "")))
    meta.cfg_scale = _parse_float(str(data.get("scale", "")))
    meta.sampler = str(data.get("sampler") or "").strip()
    meta.width = _parse_int(str(data.get("width", "")))
    meta.height = _parse_int(str(data.get("height", "")))
    return meta


def _decode_exif_user_comment(raw: Any) -> str:
    """Decode EXIF tag 0x9286 UserComment (ASCII / UNICODE / UTF-16)."""
    if isinstance(raw, str):
        return raw.strip()
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    data = bytes(raw)
    if data.startswith(b"UNICODE\x00"):
        payload = data[8:]
        for enc in ("utf-16-be", "utf-16-le", "utf-8"):
            try:
                decoded = payload.decode(enc).strip("\x00").strip()
                if decoded:
                    return decoded
            except UnicodeDecodeError:
                continue
    elif data.startswith(b"ASCII\x00\x00\x00"):
        return data[8:].decode("utf-8", errors="replace").strip("\x00").strip()
    return data.decode("utf-8", errors="replace").strip("\x00").strip()


def read_image_metadata(image_path: Path) -> Optional[GenerationMetadata]:
    """Read and parse generation metadata from a PNG (or EXIF-tagged JPEG/WebP) file.

    Returns ``None`` if no generation metadata is present in the file.
    """
    path = Path(image_path)
    if not path.is_file():
        return None

    try:
        with Image.open(path) as img:
            width, height = img.size
            info = dict(img.info or {})
            text_chunks: Dict[str, str] = {}
            for k, v in info.items():
                if isinstance(k, str) and isinstance(v, str) and v.strip():
                    text_chunks[k] = v

            # Check EXIF UserComment / ImageDescription (JPEG / WebP) if no PNG text chunks found
            exif_text = ""
            if not text_chunks:
                try:
                    exif = img.getexif()
                    if exif:
                        # 0x9286 UserComment may sit in Exif IFD (0x8769) or root
                        uc = exif.get(0x9286)
                        if not uc and hasattr(exif, "get_ifd"):
                            exif_ifd = exif.get_ifd(0x8769) or {}
                            uc = exif_ifd.get(0x9286)
                        if uc:
                            exif_text = _decode_exif_user_comment(uc)
                        if not exif_text and exif.get(0x010E):
                            exif_text = str(exif.get(0x010E)).strip()
                except Exception:
                    exif_text = ""
    except Exception:
        return None

    meta: Optional[GenerationMetadata] = None

    if "parameters" in text_chunks:
        meta = parse_a1111_parameters(text_chunks["parameters"])
        # Preserve any additional chunks (e.g. ComfyUI prompt/workflow saved alongside parameters)
        for k, v in text_chunks.items():
            meta.raw_chunks.setdefault(k, v)
        if "prompt" in text_chunks and (not meta.sampler or not meta.scheduler or meta.seed is None):
            comfy_extra = parse_comfyui_prompt_json(text_chunks["prompt"])
            meta.seed = meta.seed if meta.seed is not None else comfy_extra.seed
            meta.sampler = meta.sampler or comfy_extra.sampler
            meta.scheduler = meta.scheduler or comfy_extra.scheduler
            meta.model = meta.model or comfy_extra.model
    elif "prompt" in text_chunks:
        meta = parse_comfyui_prompt_json(text_chunks["prompt"])
        for k, v in text_chunks.items():
            meta.raw_chunks.setdefault(k, v)
    elif "Comment" in text_chunks:
        meta = parse_novelai_comment_json(
            text_chunks["Comment"],
            description=text_chunks.get("Description", ""),
            source=text_chunks.get("Source", ""),
        )
        for k, v in text_chunks.items():
            meta.raw_chunks.setdefault(k, v)
    elif text_chunks:
        meta = GenerationMetadata(
            source_format="PNG Text Metadata",
            raw_chunks=dict(text_chunks),
        )
        # Best-effort prompt fallback if Description/Title present
        meta.positive_prompt = text_chunks.get("Description", "").strip()
    elif exif_text:
        meta = parse_a1111_parameters(exif_text)
        meta.source_format = "EXIF / Image Metadata"
        meta.raw_chunks["EXIF UserComment"] = exif_text

    if meta is None or not meta.has_any_info:
        return None

    if meta.width is None:
        meta.width = width
    if meta.height is None:
        meta.height = height
    return meta


def save_png_preserving_metadata(
    image_bytes: bytes,
    target_path: Path,
    fallback_meta: Optional[GenerationMetadata] = None,
) -> Path:
    """Save image bytes as PNG while preserving ALL native PNG text chunks.

    If the incoming image does not already contain a ``parameters`` chunk and
    ``fallback_meta`` is provided, embeds a standard A1111-compatible ``parameters``
    chunk alongside any native chunks (such as ComfyUI ``prompt``/``workflow``).
    """
    with Image.open(BytesIO(image_bytes)) as img:
        pnginfo = PngImagePlugin.PngInfo()
        existing_keys = set()

        for k, v in (img.info or {}).items():
            if isinstance(k, str) and isinstance(v, str):
                pnginfo.add_text(k, v)
                existing_keys.add(k)

        if fallback_meta is not None and "parameters" not in existing_keys:
            if fallback_meta.width is None or fallback_meta.height is None:
                fallback_meta.width, fallback_meta.height = img.size
            param_text = format_a1111_parameters(fallback_meta)
            if param_text:
                pnginfo.add_text("parameters", param_text)

        img.save(target_path, format="PNG", pnginfo=pnginfo)
    return target_path
