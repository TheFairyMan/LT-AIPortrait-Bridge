"""Data models used across LT-AIPortrait-Bridge."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class BodyCovering:
    """Represents a <bodyCovering .../> XML entry."""
    covering_type: str
    c1: str = ""
    c2: str = ""
    modifier: str = ""
    pattern: str = ""


@dataclass
class ClothingItem:
    """Represents an equipped clothing entry from <clothingEquipped>."""
    item_id: str
    name: str
    slot: str
    hidden_name: str = ""
    colours: List[str] = field(default_factory=list)
    is_dirty: bool = False
    sealed: bool = False
    displaced_types: List[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        """Return user-visible clothing name (falling back to ID)."""
        return (self.name or self.hidden_name or self.item_id).strip()

    @property
    def is_displaced(self) -> bool:
        """True if any active displacement type exposes part of this garment."""
        return any(
            (dt or "").strip().upper() not in {"", "NONE", "REMOVE_OR_EQUIP"}
            for dt in self.displaced_types
        )


def is_unique_npc_id(char_id: str) -> bool:
    """Return True if ``char_id`` belongs to a pre-made Lilith's Throne unique NPC (``-1,<Name>``)."""
    return (char_id or "").strip().startswith("-1,")


@dataclass
class CharacterRecord:
    """Normalized representation of a character parsed from a Lilith's Throne save."""
    # Core identity
    char_id: str
    source_tag: str  # "NPC" or "playerCharacter"
    path_name: str = ""
    name_feminine: str = ""
    name_masculine: str = ""
    name_androgynous: str = ""
    surname: str = ""
    generic_name: str = ""
    description: str = ""
    player_knows_name: bool = True
    gender_identity: str = ""
    history: str = ""
    sexual_orientation: str = ""
    personality_traits: List[str] = field(default_factory=list)
    level: int = 0
    year_of_birth: Optional[int] = None
    month_of_birth: str = ""
    day_of_birth: Optional[int] = None
    age_appearance_difference: int = 0
    age_appearance_absolute: int = 0
    age: Optional[int] = None
    apparent_age: Optional[int] = None
    world_location: str = ""

    # Body & appearance
    subspecies: str = ""
    body_material: str = "FLESH"
    feral: bool = False
    femininity: int = 50
    height_cm: int = 165
    body_size: int = 50
    muscle: int = 50
    hair_type: str = ""
    hair_style: str = ""
    hair_length_cm: int = 0
    eye_type: str = ""
    eye_pairs: int = 1
    iris_shape: str = ""
    pupil_shape: str = ""
    ear_type: str = ""
    face_type: str = ""
    facial_hair: str = ""
    lip_size: int = 1
    horn_type: str = "NONE"
    horn_length_cm: int = 0
    horns_per_row: int = 2
    horn_rows: int = 1
    antenna_type: str = "NONE"
    arm_type: str = "HUMAN"
    arm_rows: int = 1
    torso_type: str = "HUMAN"
    leg_type: str = "HUMAN"
    leg_config: str = "BIPEDAL"
    foot_structure: str = "PLANTIGRADE"
    breast_type: str = "HUMAN"
    breast_size: int = 0
    breast_shape: str = ""
    breast_rows: int = 1
    ass_type: str = "HUMAN"
    ass_size: int = 2
    hip_size: int = 2
    tail_type: str = "NONE"
    tail_count: int = 1
    tail_girth: int = 2
    tail_length: float = 0.0
    wing_type: str = "NONE"
    wing_size: int = 0
    tentacle_type: str = "NONE"
    has_penis: bool = False
    penis_type: str = "NONE"
    penis_size_cm: int = 0
    penis_girth: int = 0
    penis_pierced: bool = False
    penis_mods: List[str] = field(default_factory=list)
    testicle_count: int = 0
    testicle_size: int = 0
    testicles_internal: bool = False
    has_vagina: bool = False
    vagina_type: str = "NONE"
    labia_size: int = 0
    clit_size_cm: int = 0
    vagina_pierced: bool = False
    vagina_mods: List[str] = field(default_factory=list)

    # Coverings & clothing
    coverings: Dict[str, BodyCovering] = field(default_factory=dict)
    equipped_clothing: List[ClothingItem] = field(default_factory=list)
    extra_concealed_slots: List[str] = field(default_factory=list)
    equipped_weapons: List[str] = field(default_factory=list)

    @property
    def is_player(self) -> bool:
        return self.source_tag == "playerCharacter" or self.char_id == "PlayerCharacter"

    @property
    def is_unique_npc(self) -> bool:
        """True if this character is a pre-made unique NPC (ID starting with '-1,')."""
        return is_unique_npc_id(self.char_id)

    @property
    def preferred_first_name(self) -> str:
        """Pick gendered name matching femininity (LT convention)."""
        if self.femininity >= 60:
            return self.name_feminine or self.name_androgynous or self.name_masculine
        if self.femininity < 40:
            return self.name_masculine or self.name_androgynous or self.name_feminine
        return self.name_androgynous or self.name_feminine or self.name_masculine

    @property
    def full_known_name(self) -> str:
        first = self.preferred_first_name.strip()
        last = self.surname.strip()
        if first and last:
            return f"{first} {last}"
        return first or last or self.generic_name or self.char_id

    @property
    def display_name(self) -> str:
        """Human-friendly display name for the character list."""
        if self.is_player:
            return f"{self.full_known_name} [Player]"
        known = self.full_known_name
        gen = self.generic_name.strip()
        if not self.player_knows_name and gen:
            if known and known != gen:
                return f"{gen} ({known})"
            return gen
        if gen and gen.lower() != known.lower():
            return f"{known} [{gen}]"
        return known or self.char_id

    def search_blob(self) -> str:
        """Lowercase combined string used for fast name/ID/trait filtering."""
        parts = [
            self.char_id,
            self.name_feminine,
            self.name_masculine,
            self.name_androgynous,
            self.surname,
            self.generic_name,
            self.subspecies,
            self.gender_identity,
            self.history,
            self.world_location,
            " ".join(self.personality_traits),
            " ".join(item.display_name for item in self.equipped_clothing),
        ]
        return " ".join(p for p in parts if p).lower()


