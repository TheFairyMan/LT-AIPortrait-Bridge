"""Configuration persistence, defaults, and style preset management."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.models import (
    A1111Config,
    BasePromptPreset,
    LlmConfig,
    LoraEntry,
    RacePromptEntry,
    StylePreset,
)
from app.save_parser import DEFAULT_AGE_OFFSET, MinAgeFetchResult, read_min_age_from_properties

APP_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = APP_ROOT / "config"
DEFAULT_SETTINGS_PATH = CONFIG_DIR / "default_settings.json"
USER_SETTINGS_PATH = CONFIG_DIR / "settings.json"
DEFAULT_COMFY_WORKFLOW_PATH = CONFIG_DIR / "comfyui_workflow_example.json"

DEFAULT_BASE_PROMPT = (
    "You are an expert image-prompt writer creating a single character portrait prompt "
    "for an anime/fantasy RPG character.\n"
    "Adapt the provided structured character data into a vivid, faithful visual prompt matching the chosen style "
    "(for tag-based or mixed styles, split compound attributes such as hair length, style, colour/pattern, and eye details "
    "into clean separate tags rather than copying phrases verbatim).\n"
    "Follow this strict priority ordering from left to right:\n"
    "1. Core identity: subject tag (use 1boy and otoko no ko for feminine-male / trap characters, "
    "never 1girl), exact age / age impression (do NOT default everyone to mid-20s), "
    "species/subspecies, any provided Race Prompt snippet, and skin/slime/fur/scale material & colour. "
    "Do NOT output redundant gender-presentation labels like 'feminine female', 'masculine female', or 'feminine male' verbatim.\n"
    "2. Head & face: hair style, length, and colour (include 'multicolored hair' and pattern styling when multicolored); "
    "eyes (ALWAYS preserve exact eye colour, include 'heterochromia' when two eye colours are present, "
    "iris/pupil shape, and makeup); ears, horns, antennae, facial hair, lips, and expression cues.\n"
    "3. Body & build: use clear relative stature cues (e.g., very short, petite, average height, tall) "
    "and natural bust/chest wording (do NOT use vague words like sizeable). Any raw cm heights or bra cup "
    "sizes marked '(ref: ...)' in the character data are provided ONLY as reference to gauge exact size "
    "when multiple sizes share a word — do NOT output raw cm values or cup sizes in the final prompt. "
    "Include body frame, muscle tone, hips, and ass (use 'ass', not 'rear'), "
    "plus tail, wings, and distinct non-human anatomy. "
    "Treat 'girly hips', 'womanly hips', and 'manly hips' strictly as reference context and do NOT output "
    "those phrases verbatim — describe hip proportions/shape naturally based on the character's actual body/build "
    "(standard width descriptors containing 'wide' or 'narrow', such as 'very narrow hips', 'narrow hips', "
    "'wide hips', or 'very wide hips', may be used directly).\n"
    "4. Clothing: describe ONLY the visible garments listed under their worn slots. "
    "Do NOT include covered/concealed underlayers (such as underwear, bras, or socks hidden beneath outer garments) "
    "in the final prompt unless they are explicitly exposed via displacement/opening (e.g., unbuttoned, unzipped, "
    "pulled down/up, shifted aside) or otherwise clearly visible. "
    "Respect any explicitly empty/missing slots, displaced garment states, or state of undress "
    "(e.g., no shirt, no pants, barefoot, nude) and do NOT invent unmentioned clothes. "
    "When clothing leaves human/non-morphed body parts uncovered (such as bare stomach/midriff, bare arms, "
    "bare legs, or barefoot human feet when unshod/nude), mention those exposed body parts clearly so the "
    "image generator renders them accurately instead of morphing or omitting them. "
    "Include weapons ONLY if listed under Equipped Weapons or explicitly requested in Extra Notes.\n"
    "Rules:\n"
    "- Mention genitals ONLY if explicitly listed in the provided data as uncovered/visible AND visible within "
    "the intended portrait framing; never invent or force genitals when covered by clothing/underwear. "
    "When genitals ARE uncovered, do NOT compress them into just 'exposed penis' or 'exposed vagina' — separate "
    "the base organ, exact size, and any non-human anatomy cleanly (e.g., 'penis, small penis' or 'pussy'; include "
    "'full-package futanari' when a futanari character has both penis and vagina uncovered). If the character has "
    "NO genitals (doll/neuter) and the groin is uncovered, explicitly describe a smooth, featureless crotch with "
    "no genitals (e.g., 'smooth crotch, featureless crotch, no genitals, ken doll anatomy').\n"
    "- Treat any raw cm lengths, cup sizes, or 'girly/womanly/manly hips' marked '(ref: ...)' strictly as "
    "reference only — do NOT output them verbatim.\n"
    "- Output ONLY the final character prompt text with no preamble, labels, explanations, or markdown.\n"
    "- Do NOT include quality tags (e.g., masterpiece, best quality, 8k) or art-style tags "
    "unless explicitly instructed below."
)

BUILTIN_BASE_PROMPTS: List[Dict[str, Any]] = [
    {
        "key": "default_priority",
        "name": "Default (Priority Order)",
        "built_in": True,
        "text": DEFAULT_BASE_PROMPT,
    },
    {
        "key": "concise_tags",
        "name": "Concise Tag-Focused (SDXL / Pony / Illustrious)",
        "built_in": True,
        "text": (
            "Adapt the character data into clean, concise comma-separated visual tags matching the target prompting style — "
            "do NOT copy multi-trait phrases verbatim with a comma at the end; split compound attributes (such as hair length, "
            "hair style, hair colour/pattern, eye colour, and pupil shape) into separate individual tags, and keep each garment's "
            "colours attached to that garment without internal commas.\n"
            "Order: 1) subject tag (1boy, otoko no ko for feminine-male/trap; 1girl for female — never output "
            "'feminine female', 'masculine female', or 'feminine male'), age impression, "
            "species (plus any Race Prompt snippet), material & colour (slime/skin/fur/scales); "
            "2) hair length, hair style, hair colour (plus 'multicolored hair' and pattern tags when multicolored), "
            "exact eye colour (plus 'heterochromia' when two eye colours are present), pupils, ears/horns, face; "
            "3) relative height, build, muscle, natural chest/bust wording (no 'sizeable'), "
            "hips, ass (never 'rear'), tail/wings — treat any '(ref: ... cm)', '(ref: ...-cup)', or "
            "'girly hips' / 'womanly hips' / 'manly hips' notes as reference ONLY and NEVER output raw cm, "
            "cup sizes, or 'girly/womanly/manly hips' verbatim (describe hip shape naturally instead; "
            "'narrow'/'wide' hip descriptors like 'very narrow hips', 'wide hips', 'very wide hips' may be used directly); "
            "4) ONLY visible listed clothing items with deduplicated colours and any displaced/open states — "
            "do NOT include covered/concealed underlayers (underwear, bras, socks hidden under outer clothes) "
            "unless displaced/open/visible; honor missing/empty slots (never invent clothing), mention exposed "
            "human body parts when uncovered (e.g. bare stomach/midriff, bare limbs, barefoot when unshod/nude), "
            "and include weapons ONLY if listed. "
            "Mention genitals ONLY when explicitly listed as uncovered/visible and within portrait framing — never "
            "compress into just 'exposed penis' or 'exposed vagina' (keep base organ, size, and non-human type "
            "separate, include 'full-package futanari' for dual-genital futanari, and output 'smooth crotch, "
            "featureless crotch, no genitals, ken doll anatomy' when a genitalless doll's groin is uncovered).\n"
            "Output ONLY the prompt tags with no commentary or quality/art-style tags unless instructed below."
        ),
    },
    {
        "key": "descriptive_prose",
        "name": "Descriptive Portrait Prose (Flux / SD3 / Natural)",
        "built_in": True,
        "text": (
            "Write a clean, faithful character portrait description in natural visual English.\n"
            "Start with core identity: gender presentation (clearly depicting feminine-male / otoko no ko characters "
            "as slender, feminine boys — never women; avoid echoing labels like 'feminine female', 'masculine female', "
            "or 'feminine male'), accurate age appearance (respect young or older ages rather than defaulting to mid-20s), "
            "species (plus any provided Race Prompt snippet), and exact material/colour (slime/skin/fur/scales). "
            "Next describe hair, exact eye colours, ears/horns, and facial features. "
            "Then describe stature using natural words, build, chest/bust without 'sizeable', hips, ass (not 'rear'), "
            "and tail/wings — use any '(ref: ... cm)', '(ref: ...-cup)', or 'girly hips' / 'womanly hips' / 'manly hips' "
            "notes strictly as reference to judge exact proportion, and do NOT output raw cm measurements, cup sizes, or "
            "'girly/womanly/manly hips' verbatim (describe hip proportions naturally based on body/build; width phrases "
            "with 'narrow' or 'wide' such as 'narrow hips', 'wide hips', or 'very wide hips' may be used directly). "
            "Finally describe ONLY the visible garments by worn slot, omitting covered/concealed underlayers (like "
            "underwear, bras, or socks hidden beneath outer garments) unless explicitly displaced, opened, or visible, "
            "while honoring any displaced states, missing/empty slots, mentioning uncovered human body parts clearly "
            "(such as bare stomach/midriff, bare arms/legs, and barefoot human feet when unshod or nude), and "
            "including weapons ONLY if explicitly listed. "
            "Only describe genitals if explicitly listed as uncovered and visible in the portrait framing — preserve "
            "their exact size and any non-human anatomy rather than collapsing them into generic words, and explicitly "
            "describe a smooth featureless crotch with no genitals when a genitalless doll's groin is uncovered.\n"
            "Output ONLY the prompt text with no preamble or quality/art-style tags unless instructed below."
        ),
    },
]

EMPTY_QUALITY_FALLBACK_INSTRUCTION = (
    "\n\n[Fallback Instruction]: No Quality & Art Style string was provided by the user. "
    "Please include appropriate quality and cohesive art-style tags/phrases matching the chosen style "
    "for a polished character portrait."
)

BUILTIN_STYLES: List[Dict[str, Any]] = [
    {
        "key": "natural_english",
        "name": "Natural English",
        "description": "Concise, descriptive natural-language sentences suitable for Flux, SD3, and modern models.",
        "mode": "natural",
        "built_in": True,
        "llm_instruction": (
            "Write in clean, cohesive natural English prose (comma-separated phrases or short flowing sentences). "
            "Avoid underscore_tags and booru syntax."
        ),
    },
    {
        "key": "danbooru_tags",
        "name": "Danbooru Tags",
        "description": "Comma-separated anime booru-style tags (lowercase, concise keywords) for SDXL/Pony/Illustrious.",
        "mode": "tags",
        "built_in": True,
        "llm_instruction": (
            "Adapt the character data strictly into concise, lowercase, comma-separated Danbooru-style visual tags. "
            "Do NOT copy compound prose phrases verbatim — split hair length, hair style, hair colour/pattern, "
            "eye colour, and pupil shape into separate concise tags, include 'multicolored hair' for multi-colour hair "
            "patterns and 'heterochromia' for two-coloured eyes, and keep each garment's colours attached to that "
            "garment without internal commas. Do not write full sentences."
        ),
    },
    {
        "key": "mixed",
        "name": "Mixed (Tags + Natural)",
        "description": "Short identity/feature tags paired with brief natural phrases for outfits and details.",
        "mode": "mixed",
        "built_in": True,
        "llm_instruction": (
            "Use a hybrid format: adapt core identity, species, hair, and eyes into clean, separate comma-separated "
            "visual tags (splitting hair length, hair style, hair colour/pattern, eye colour, and pupil shape rather "
            "than copying compound phrases verbatim; include 'multicolored hair' for multi-colour hair patterns and "
            "'heterochromia' for two-coloured eyes), then transition smoothly into brief descriptive phrases for "
            "body build, distinctive traits, and clothing (keeping multi-colour clothing items free of internal commas)."
        ),
    },
]


def get_default_settings() -> Dict[str, Any]:
    """Return a fresh copy of the default configuration dictionary."""
    return {
        "game_folder": "",
        "save_folder": "",
        "last_save_file": "",
        "include_player": True,
        "game": {
            "age_offset": DEFAULT_AGE_OFFSET,
            "age_offset_initialized": False,
        },
        "llm": {
            "enabled": False,
            "provider": "openai",  # openai, koboldcpp, openrouter, deepseek, novelai_text, openai_cloud, anthropic, gemini, aihorde_text
            "openai_base_url": "http://127.0.0.1:1234/v1",
            "openai_api_key": "",
            "openai_model": "",
            "kobold_base_url": "http://127.0.0.1:5001",
            "cloud": {
                "api_key": "",
                "base_url": "",
                "model": "",
                "anthropic_version": "2023-06-01",
                "horde_api_key": "0000000000",
                "horde_base_url": "https://aihorde.net",
            },
            "use_default_sampling": False,
            "reasoning_effort": "default",
            "temperature": 0.4,
            "max_tokens": 1024,
            "top_p": 0.9,
            "timeout_seconds": 60,
        },
        "prompt": {
            "base_prompt_key": "default_priority",
            "base_prompt": DEFAULT_BASE_PROMPT,
            "custom_base_prompts": [],
            "style_key": "natural_english",
            "custom_styles": [],
            "quality_style": "masterpiece, best quality, detailed character portrait",
            "quality_placement": "prefix",  # "prefix" or "postfix"
            "negative_prompt": "lowres, bad anatomy, bad hands, text, watermark, blurry, worst quality, low quality",
            "clothing_mode": "equipped",  # "equipped" or "custom"
            "custom_clothes": "",
            "include_exposed_genitals": False,
            "include_equipped_weapons": False,
            "race_prompts_enabled": True,
            "race_prompts": [],
            "extra_notes": "",
        },
        "image_backend": {
            "provider": "comfyui",  # "comfyui" or "a1111"
            "comfyui": {
                "base_url": "http://127.0.0.1:8188",
                "workflow_path": str(DEFAULT_COMFY_WORKFLOW_PATH),
                "positive_node_id": "",
                "negative_node_id": "",
                "sampler_node_id": "",
                "width": 832,
                "height": 1216,
                "steps": 24,
                "cfg": 6.5,
                "seed": -1,
                "poll_interval": 1.0,
                "timeout_seconds": 180,
            },
            "a1111": {
                "base_url": "http://127.0.0.1:7860",
                "checkpoint": "",
                "sampler_name": "DPM++ 2M Karras",
                "scheduler": "Automatic",
                "width": 832,
                "height": 1216,
                "steps": 24,
                "cfg_scale": 6.5,
                "seed": -1,
                "loras": [],
                "timeout_seconds": 180,
            },
            "aihorde": {
                "base_url": "https://aihorde.net",
                "api_key": "0000000000",
                "model": "",
                "sampler_name": "k_euler_a",
                "width": 832,
                "height": 1216,
                "steps": 25,
                "cfg_scale": 6.5,
                "seed": "",
                "nsfw": True,
                "poll_interval": 2.0,
                "timeout_seconds": 240,
            },
            "novelai": {
                "base_url": "https://image.novelai.net",
                "api_key": "",
                "model": "nai-diffusion-4-5-curated",
                "sampler": "k_euler",
                "width": 832,
                "height": 1216,
                "steps": 28,
                "scale": 5.0,
                "seed": -1,
                "timeout_seconds": 120,
            },
            "openai_images": {
                "base_url": "https://api.openai.com/v1",
                "api_key": "",
                "model": "gpt-image-1",
                "size": "1024x1536",
                "timeout_seconds": 120,
            },
            "gemini_imagen": {
                "base_url": "https://generativelanguage.googleapis.com/v1beta",
                "api_key": "",
                "model": "imagen-3.0-generate-002",
                "aspect_ratio": "3:4",
                "timeout_seconds": 120,
            },
        },
    }


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge override values into base dict without dropping new keys."""
    result = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigStore:
    """Loads, validates, and saves LT-AIPortrait-Bridge JSON settings."""

    def __init__(self, settings_path: Path | None = None) -> None:
        self.settings_path = Path(settings_path) if settings_path else USER_SETTINGS_PATH
        self.config_dir = self.settings_path.parent
        self.data: Dict[str, Any] = get_default_settings()
        self.load()

    def ensure_default_file(self) -> None:
        """Write config/default_settings.json if it does not already exist."""
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if not DEFAULT_SETTINGS_PATH.exists():
            DEFAULT_SETTINGS_PATH.write_text(
                json.dumps(get_default_settings(), indent=2),
                encoding="utf-8",
            )

    def load(self) -> Dict[str, Any]:
        """Load settings from disk, merging with defaults."""
        defaults = get_default_settings()
        self.data = defaults
        source_path = self.settings_path if self.settings_path.exists() else DEFAULT_SETTINGS_PATH
        if source_path.exists():
            try:
                loaded = json.loads(source_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data = _deep_merge(defaults, loaded)
            except (OSError, json.JSONDecodeError):
                self.data = defaults
        return self.data

    def save(self) -> None:
        """Persist current settings to config/settings.json."""
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def get_all_styles(self) -> List[StylePreset]:
        """Return built-in style presets followed by user-defined custom styles."""
        styles = [StylePreset.from_dict(s) for s in BUILTIN_STYLES]
        for raw in self.data.get("prompt", {}).get("custom_styles", []):
            if isinstance(raw, dict):
                preset = StylePreset.from_dict(raw)
                preset.built_in = False
                if not preset.key:
                    preset.key = make_style_key(preset.name)
                styles.append(preset)
        return styles

    def get_style_by_key(self, key: str) -> StylePreset:
        """Find a style preset by key, falling back to Natural English."""
        styles = self.get_all_styles()
        for style in styles:
            if style.key == key:
                return style
        return styles[0]

    def set_custom_styles(self, styles: List[StylePreset]) -> None:
        """Replace user-defined custom styles in config."""
        clean: List[Dict[str, Any]] = []
        for s in styles:
            if s.built_in:
                continue
            item = s.to_dict()
            item["built_in"] = False
            if not item["key"]:
                item["key"] = make_style_key(item["name"])
            clean.append(item)
        self.data.setdefault("prompt", {})["custom_styles"] = clean

    def get_loras(self) -> List[LoraEntry]:
        """Return configured A1111/Forge-neo LoRA entries."""
        raw_list = self.data.get("image_backend", {}).get("a1111", {}).get("loras", [])
        loras: List[LoraEntry] = []
        for raw in raw_list:
            if isinstance(raw, dict):
                entry = LoraEntry.from_dict(raw)
                if entry.name:
                    loras.append(entry)
        return loras

    def set_loras(self, loras: List[LoraEntry]) -> None:
        """Save LoRA entries back into config."""
        self.data.setdefault("image_backend", {}).setdefault("a1111", {})["loras"] = [
            l.to_dict() for l in loras if l.name.strip()
        ]

    def get_all_base_prompts(self) -> List[BasePromptPreset]:
        """Return built-in base prompt presets followed by user-defined custom ones."""
        prompts = [BasePromptPreset.from_dict(p) for p in BUILTIN_BASE_PROMPTS]
        for raw in self.data.get("prompt", {}).get("custom_base_prompts", []):
            if isinstance(raw, dict):
                preset = BasePromptPreset.from_dict(raw)
                preset.built_in = False
                if not preset.key:
                    preset.key = make_base_prompt_key(preset.name)
                prompts.append(preset)
        return prompts

    def get_base_prompt_by_key(self, key: str) -> BasePromptPreset:
        """Find a base prompt preset by key, falling back to default_priority."""
        prompts = self.get_all_base_prompts()
        for preset in prompts:
            if preset.key == key:
                return preset
        return prompts[0]

    def set_custom_base_prompts(self, prompts: List[BasePromptPreset]) -> None:
        """Replace user-defined custom base prompt presets in config."""
        clean: List[Dict[str, Any]] = []
        for p in prompts:
            if p.built_in:
                continue
            item = p.to_dict()
            item["built_in"] = False
            if not item["key"]:
                item["key"] = make_base_prompt_key(item["name"])
            clean.append(item)
        self.data.setdefault("prompt", {})["custom_base_prompts"] = clean

    def get_race_prompts(self) -> List[RacePromptEntry]:
        """Return user-configured per-race / per-subspecies prompt entries."""
        raw_list = self.data.get("prompt", {}).get("race_prompts", [])
        entries: List[RacePromptEntry] = []
        for raw in raw_list:
            if isinstance(raw, dict):
                entry = RacePromptEntry.from_dict(raw)
                if entry.race_key:
                    entries.append(entry)
        return entries

    def set_race_prompts(self, entries: List[RacePromptEntry]) -> None:
        """Persist per-race / per-subspecies prompt entries."""
        self.data.setdefault("prompt", {})["race_prompts"] = [
            e.to_dict() for e in entries if e.race_key.strip()
        ]

    def get_llm_config(self) -> LlmConfig:
        """Return typed LLM configuration."""
        return LlmConfig.from_dict(self.data.get("llm", {}))

    def get_a1111_config(self) -> A1111Config:
        """Return typed A1111 / Forge-neo configuration."""
        return A1111Config.from_dict(self.data.get("image_backend", {}).get("a1111", {}))

    def get_age_offset(self) -> int:
        """Return configured Lilith's Throne age offset (default 18)."""
        raw = self.data.get("game", {}).get("age_offset", DEFAULT_AGE_OFFSET)
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return DEFAULT_AGE_OFFSET

    def is_age_offset_initialized(self) -> bool:
        """True once the initial first-time properties.xml check or manual override occurred."""
        return bool(self.data.get("game", {}).get("age_offset_initialized", False))

    def set_age_offset(self, value: int, mark_initialized: bool = True) -> None:
        """Update the configured age offset in memory."""
        game_cfg = self.data.setdefault("game", {})
        game_cfg["age_offset"] = max(0, int(value))
        if mark_initialized:
            game_cfg["age_offset_initialized"] = True

    def initialize_age_offset_from_game_folder(
        self,
        game_folder: str | Path,
    ) -> Optional[MinAgeFetchResult]:
        """Auto-fetch <minAge> from data/properties.xml ONLY on first game folder load.

        If ``age_offset_initialized`` is already True, does nothing so user edits or
        previously fetched values are never reset on subsequent startups.
        """
        if self.is_age_offset_initialized():
            return None
        folder_str = str(game_folder or "").strip()
        if not folder_str:
            return None

        result = read_min_age_from_properties(folder_str)
        if result.status == "found" and result.min_age is not None:
            self.set_age_offset(result.min_age, mark_initialized=True)
        else:
            self.set_age_offset(DEFAULT_AGE_OFFSET, mark_initialized=True)
        return result


def make_style_key(name: str) -> str:
    """Create a stable slug key from a user-provided style name."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return f"custom_{slug}" if slug else "custom_style"


def make_base_prompt_key(name: str) -> str:
    """Create a stable slug key from a user-provided base prompt preset name."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return f"custom_bp_{slug}" if slug else "custom_bp"