@dataclass
class SaveFileInfo:
    """Metadata about a discovered Lilith's Throne XML save file."""
    path: Path
    name: str
    modified_time: datetime
    save_kind: str  # "AutoSave", "QuickSave", or "Manual"
    size_bytes: int = 0

    @property
    def label(self) -> str:
        ts = self.modified_time.strftime("%Y-%m-%d %H:%M:%S")
        return f"[{self.save_kind}] {self.name}  ({ts})"


@dataclass
class ParsedSave:
    """Result of parsing a single save XML file."""
    save_path: Path
    game_id: str
    game_version: str
    game_date: Optional[str] = None
    seconds_passed: int = 0
    characters: List[CharacterRecord] = field(default_factory=list)


@dataclass
class StylePreset:
    """Prompt style preset (built-in or user-defined)."""
    key: str
    name: str
    description: str
    llm_instruction: str
    mode: str = "natural"  # "natural", "tags", "mixed", or "custom"
    built_in: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "description": self.description,
            "llm_instruction": self.llm_instruction,
            "mode": self.mode,
            "built_in": self.built_in,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StylePreset":
        return cls(
            key=str(data.get("key", "")),
            name=str(data.get("name", "Custom Style")),
            description=str(data.get("description", "")),
            llm_instruction=str(data.get("llm_instruction", "")),
            mode=str(data.get("mode", "custom")),
            built_in=bool(data.get("built_in", False)),
        )


@dataclass
class BasePromptPreset:
    """Editable LLM system base prompt preset (built-in or user-defined)."""
    key: str
    name: str
    text: str
    built_in: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "text": self.text,
            "built_in": self.built_in,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BasePromptPreset":
        return cls(
            key=str(data.get("key", "")),
            name=str(data.get("name", "Custom Base Prompt")),
            text=str(data.get("text", "")),
            built_in=bool(data.get("built_in", False)),
        )


@dataclass
class RacePromptEntry:
    """User-editable per-race / per-subspecies prompt guide or direct snippet."""
    race_key: str
    prompt_snippet: str
    label: str = ""
    enabled: bool = True
    include_in_llm: bool = True
    include_in_direct: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "race_key": self.race_key,
            "label": self.label,
            "prompt_snippet": self.prompt_snippet,
            "enabled": self.enabled,
            "include_in_llm": self.include_in_llm,
            "include_in_direct": self.include_in_direct,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RacePromptEntry":
        return cls(
            race_key=str(data.get("race_key", "")).strip(),
            label=str(data.get("label", "")).strip(),
            prompt_snippet=str(data.get("prompt_snippet", "")).strip(),
            enabled=bool(data.get("enabled", True)),
            include_in_llm=bool(data.get("include_in_llm", True)),
            include_in_direct=bool(data.get("include_in_direct", False)),
        )


@dataclass
class LoraEntry:
    """LoRA item for A1111 / Forge-neo prompt syntax."""
    name: str
    weight: float = 1.0
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "weight": self.weight, "enabled": self.enabled}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LoraEntry":
        return cls(
            name=str(data.get("name", "")).strip(),
            weight=float(data.get("weight", 1.0)),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class LlmConfig:
    """Typed configuration for local and external/cloud text LLM providers."""
    enabled: bool = False
    provider: str = "openai"  # openai, koboldcpp, openrouter, deepseek, novelai_text, openai_cloud, anthropic, gemini, aihorde_text
    openai_base_url: str = "http://127.0.0.1:1234/v1"
    openai_api_key: str = ""
    openai_model: str = ""
    kobold_base_url: str = "http://127.0.0.1:5001"
    cloud: Dict[str, Any] = field(default_factory=dict)
    use_default_sampling: bool = False
    reasoning_effort: str = "default"  # default, off, low, medium, high, xhigh
    temperature: float = 0.4
    max_tokens: int = 1024
    top_p: float = 0.9
    timeout_seconds: int = 60

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "openai_base_url": self.openai_base_url,
            "openai_api_key": self.openai_api_key,
            "openai_model": self.openai_model,
            "kobold_base_url": self.kobold_base_url,
            "cloud": dict(self.cloud),
            "use_default_sampling": self.use_default_sampling,
            "reasoning_effort": self.reasoning_effort,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "top_p": self.top_p,
            "timeout_seconds": self.timeout_seconds,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LlmConfig":
        raw_cloud = data.get("cloud", {})
        return cls(
            enabled=bool(data.get("enabled", False)),
            provider=str(data.get("provider", "openai")),
            openai_base_url=str(data.get("openai_base_url", "http://127.0.0.1:1234/v1")),
            openai_api_key=str(data.get("openai_api_key", "")),
            openai_model=str(data.get("openai_model", "")),
            kobold_base_url=str(data.get("kobold_base_url", "http://127.0.0.1:5001")),
            cloud=dict(raw_cloud) if isinstance(raw_cloud, dict) else {},
            use_default_sampling=bool(data.get("use_default_sampling", False)),
            reasoning_effort=str(data.get("reasoning_effort", "default") or "default").strip().lower(),
            temperature=float(data.get("temperature", 0.4)),
            max_tokens=int(data.get("max_tokens", 1024)),
            top_p=float(data.get("top_p", 0.9)),
            timeout_seconds=int(data.get("timeout_seconds", 60)),
        )


@dataclass
class A1111Config:
    """Typed configuration for A1111 / Forge-neo image generation."""
    base_url: str = "http://127.0.0.1:7860"
    checkpoint: str = ""
    sampler_name: str = "DPM++ 2M Karras"
    scheduler: str = "Automatic"
    width: int = 832
    height: int = 1216
    steps: int = 24
    cfg_scale: float = 6.5
    seed: int = -1
    loras: List[LoraEntry] = field(default_factory=list)
    timeout_seconds: int = 180

    def to_dict(self) -> Dict[str, Any]:
        return {
            "base_url": self.base_url,
            "checkpoint": self.checkpoint,
            "sampler_name": self.sampler_name,
            "scheduler": self.scheduler,
            "width": self.width,
            "height": self.height,
            "steps": self.steps,
            "cfg_scale": self.cfg_scale,
            "seed": self.seed,
            "loras": [l.to_dict() for l in self.loras if l.name.strip()],
            "timeout_seconds": self.timeout_seconds,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "A1111Config":
        raw_loras = data.get("loras", [])
        loras = [
            LoraEntry.from_dict(item)
            for item in raw_loras
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ]
        return cls(
            base_url=str(data.get("base_url", "http://127.0.0.1:7860")),
            checkpoint=str(data.get("checkpoint", "")),
            sampler_name=str(data.get("sampler_name", "DPM++ 2M Karras")),
            scheduler=str(data.get("scheduler", "Automatic")),
            width=int(data.get("width", 832)),
            height=int(data.get("height", 1216)),
            steps=int(data.get("steps", 24)),
            cfg_scale=float(data.get("cfg_scale", 6.5)),
            seed=int(data.get("seed", -1)),
            loras=loras,
            timeout_seconds=int(data.get("timeout_seconds", 180)),
        )
