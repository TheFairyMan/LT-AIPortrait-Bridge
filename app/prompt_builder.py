"""Direct (no-LLM) and LLM-assisted prompt builders for LT-AIPortrait-Bridge.

Enforces strict priority ordering:
1. Core identity (subject tag, gender/femininity, trap/otoko no ko, age, species, skin/coat)
2. Head & face (hair, exact eyes, ears, horns, antennae, facial hair, lips, makeup)
3. Body & build (relative stature, build, muscle, natural bust/chest, hips, ass, tail, wings)
4. Clothing (Equipped Clothes by slot + empty/missing slots OR Custom Clothes — omits weapons)

And Quality & Art Style placement (Prefix or Postfix). When Quality & Art Style
is blank and LLM refinement is ON, attaches the fallback instruction telling the
LLM to include appropriate quality/art-style tags itself.
"""
from __future__ import annotations

from copy import copy as shallow_copy
from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Set, Tuple

from app.config_store import EMPTY_QUALITY_FALLBACK_INSTRUCTION
from app.lt_enums import (
    TRAP_GENDERS,
    age_category_descriptor,
    ass_size_descriptor,
    body_size_descriptor,
    bust_size_descriptor,
    clitoris_size_descriptor,
    covering_uses_second_colour,
    facial_hair_descriptor,
    femininity_descriptor,
    format_displacement_list,
    format_gender_identity,
    format_hair_pattern_display,
    format_hair_pattern_natural,
    format_hair_pattern_tags,
    format_hair_style_tag,
    format_hip_description,
    format_subspecies,
    format_tail_description,
    hair_length_descriptor,
    height_descriptor,
    horn_length_descriptor,
    humanize_colour,
    humanize_token,
    labia_size_descriptor,
    lip_size_descriptor,
    muscle_descriptor,
    penis_girth_descriptor,
    penis_length_descriptor,
    subject_tag_for_gender,
    testicle_size_descriptor,
    unique_colours,
    wing_size_descriptor,
)
from app.models import BodyCovering, CharacterRecord, ClothingItem, RacePromptEntry, StylePreset

# Garments whose names indicate lower-body or full-body coverage (used to avoid false "no pants" warnings).
_LOWER_COVERAGE_KEYWORDS = (
    "dress",
    "gown",
    "robe",
    "jumpsuit",
    "bodysuit",
    "catsuit",
    "leotard",
    "swimsuit",
    "onesie",
    "skirt",
    "shorts",
    "pants",
    "trousers",
    "slacks",
    "jeans",
    "leggings",
    "breeches",
    "hakama",
    "kilt",
    "sarong",
)
_FULL_BODY_KEYWORDS = (
    "dress",
    "gown",
    "robe",
    "jumpsuit",
    "bodysuit",
    "catsuit",
    "onesie",
    "swimsuit",
    "leotard",
    "kimono",
    "yukata",
    "habit",
    "cassock",
    "romper",
    "overalls",
)

# Garment keywords matching ItemTag.TRANSPARENT or open-front/cupless/crotchless cuts
# that do NOT conceal inner clothing layers underneath them.
_TRANSPARENT_OR_OPEN_KEYWORDS = (
    "transparent",
    "sheer",
    "see-through",
    "see through",
    "fishnet",
    "mesh",
    "translucent",
    "cupless",
    "open-cup",
    "open cup",
    "crotchless",
    "open-crotch",
    "open crotch",
)

# Outer TORSO_OVER garments that leave chest/stomach layers open or visible.
_NON_CONCEALING_TORSO_OVER_KEYWORDS = (
    "open ",
    "open-",
    "unbuttoned",
    "shawl",
    "cape",
    "scarf",
    "bolero",
    "shrug",
    "harness",
    "pauldron",
    "bandolier",
    "apron",
    "suspenders",
)

# Midriff-baring tops (matches CONCEALED_PARTIAL_TORSO_STOMACH_VISIBLE).
_CROP_TOP_KEYWORDS = ("crop ", "cropped", "crop-top", "croptop", "midriff", "tube top", "bandeau")

# Full-length leg garments (matches CONCEALED_ANKLES_FROM_TROUSERS).
_LONG_TROUSER_KEYWORDS = (
    "trousers",
    "pants",
    "jeans",
    "slacks",
    "breeches",
    "leggings",
    "sweatpants",
    "joggers",
    "chinos",
    "hakama",
    "tights",
)
_SHORT_OR_OPEN_LEG_KEYWORDS = ("shorts", "hotpants", "skirt", "miniskirt", "kilt", "loincloth", "sarong")

_CUSTOM_FOOTWEAR_OR_FULL_OUTFIT_KEYWORDS = (
    "shoe",
    "shoes",
    "boot",
    "boots",
    "heel",
    "heels",
    "sandal",
    "sandals",
    "sneaker",
    "sneakers",
    "geta",
    "loafer",
    "loafers",
    "slipper",
    "slippers",
    "clog",
    "clogs",
    "sock",
    "socks",
    "stocking",
    "stockings",
    "tights",
    "pantyhose",
    "barefoot",
    "footwear",
    "uniform",
    "armor",
    "armour",
    "costume",
    "full outfit",
    "kimono",
    "suit",
)

_CUSTOM_EXPOSED_KEYWORDS = (
    "nude",
    "naked",
    "bottomless",
    "no pants and no underwear",
    "no bottoms",
    "exposed genitals",
    "exposed penis",
    "exposed cock",
    "exposed pussy",
    "exposed vagina",
    "genitals exposed",
)


_CUSTOM_STOMACH_EXPOSED_KEYWORDS = (
    "nude",
    "naked",
    "topless",
    "bikini",
    "crop top",
    "croptop",
    "crop-top",
    "cropped",
    "midriff",
    "bare stomach",
    "bare belly",
    "swimsuit",
    "bra only",
    "lingerie",
)

# Slots considered head/neck-only accessories (do NOT count as body clothing for Clothed Variant checks).
_ACCESSORY_ONLY_SLOTS = {"NECK", "HAIR", "HEAD"}
_LORA_TAG_RE = re.compile(r"\s*,?\s*<lora:[^>]+>\s*,?\s*", re.IGNORECASE)
_DOLL_GENDER_KEYWORDS = ("DOLL", "MANNEQUIN", "NEUTER")


def character_has_body_clothing(char: CharacterRecord) -> bool:
    """True when the character has equipped gear beyond NECK/HAIR/HEAD accessories."""
    return any(
        (item.slot or "").strip().upper() not in _ACCESSORY_ONLY_SLOTS
        for item in char.equipped_clothing
    )


def make_naked_character_copy(char: CharacterRecord) -> CharacterRecord:
    """Return a non-mutating copy of char with all equipped clothing removed."""
    naked = shallow_copy(char)
    naked.equipped_clothing = []
    naked.extra_concealed_slots = []
    return naked


def _split_prompt_tokens(text: str) -> List[str]:
    """Split a comma-separated prompt block into normalized non-empty lowercase tokens.

    Collapses duplicate commas (e.g. ``@samneco,, transparent``) and surrounding
    whitespace so whole-block quality comparisons remain accurate even if an LLM
    tidies punctuation or spacing.
    """
    return [
        re.sub(r"\s+", " ", part).strip().lower()
        for part in (text or "").split(",")
        if part.strip()
    ]


def _strip_matching_quality_edge(text: str, quality_style: str, side: str) -> Tuple[str, bool]:
    """If ``text`` starts (side='prefix') or ends (side='postfix') with the full ``quality_style`` block, strip it.

    Returns ``(updated_text, matched)``.
    """
    qa_clean = (quality_style or "").strip().strip(",").strip()
    if not text or not qa_clean:
        return text, False

    qa_low = qa_clean.lower()
    text_low = text.lower()

    # Fast path: exact case-insensitive match at edge
    if side == "prefix" and text_low.startswith(qa_low):
        rest = text[len(qa_clean):]
        if not rest or rest[0] in ",;\n\r\t ":
            return rest.lstrip(" ,;\n\t"), True
    if side == "postfix" and text_low.endswith(qa_low):
        head = text[: len(text) - len(qa_clean)]
        if not head or head[-1] in ",;\n\r\t ":
            return head.rstrip(" ,;\n\t"), True

    # Normalized token-sequence match (handles ',,' vs ',' and extra whitespace)
    qa_tokens = _split_prompt_tokens(qa_clean)
    if not qa_tokens:
        return text, False
    raw_segments = [seg.strip() for seg in text.split(",") if seg.strip()]
    norm_segments = [re.sub(r"\s+", " ", seg).lower() for seg in raw_segments]
    n = len(qa_tokens)
    if len(norm_segments) < n:
        return text, False

    if side == "prefix" and norm_segments[:n] == qa_tokens:
        return ", ".join(raw_segments[n:]).strip(" ,;\n\t"), True
    if side == "postfix" and norm_segments[-n:] == qa_tokens:
        return ", ".join(raw_segments[:-n]).strip(" ,;\n\t"), True

    return text, False


def has_quality_block_at_edge(body_prompt: str, quality_style: str, placement: str = "prefix") -> bool:
    """Return True if ``body_prompt`` already contains the entire ``quality_style`` block at ``placement``."""
    qa = (quality_style or "").strip().strip(",").strip()
    if not qa or not (body_prompt or "").strip():
        return False
    side = "postfix" if (placement or "prefix").strip().lower() == "postfix" else "prefix"
    _, matched = _strip_matching_quality_edge(body_prompt.strip(), qa, side)
    return matched


def strip_quality_from_prompt(prompt: str, quality_style: str) -> str:
    """Remove LoRA tags and a matching leading/trailing Quality & Art Style block from a reference prompt."""
    text = (prompt or "").strip()
    if not text:
        return ""
    text = _LORA_TAG_RE.sub(", ", text)
    text = re.sub(r",\s*,+", ", ", text).strip(" ,\n\t")

    qa = (quality_style or "").strip().strip(",").strip()
    if qa:
        text, stripped_pre = _strip_matching_quality_edge(text, qa, "prefix")
        if not stripped_pre:
            text, _ = _strip_matching_quality_edge(text, qa, "postfix")
    return text.strip(" ,\n\t")


@dataclass
class ClothingVisibility:
    """Result of evaluating outer-layer clothing concealment & displacement/opening."""
    visible_items: List[ClothingItem] = field(default_factory=list)
    covered_items: List[Tuple[ClothingItem, List[str]]] = field(default_factory=list)
    revealed_by_displacement: Dict[int, List[str]] = field(default_factory=dict)


@dataclass
class GenitalVisibility:
    """Result of clothing-coverage / displacement visibility gating for genitals."""
    penis_exposed: bool = False
    vagina_exposed: bool = False
    groin_exposed: bool = False
    penis_blockers: List[str] = field(default_factory=list)
    vagina_blockers: List[str] = field(default_factory=list)
    displaced_notes: List[str] = field(default_factory=list)

    @property
    def any_exposed(self) -> bool:
        """True if either penis or vagina is uncovered/exposed."""
        return bool(self.penis_exposed or self.vagina_exposed)


@dataclass
class CharacterPromptSections:
    """Extracted visual features organized strictly by priority group."""
    core_identity: List[str] = field(default_factory=list)
    head_face: List[str] = field(default_factory=list)
    head_face_tags: List[str] = field(default_factory=list)
    body_build: List[str] = field(default_factory=list)
    body_build_tags: List[str] = field(default_factory=list)
    body_build_llm: List[str] = field(default_factory=list)
    clothing: List[str] = field(default_factory=list)
    clothing_tags: List[str] = field(default_factory=list)
    clothing_slotted: List[str] = field(default_factory=list)
    covered_clothing_slotted: List[str] = field(default_factory=list)
    missing_slots: List[str] = field(default_factory=list)
    direct_missing_tags: List[str] = field(default_factory=list)
    exposed_genitals: List[str] = field(default_factory=list)
    exposed_genitals_tags: List[str] = field(default_factory=list)
    exposed_genitals_llm: List[str] = field(default_factory=list)
    race_prompt_snippets: List[str] = field(default_factory=list)
    equipped_weapons: List[str] = field(default_factory=list)
    undress_state: str = ""
    is_custom_clothes: bool = False
    stomach_exposed: bool = False
    is_smooth_doll_groin: bool = False
    hair_is_multicolored: bool = False
    hair_pattern_name: str = ""
    hair_primary_colour: str = ""
    hair_secondary_colour: str = ""
    hair_pattern_tags: List[str] = field(default_factory=list)
    eyes_are_heterochromatic: bool = False
    eye_colours: List[str] = field(default_factory=list)


def _join_colours(cols: List[str], comma_free: bool = False) -> str:
    if not cols:
        return ""
    if len(cols) == 1:
        return cols[0]
    if len(cols) == 2:
        return f"{cols[0]} and {cols[1]}"
    if comma_free:
        return " ".join(cols[:-1]) + f" and {cols[-1]}"
    return ", ".join(cols[:-1]) + f", and {cols[-1]}"


def _covering_colour_phrase(cov: BodyCovering, respect_pattern: bool = True) -> str:
    """Format covering colour(s), ignoring leftover c2 when pattern is plain/single-colour."""
    if respect_pattern and not covering_uses_second_colour(cov.pattern):
        return humanize_colour(cov.c1)
    return _join_colours(unique_colours([cov.c1, cov.c2]))


def _is_slime_material(char: CharacterRecord) -> bool:
    return (char.body_material or "").strip().upper() == "SLIME"


def _find_first_covering(char: CharacterRecord, keys: Tuple[str, ...]) -> BodyCovering | None:
    for key in keys:
        if key in char.coverings:
            return char.coverings[key]
    return None


def _slime_covering_phrase(cov: BodyCovering, noun: str = "slime") -> str:
    """Format a SLIME_* covering into e.g. 'pink gooey slime'."""
    col = _covering_colour_phrase(cov)
    mod = humanize_token(cov.modifier) if cov.modifier else ""
    if mod in {"eye", "fluid", "none"}:
        mod = ""
    bits = [b for b in (col, mod, noun) if b]
    return " ".join(bits)


_ELEMENTAL_COVERING_PREFIXES = (
    "SLIME_",
    "FIRE_",
    "ICE_",
    "WATER_",
    "AIR_",
    "EARTH_",
    "ARCANE_",
    "STONE_",
    "RUBBER_",
)


def _is_elemental_covering_key(key: str) -> bool:
    return key.startswith(_ELEMENTAL_COVERING_PREFIXES)


def _is_eye_covering(key: str, cov: BodyCovering) -> bool:
    """True when a BodyCovering entry actually represents eye irises (never skin)."""
    if (cov.modifier or "").strip().upper() == "EYE":
        return True
    if (cov.pattern or "").strip().upper().startswith("EYE_IRISES"):
        return True
    return key.startswith("EYE_") or key.endswith("_EYE") or "_EYE_" in key


def _find_hair_covering(char: CharacterRecord) -> BodyCovering | None:
    if _is_slime_material(char):
        slime_hair = _find_first_covering(char, ("SLIME_MAIN_HAIR", "SLIME_HAIR", "SLIME_MAIN_SKIN"))
        if slime_hair is not None:
            return slime_hair
    hair_type_upper = (char.hair_type or "").strip().upper()
    if hair_type_upper:
        for candidate in (f"HAIR_{hair_type_upper}", hair_type_upper):
            if candidate in char.coverings and "HAIR" in candidate:
                return char.coverings[candidate]
    for key, cov in char.coverings.items():
        if key.startswith("BODY_HAIR_") or key.startswith("PUBIC_HAIR_") or _is_elemental_covering_key(key):
            continue
        if key.startswith("HAIR_") or key.endswith("_HAIR"):
            return cov
    return None


def _find_eye_covering(char: CharacterRecord) -> BodyCovering | None:
    """Locate eye iris covering reliably for slime, vanilla, AND prefixed/modded types.

    Checks ``EYE_<eye_type>`` (e.g. ``EYE_HUMAN``, ``EYE_DEMON_COMMON``, ``EYE_FOX_MORPH``)
    before raw ``<eye_type>`` so ``<eye type="HUMAN"/>`` never accidentally matches the
    ``HUMAN`` skin covering.
    """
    if _is_slime_material(char):
        slime_eye = _find_first_covering(char, ("SLIME_EYE_IRIS", "SLIME_MAIN_SKIN"))
        if slime_eye is not None:
            return slime_eye

    excluded = {
        "EYE_PUPILS",
        "EYE_SCLERA",
        "SLIME_EYE_PUPIL",
        "SLIME_EYE_SCLERA",
        "FIRE_EYE_PUPIL",
        "FIRE_EYE_SCLERA",
        "STONE_EYE_PUPIL",
        "STONE_EYE_SCLERA",
        "RUBBER_EYE_PUPIL",
        "RUBBER_EYE_SCLERA",
    }
    mat_upper = (char.body_material or "FLESH").strip().upper()

    # 1. Prefer EYE_<eye_type> (vanilla LT convention: eye type="HUMAN" -> EYE_HUMAN,
    #    "DEMON_COMMON" -> EYE_DEMON_COMMON, "FOX_MORPH" -> EYE_FOX_MORPH)
    eye_type_key = (char.eye_type or "").strip().upper()
    if eye_type_key:
        prefixed_key = f"EYE_{eye_type_key}"
        if prefixed_key in char.coverings and prefixed_key not in excluded:
            return char.coverings[prefixed_key]
        # Exact match for prefixed/modded eye IDs (e.g. innoxia_raptor_eye, innoxia_sheep_eye),
        # guarded so non-eye coverings like HUMAN skin are never returned.
        if eye_type_key in char.coverings and eye_type_key not in excluded:
            cand = char.coverings[eye_type_key]
            if _is_eye_covering(eye_type_key, cand):
                return cand

    # 2. Match explicit iris pattern (ignoring unused elemental material coverings on FLESH bodies)
    for key, cov in char.coverings.items():
        if key in excluded or (mat_upper == "FLESH" and _is_elemental_covering_key(key)):
            continue
        if (cov.pattern or "").strip().upper().startswith("EYE_IRISES"):
            return cov

    # 3. Match explicit EYE modifier (excluding pupils/sclera/unused elemental coverings)
    for key, cov in char.coverings.items():
        if key in excluded or (mat_upper == "FLESH" and _is_elemental_covering_key(key)):
            continue
        if (cov.modifier or "").strip().upper() == "EYE":
            return cov

    # 4. Prefix / suffix / substring fallback for modded covering IDs
    for key, cov in char.coverings.items():
        if key in excluded or (mat_upper == "FLESH" and _is_elemental_covering_key(key)):
            continue
        if key.startswith("EYE_") or key.endswith("_EYE") or "_EYE_" in key:
            return cov

    return None


def _normalize_race_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").strip().lower())


def find_matching_race_prompts(
    subspecies: str,
    race_prompts: Optional[List[RacePromptEntry]],
    target_mode: Optional[str] = None,
) -> List[RacePromptEntry]:
    """Match configured per-race prompt entries flexibly & case-insensitively.

    When ``target_mode`` is ``"llm"`` or ``"direct"``, filters to entries toggled
    for that mode (entries default to LLM-only).
    """
    if not subspecies or not race_prompts:
        return []
    raw_lower = subspecies.strip().lower()
    human_lower = format_subspecies(subspecies).lower()
    raw_norm = _normalize_race_key(raw_lower)
    human_norm = _normalize_race_key(human_lower)
    mode = (target_mode or "").strip().lower()

    matched: List[RacePromptEntry] = []
    for entry in race_prompts:
        if not entry.enabled or not entry.prompt_snippet.strip():
            continue
        if mode == "llm" and not entry.include_in_llm:
            continue
        if mode == "direct" and not entry.include_in_direct:
            continue
        key_raw = entry.race_key.strip().lower()
        if not key_raw:
            continue
        key_norm = _normalize_race_key(key_raw)
        if key_raw in {raw_lower, human_lower} or (key_norm and key_norm in {raw_norm, human_norm}):
            matched.append(entry)
    return matched


def _format_skin_description(cov: BodyCovering) -> str:
    """Format a MAIN_SKIN covering cleanly, respecting pattern & ignoring leftover c2 when NONE."""
    c1 = humanize_colour(cov.c1)
    if not c1:
        return ""
    pat_up = (cov.pattern or "").strip().upper()
    if pat_up in {"", "NONE", "FLUID"}:
        return f"{c1} skin"
    if pat_up in {"FRECKLED", "FRECKLED_FACE"}:
        return f"{c1} skin, freckles"
    if covering_uses_second_colour(pat_up):
        c2 = humanize_colour(cov.c2)
        if c2 and c2 != c1:
            pat_txt = humanize_token(pat_up)
            return f"{c1} and {c2} {pat_txt} skin"
    return f"{c1} skin"


def _find_skin_covering(char: CharacterRecord) -> BodyCovering | None:
    """Resolve active torso skin covering respecting ``<torso type="..."/>``.

    - Matches exact LT ``MAIN_SKIN`` covering IDs (``HUMAN``, ``DEMON_COMMON``, ``ANGEL``)
      as well as legacy ``IMP`` -> ``DEMON_COMMON`` and ``*_SKIN`` coverings.
    - When ``torso_type == "HUMAN"`` (e.g., mouse-girl with human skin and a pink mouse tail),
      prefers ``HUMAN`` skin so tail/part-only coverings like ``innoxia_mouse_skin`` do not
      override torso skin.
    - When ``torso_type`` is non-human (e.g. ``DEMON_COMMON``, ``ANGEL``, ``WarWar_alraune_torso``,
      ``GURETO_nomu_torso``), prioritizes the matching race/mod skin covering over leftover
      ``HUMAN`` template entries.
    """
    torso_key = (char.torso_type or "").strip().upper()
    if torso_key == "IMP":
        torso_key = "DEMON_COMMON"

    if torso_key in {"HUMAN", "DEMON_COMMON", "ANGEL"} and torso_key in char.coverings:
        return char.coverings[torso_key]

    if torso_key in char.coverings and "SKIN" in torso_key:
        return char.coverings[torso_key]

    if torso_key in {"", "HUMAN"}:
        if "HUMAN" in char.coverings:
            return char.coverings["HUMAN"]

    # Match torso author/race prefix (e.g. WarWar_alraune_torso -> WARWAR_ALRAUNE_SKIN,
    # GURETO_nomu_torso -> GURETO_NOMU_SKIN, DEMON_COMMON -> DEMON_COMMON / DEMON_SKIN)
    if torso_key and torso_key not in {"HUMAN", "NONE"}:
        torso_base = re.sub(r"_TORSO.*$", "", torso_key)
        for candidate in (torso_base, f"{torso_base}_SKIN", f"{torso_base.split('_')[0]}_SKIN"):
            if candidate in char.coverings and not _is_elemental_covering_key(candidate):
                if candidate in {"HUMAN", "DEMON_COMMON", "ANGEL"} or "SKIN" in candidate:
                    return char.coverings[candidate]

        # Match modded/racial skins like WARWAR_ALRAUNE_SKIN or GURETO_NOMU_SKIN
        sub_key = (char.subspecies or "").strip().upper()
        sub_match = re.match(r"^([A-Z0-9]+)_([A-Z0-9]+)_SUBSPECIES_", sub_key)
        if sub_match:
            author, race = sub_match.group(1), sub_match.group(2)
            for key, cov in char.coverings.items():
                if key.startswith(f"{author}_{race}_") and key.endswith("_SKIN") and not _is_elemental_covering_key(key):
                    return cov
            for key, cov in char.coverings.items():
                if f"_{race}_" in key and key.endswith("_SKIN") and not _is_elemental_covering_key(key):
                    return cov

    for key in ("HUMAN", "DEMON_COMMON", "ANGEL", "DEMON_SKIN", "SKIN"):
        if key in char.coverings:
            return char.coverings[key]
    for key, cov in char.coverings.items():
        if (key.endswith("_SKIN") or "_SKIN_" in key) and not _is_elemental_covering_key(key):
            return cov
    return None


# Humanoid body-part types that do NOT make a character a furry/anthro morph.
_NON_ANTHRO_BODY_PART_TYPES = {
    "",
    "HUMAN",
    "NONE",
    "ANGEL",
    "DEMON",
    "DEMON_COMMON",
    "LILIN",
    "ELF",
    "IMP",
    "SLIME",
    "ELEMENTAL",
}

# Races whose tails are bare skin rather than fur/scales/feathers.
_SKIN_TAIL_RACES = {"RAT", "MOUSE", "OPOSSUM", "DEMON", "IMP", "LILIN"}

# Known LT body-part -> covering prefix aliases (e.g. COW_MORPH -> BOVINE_FUR, CAT_MORPH -> FELINE_FUR).
_RACE_COVERING_ALIASES: Dict[str, Tuple[str, ...]] = {
    "COW": ("BOVINE", "COW"),
    "CAT": ("FELINE", "CAT"),
    "DOG": ("CANINE", "DOG"),
    "WOLF": ("LYCAN", "WOLF", "CANINE"),
    "FOX": ("FOX", "VULPINE"),
    "HORSE": ("HORSE", "EQUINE"),
    "SHEEP": ("SHEEP", "OVINE"),
    "RABBIT": ("RABBIT", "LAPINE"),
    "RAT": ("RAT",),
    "MOUSE": ("MOUSE",),
    "BAT": ("BAT",),
    "DEER": ("DEER",),
    "REINDEER": ("REINDEER", "DEER"),
    "HYENA": ("HYENA",),
    "SQUIRREL": ("SQUIRREL",),
    "BADGER": ("BADGER",),
    "ALLIGATOR": ("ALLIGATOR",),
    "HARPY": ("FEATHER", "HARPY"),
    "SPIDER": ("SPIDER", "ARACHNID"),
    "SNAKE": ("SNAKE",),
}


# Animalistic / non-humanoid DEMON_* leg types (hooved, centaur, lamia/snake, arachnid, octopus, fish)
_ANTHRO_DEMON_PART_TYPES = {
    "DEMON_HOOFED",
    "DEMON_HORSE_HOOFED",
    "DEMON_SNAKE",
    "DEMON_SPIDER",
    "DEMON_OCTOPUS",
    "DEMON_FISH",
}

# Direct LT body-part ID -> BodyCoveringType mappings for special vanilla parts.
_DIRECT_PART_COVERING_MAP: Dict[str, Tuple[str, ...]] = {
    "DEMON_COMMON": ("DEMON_COMMON",),
    "DEMON_HAIR_TIP": ("DEMON_COMMON",),
    "DEMON_TAPERED": ("DEMON_COMMON",),
    "DEMON_HOOFED": ("DEMON_COMMON",),
    "DEMON_FEATHERED": ("DEMON_FEATHER",),
    "DEMON_HORSE": ("HORSE_HAIR",),
    "DEMON_HORSE_HOOFED": ("HORSE_HAIR",),
    "DEMON_SNAKE": ("SNAKE_SCALES",),
    "DEMON_SPIDER": ("SPIDER_CHITIN",),
    "DEMON_OCTOPUS": ("OCTOPUS_SKIN",),
    "DEMON_FISH": ("FISH_SCALES",),
    "ANGEL": ("ANGEL_FEATHER", "ANGEL"),
    "LEATHERY": ("WING_LEATHER",),
    "FEATHERED": ("FEATHERS",),
    "INSECT": ("WING_CHITIN",),
}

_MOD_COAT_REMAINDER_PREFIXES = ("FUR", "WOOL", "SCALE", "FEATHER", "CHITIN", "SKIN")


def _is_anthro_body_part(part_type: str) -> bool:
    """True if a body-part type represents a non-human animal/furry/scaly/feathered/chitin morph."""
    key = (part_type or "").strip().upper()
    if key in _ANTHRO_DEMON_PART_TYPES:
        return True
    if key in _NON_ANTHRO_BODY_PART_TYPES:
        return False
    if key.startswith(("DEMON_", "ANGEL_", "ELF_", "LILIN_", "IMP_", "SLIME_", "HUMAN_")):
        return False
    return True


def _extract_part_race_prefixes(part_type: str) -> List[str]:
    """Derive candidate covering prefixes from a vanilla or modded body-part XML ID."""
    key = (part_type or "").strip().upper()
    if not key or key in {"HUMAN", "NONE"}:
        return []
    prefixes: List[str] = []
    # Strip trailing part suffixes (_TORSO, _EAR, _TAIL, _ARM, _LEG, _FACE, _WING, _MORPH)
    stripped = re.sub(r"_(?:TORSO|EAR|EARS|TAIL|ARM|LEG|FACE|WING|WINGS|MORPH)(?:_[A-Z0-9]+)?$", "", key)
    if stripped:
        prefixes.append(stripped)
    # Modded "<AUTHOR>_<RACE>_<PART>" -> also check <RACE>
    m = re.match(r"^[A-Z0-9]+_([A-Z0-9]+)(?:_|$)", stripped)
    if m and m.group(1) not in prefixes:
        prefixes.append(m.group(1))
    # Expand known LT aliases (COW -> BOVINE, CAT -> FELINE, etc.)
    expanded: List[str] = []
    for p in prefixes:
        if p not in expanded:
            expanded.append(p)
        for alias in _RACE_COVERING_ALIASES.get(p, ()):
            if alias not in expanded:
                expanded.append(alias)
    return expanded


def _find_part_covering(
    char: CharacterRecord,
    part_type: str,
    prefer_skin: bool = False,
) -> Optional[BodyCovering]:
    """Resolve the active covering (fur/wool/scales/feathers/chitin/hair/skin) for a specific body part."""
    part_key = (part_type or "").strip().upper()
    if not part_key or part_key in {"HUMAN", "NONE"}:
        return None

    # 1. Exact LT vanilla mapping (DEMON_COMMON, DEMON_FEATHERED, DEMON_HORSE_HOOFED, WING_LEATHER, etc.)
    if part_key in _DIRECT_PART_COVERING_MAP:
        direct_keys = _DIRECT_PART_COVERING_MAP[part_key]
        if prefer_skin and part_key == "ANGEL":
            direct_keys = ("ANGEL", "ANGEL_FEATHER")
        for cand in direct_keys:
            if cand in char.coverings:
                return char.coverings[cand]

    prefixes = _extract_part_race_prefixes(part_key)
    if not prefixes:
        return None

    coat_suffixes = (
        ("_SKIN", "_FUR", "_WOOL", "_SCALES", "_FEATHERS", "_FEATHER", "_CHITIN")
        if prefer_skin
        else ("_FUR", "_WOOL", "_SCALES", "_FEATHERS", "_FEATHER", "_CHITIN", "_SKIN")
    )

    for suffix in coat_suffixes:
        for pref in prefixes:
            cand = f"{pref}{suffix}"
            if cand in char.coverings and not _is_elemental_covering_key(cand):
                if cand.startswith(("HAIR_", "BODY_HAIR_", "PUBIC_HAIR_")):
                    continue
                return char.coverings[cand]
            # Also match "<AUTHOR>_<RACE><suffix>" (e.g. INNOXIA_MOUSE_FUR, WARWAR_ALRAUNE_SKIN)
            for key, cov in char.coverings.items():
                if _is_elemental_covering_key(key) or key.startswith(("HAIR_", "BODY_HAIR_", "PUBIC_HAIR_")):
                    continue
                if key.endswith(suffix) and (key.startswith(f"{pref}_") or f"_{pref}{suffix}" in key):
                    return cov

    # Match modded extended/camelCase suffixes (e.g. CHARISMA_SPIDER_CHITINSMOOTH -> pref=CHARISMA_SPIDER)
    for pref in prefixes:
        for key, cov in char.coverings.items():
            if _is_elemental_covering_key(key) or key.startswith(("HAIR_", "BODY_HAIR_", "PUBIC_HAIR_", "EYE_", "MAKEUP_")):
                continue
            if not key.startswith(f"{pref}_"):
                continue
            remainder = key[len(pref) + 1:]
            if any(remainder.startswith(tok) for tok in _MOD_COAT_REMAINDER_PREFIXES):
                return cov

    # LT special case: horse body coat covering is named HORSE_HAIR (never match other *_HAIR head hair!)
    if any(p in {"HORSE", "EQUINE", "DEMON_HORSE"} for p in prefixes) and "HORSE_HAIR" in char.coverings:
        return char.coverings["HORSE_HAIR"]
    return None


def _format_coat_label(covering_type: str) -> str:
    """Turn a coat covering key like 'CHARISMA_SPIDER_CHITINSMOOTH' or 'FOX_FUR' into clean English."""
    raw = (covering_type or "").strip().upper()
    if raw == "HORSE_HAIR":
        return "horse coat"
    parts = raw.split("_")
    if len(parts) >= 3 and parts[0] not in {"BODY", "PUBIC", "HAIR", "EYE", "SLIME", "DEMON", "ANGEL"}:
        parts = parts[1:]
    modifiers: List[str] = []
    cleaned_words: List[str] = []
    for tok in parts:
        m = re.match(r"^(CHITIN|FUR|WOOL|SCALES?|FEATHERS?|SKIN)(SMOOTH|ROUGH|SHINY|GLOSSY|HARD|SOFT)$", tok)
        if m:
            modifiers.append(m.group(2).lower())
            cleaned_words.append(m.group(1).lower())
        else:
            cleaned_words.append(tok.lower())
    return " ".join(modifiers + cleaned_words).strip() or humanize_token(covering_type)


def _has_full_body_coat(char: CharacterRecord) -> bool:
    """True when the main torso/arms/legs/face are non-human morph parts."""
    main_parts = (char.torso_type, char.arm_type, char.leg_type, char.face_type)
    return any(_is_anthro_body_part(p) for p in main_parts)


def _find_morph_coat_coverings(char: CharacterRecord) -> List[BodyCovering]:
    """Return fur/wool/scale/feather/chitin/horse-hair coverings on active anthro body parts.

    Only returns coverings explicitly tied to an active anthro torso/face/arm/leg part
    so unused template coverings stored in <bodyCore> (such as DEMON_FEATHER on winged-none
    demons/half-demons or leftover HORSE_HAIR) never leak into a character's body coat.
    """
    if not _has_full_body_coat(char):
        return []
    found: List[BodyCovering] = []
    seen_keys: Set[str] = set()

    for part in (char.torso_type, char.face_type, char.arm_type, char.leg_type):
        if not _is_anthro_body_part(part):
            continue
        cov = _find_part_covering(char, part, prefer_skin=False)
        if cov is None or cov.covering_type in seen_keys:
            continue
        if cov.covering_type in {"HUMAN", "DEMON_COMMON", "ANGEL"} or cov.covering_type.endswith("_SKIN"):
            continue
        seen_keys.add(cov.covering_type)
        found.append(cov)

    return found


def _dedupe_colours_for_name(name: str, raw_colours: List[str]) -> List[str]:
    """Deduplicate colour list and avoid repeating a colour already stated in the garment name."""
    name_lower = name.lower()
    cleaned = unique_colours(raw_colours)
    filtered = [c for c in cleaned if c and c not in name_lower]
    return filtered or cleaned


def _is_transparent_or_open(item: ClothingItem) -> bool:
    """True if garment name/ID indicates sheer/transparent or open-cut construction."""
    blob = f"{item.display_name} {item.item_id}".lower()
    return any(kw in blob for kw in _TRANSPARENT_OR_OPEN_KEYWORDS)


def _slots_concealed_by_garment(item: ClothingItem) -> Tuple[Set[str], Set[str]]:
    """Return (currently_concealed_slots, revealed_by_displacement_slots) for one garment.

    Modeled on Lilith's Throne's ``PresetConcealmentLists.java`` and
    ``CharacterInventory.getInventorySlotsConcealed()``:
    - Transparent / open-cut garments do not conceal inner slots.
    - Active displacements in ``<displacedList>`` lift concealment for affected slots.
    """
    slot = (item.slot or "").strip().upper()
    name_lower = item.display_name.lower()
    if not slot or _is_transparent_or_open(item):
        return set(), set()

    base_concealed: Set[str] = set()
    # Trousers' ankle/sock concealment is only lifted by pulling them up/down/off/opening,
    # whereas unzipping only exposes the groin/penis (CONCEALED_UNZIPS_GROIN).
    ankle_slots: Set[str] = set()

    if slot == "TORSO_OVER":
        if not any(kw in name_lower for kw in _NON_CONCEALING_TORSO_OVER_KEYWORDS):
            base_concealed.update({"CHEST", "NIPPLE", "PIERCING_NIPPLE", "STOMACH", "PIERCING_STOMACH"})
        if any(kw in name_lower for kw in _FULL_BODY_KEYWORDS):
            base_concealed.update({"GROIN", "PENIS", "VAGINA", "ANUS", "PIERCING_PENIS", "PIERCING_VAGINA"})

    elif slot == "TORSO_UNDER":
        base_concealed.update({"CHEST", "NIPPLE", "PIERCING_NIPPLE"})
        if not any(kw in name_lower for kw in _CROP_TOP_KEYWORDS):
            base_concealed.update({"STOMACH", "PIERCING_STOMACH"})
        if any(kw in name_lower for kw in _FULL_BODY_KEYWORDS):
            base_concealed.update({"GROIN", "PENIS", "VAGINA", "ANUS", "PIERCING_PENIS", "PIERCING_VAGINA"})

    elif slot == "STOMACH":
        base_concealed.add("PIERCING_STOMACH")
        if "overbust" in name_lower or any(kw in name_lower for kw in ("bodysuit", "catsuit", "swimsuit", "leotard")):
            base_concealed.update({"CHEST", "NIPPLE", "PIERCING_NIPPLE"})
        if any(kw in name_lower for kw in ("bodysuit", "catsuit", "swimsuit", "leotard")):
            base_concealed.update({"GROIN", "PENIS", "VAGINA", "ANUS", "PIERCING_PENIS", "PIERCING_VAGINA"})

    elif slot == "CHEST":
        base_concealed.update({"NIPPLE", "PIERCING_NIPPLE"})

    elif slot == "LEG":
        base_concealed.update({"GROIN", "PENIS", "VAGINA", "ANUS", "PIERCING_PENIS", "PIERCING_VAGINA"})
        is_long_trouser = (
            any(kw in name_lower for kw in _LONG_TROUSER_KEYWORDS)
            and not any(kw in name_lower for kw in _SHORT_OR_OPEN_LEG_KEYWORDS)
        )
        if is_long_trouser:
            ankle_slots.update({"ANKLE", "SOCK"})

    elif slot == "GROIN":
        base_concealed.update({"PENIS", "VAGINA", "ANUS", "PIERCING_PENIS", "PIERCING_VAGINA"})

    elif slot == "FOOT":
        if any(kw in name_lower for kw in ("boot", "boots", "greaves")):
            ankle_slots.add("ANKLE")

    elif slot == "HAND":
        if (
            any(kw in name_lower for kw in ("glove", "gloves", "gauntlet", "mitten"))
            and not any(kw in name_lower for kw in ("fingerless", "sleeve", "wrap", "wrist"))
        ):
            base_concealed.add("FINGER")

    # Never mark a garment as concealing its own slot
    base_concealed.discard(slot)
    ankle_slots.discard(slot)

    active_disp = {
        (dt or "").strip().upper()
        for dt in item.displaced_types
        if (dt or "").strip().upper() not in {"", "NONE", "REMOVE_OR_EQUIP"}
    }

    currently_concealed: Set[str] = set()
    revealed_by_disp: Set[str] = set()

    if base_concealed:
        if active_disp:
            revealed_by_disp.update(base_concealed)
        else:
            currently_concealed.update(base_concealed)

    if ankle_slots:
        if active_disp & {"PULLS_UP", "PULLS_DOWN", "PULLS_OFF", "OPEN"}:
            revealed_by_disp.update(ankle_slots)
        else:
            currently_concealed.update(ankle_slots)

    return currently_concealed, revealed_by_disp


def analyze_clothing_visibility(char: CharacterRecord) -> ClothingVisibility:
    """Classify equipped garments into visible vs. covered/concealed layers.

    Tracks:
    - Which outer garments conceal each inner slot.
    - When an outer garment's active displacement/opening lifts concealment and reveals
      the inner layer underneath.
    - Optional ``<extraBlockedParts>`` slot concealments from the save XML.
    """
    vis = ClothingVisibility()
    if not char.equipped_clothing:
        return vis

    concealed_by: Dict[str, List[str]] = {}
    revealed_by: Dict[str, List[str]] = {}

    for slot_name in char.extra_concealed_slots:
        s_up = (slot_name or "").strip().upper()
        if s_up:
            concealed_by.setdefault(s_up, []).append("extra concealment")

    for outer in char.equipped_clothing:
        concealed_slots, revealed_slots = _slots_concealed_by_garment(outer)
        outer_label = f"[{outer.slot.upper()}] {outer.display_name}" if outer.slot else outer.display_name
        for s in concealed_slots:
            concealed_by.setdefault(s, []).append(outer_label)
        if revealed_slots:
            disp_txt = format_displacement_list(outer.displaced_types)
            rev_note = f"{disp_txt} {outer.display_name}".strip() if disp_txt else outer.display_name
            for s in revealed_slots:
                revealed_by.setdefault(s, []).append(rev_note)

    for item in char.equipped_clothing:
        slot_up = (item.slot or "").strip().upper()
        coverers = concealed_by.get(slot_up, [])
        if coverers:
            vis.covered_items.append((item, list(coverers)))
        else:
            vis.visible_items.append(item)
            if slot_up in revealed_by:
                vis.revealed_by_displacement[id(item)] = list(revealed_by[slot_up])

    return vis


def _format_single_clothing_item(
    item: ClothingItem,
    include_slots: bool = False,
    revealed_under: Optional[List[str]] = None,
    comma_free_colours: bool = False,
) -> str:
    """Format one garment with deduplicated colours, displacement state, and optional reveal note."""
    name = item.display_name
    cols = _dedupe_colours_for_name(name, item.colours)
    col_text = _join_colours(cols, comma_free=comma_free_colours)
    desc = f"{col_text} {name}" if col_text else name
    notes: List[str] = []
    if item.is_displaced:
        disp_txt = format_displacement_list(item.displaced_types)
        if disp_txt:
            notes.append(disp_txt)
    if revealed_under:
        notes.append(f"visible under {', '.join(revealed_under)}")
    if notes:
        desc = f"{desc} ({'; '.join(notes)})"
    if include_slots and item.slot:
        return f"[{item.slot.upper()}] {desc}"
    return desc


def format_clothing_items(
    char: CharacterRecord,
    include_slots: bool = False,
    visible_only: bool = False,
) -> List[str]:
    """Return readable colour + item descriptions (with displacement states, no weapons)."""
    if visible_only:
        vis = analyze_clothing_visibility(char)
        return [
            _format_single_clothing_item(
                item,
                include_slots=include_slots,
                revealed_under=vis.revealed_by_displacement.get(id(item)) if include_slots else None,
            )
            for item in vis.visible_items
        ]
    return [_format_single_clothing_item(item, include_slots=include_slots) for item in char.equipped_clothing]


def _garment_covers_genitals(item) -> tuple[bool, bool]:
    """Return (covers_penis, covers_vagina) for a single equipped garment ignoring displacement."""
    slot = (item.slot or "").strip().upper()
    name_lower = item.display_name.lower()

    # Dedicated organ slots (matches CoverableArea.PENIS / CoverableArea.VAGINA)
    if slot == "PENIS":
        return True, False
    if slot == "VAGINA":
        return False, True

    # Shared groin / leg coverage
    if slot in {"GROIN", "LEG"}:
        return True, True

    # Full-body / skirt garments worn on torso slots
    if slot in {"TORSO_UNDER", "TORSO_OVER"} and any(kw in name_lower for kw in _LOWER_COVERAGE_KEYWORDS):
        return True, True

    return False, False


def check_genital_visibility(
    char: CharacterRecord,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
) -> GenitalVisibility:
    """Determine whether penis, vagina, or smooth doll groin are uncovered and visible.

    Evaluates equipped slots (PENIS, VAGINA, GROIN, LEG, plus lower/full-body torso
    garments) combined with each garment's saved ``<displacedList>``. Any displaced
    garment is treated as exposing the area it otherwise covers; ALL covering layers
    must be absent or displaced for an organ/groin to be considered exposed.
    """
    vis = GenitalVisibility()

    if clothing_mode == "custom":
        text = (custom_clothes or "").strip().lower()
        explicitly_exposed = bool(text) and any(kw in text for kw in _CUSTOM_EXPOSED_KEYWORDS)
        if not text or explicitly_exposed:
            vis.groin_exposed = True
            vis.penis_exposed = char.has_penis
            vis.vagina_exposed = char.has_vagina
        else:
            if char.has_penis:
                vis.penis_blockers.append("custom outfit")
            if char.has_vagina:
                vis.vagina_blockers.append("custom outfit")
        return vis

    penis_blockers: List[str] = []
    vagina_blockers: List[str] = []
    groin_blockers: List[str] = []
    displaced_notes: List[str] = []

    for item in char.equipped_clothing:
        covers_p, covers_v = _garment_covers_genitals(item)
        if not (covers_p or covers_v):
            continue
        if item.is_displaced:
            disp_txt = format_displacement_list(item.displaced_types)
            displaced_notes.append(f"{item.display_name} ({disp_txt})")
            continue
        label = f"[{item.slot.upper()}] {item.display_name}" if item.slot else item.display_name
        if covers_p:
            penis_blockers.append(label)
        if covers_v:
            vagina_blockers.append(label)
        if covers_p and covers_v:
            groin_blockers.append(label)

    vis.penis_blockers = penis_blockers
    vis.vagina_blockers = vagina_blockers
    vis.displaced_notes = displaced_notes
    vis.groin_exposed = len(groin_blockers) == 0
    vis.penis_exposed = char.has_penis and len(penis_blockers) == 0
    vis.vagina_exposed = char.has_vagina and len(vagina_blockers) == 0
    return vis


def _is_stomach_exposed(
    char: CharacterRecord,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
) -> bool:
    """True when the character's stomach/midriff is uncovered by clothing."""
    if clothing_mode == "custom":
        txt = (custom_clothes or "").strip().lower()
        return (not txt) or any(kw in txt for kw in _CUSTOM_STOMACH_EXPOSED_KEYWORDS)
    if not char.equipped_clothing:
        return True
    for item in char.equipped_clothing:
        if item.is_displaced or _is_transparent_or_open(item):
            continue
        slot = (item.slot or "").strip().upper()
        name_lower = item.display_name.lower()
        if slot == "STOMACH":
            return False
        if slot == "TORSO_UNDER" and not any(kw in name_lower for kw in _CROP_TOP_KEYWORDS):
            return False
        if slot == "TORSO_OVER" and not any(kw in name_lower for kw in _NON_CONCEALING_TORSO_OVER_KEYWORDS):
            return False
    return True


def _is_doll_or_genitalless(char: CharacterRecord) -> bool:
    """True if the character has neither penis nor vagina (doll / mannequin / neuter).

    Respects explicit Lilith's Throne gender codes containing '_P_' (penis) or '_V_'
    (vagina) so characters whose gender enum declares genitals aren't misclassified
    when only partial metadata is present.
    """
    if char.has_penis or char.has_vagina:
        return False
    gk = (char.gender_identity or "").strip().upper()
    if "_P_" in gk or "_V_" in gk:
        return False
    return True


def format_genital_descriptions(
    char: CharacterRecord,
    visibility: GenitalVisibility,
    include_refs: bool = False,
    tag_mode: bool = False,
) -> List[str]:
    """Format concise, high-adherence genital descriptions ONLY when uncovered.

    - Omits the weak 'exposed ' prefix and separates base organ, size, girth, and
      non-human type so Danbooru/booru models (e.g. Anima, Illustrious, Pony) and LLMs
      preserve exact size/anatomy instead of dropping them.
    - Adds 'full-package futanari' when a feminine/futanari character has BOTH penis
      and vagina exposed.
    - Explicitly describes smooth, featureless doll crotch when a character has NO
      genitals and their groin is uncovered so models do not invent genitalia.
    - Places any numeric `(ref: ... cm)` cues cleanly at the END of the phrase.
    """
    parts: List[str] = []

    if _is_doll_or_genitalless(char):
        if visibility.groin_exposed:
            if tag_mode:
                parts.extend(["smooth crotch", "featureless crotch", "no genitals", "ken doll anatomy"])
            else:
                parts.append("smooth featureless crotch with no genitals (doll-like anatomy)")
        return parts

    both_exposed = char.has_penis and visibility.penis_exposed and char.has_vagina and visibility.vagina_exposed
    if both_exposed:
        gender_key = (char.gender_identity or "").strip().upper()
        if "FUTANARI" in gender_key or "HERMAPHRODITE" in gender_key or char.femininity >= 50:
            parts.append("full-package futanari")

    if char.has_penis and visibility.penis_exposed:
        len_desc = penis_length_descriptor(char.penis_size_cm, include_cm_ref=False)
        species_adj = ""
        if char.penis_type and char.penis_type.upper() not in {"HUMAN", "NONE"}:
            species_adj = format_subspecies(char.penis_type).replace("-morph", "")
        mods = [
            humanize_token(m)
            for m in char.penis_mods
            if humanize_token(m) and humanize_token(m) not in {"smooth"}
        ]

        if tag_mode:
            parts.append("penis")
            if len_desc:
                parts.append(f"{len_desc} penis")
            if char.penis_girth != 3:
                parts.append(f"{penis_girth_descriptor(char.penis_girth)} penis")
            if species_adj:
                parts.append(f"{species_adj} penis")
            for mod_txt in mods:
                parts.append(f"{mod_txt} penis")
            if char.penis_pierced:
                parts.append("pierced penis")
        else:
            p_bits: List[str] = []
            if len_desc:
                p_bits.append(len_desc)
            if char.penis_girth != 3:
                p_bits.append(penis_girth_descriptor(char.penis_girth))
            if species_adj:
                p_bits.append(species_adj)
            p_bits.extend(mods)
            p_bits.append("penis")
            if char.penis_pierced:
                p_bits.append("(pierced)")
            if include_refs and char.penis_size_cm >= 0:
                p_bits.append(f"(ref: {char.penis_size_cm} cm)")
            parts.append(" ".join(p_bits))

        # External testicles only (skip internal testicles)
        if not char.testicles_internal and char.testicle_count > 0:
            t_size = testicle_size_descriptor(char.testicle_size)
            if char.testicle_count == 2:
                parts.append(f"{t_size} testicles")
            elif char.testicle_count == 1:
                parts.append(f"{t_size} single testicle")
            else:
                parts.append(f"{char.testicle_count} {t_size} testicles")

    if char.has_vagina and visibility.vagina_exposed:
        species_adj = ""
        if char.vagina_type and char.vagina_type.upper() not in {"HUMAN", "NONE"}:
            species_adj = format_subspecies(char.vagina_type).replace("-morph", "")
        mods = [
            humanize_token(m)
            for m in char.vagina_mods
            if humanize_token(m) and humanize_token(m) not in {"smooth", "muscle control"}
        ]
        if tag_mode:
            parts.append("pussy")
            if species_adj:
                parts.append(f"{species_adj} pussy")
            for mod_txt in mods:
                parts.append(f"{mod_txt} pussy")
            if char.labia_size >= 3:
                parts.append(f"{labia_size_descriptor(char.labia_size)} labia")
            if char.clit_size_cm >= 2:
                parts.append(f"{clitoris_size_descriptor(char.clit_size_cm, include_cm_ref=False)} clitoris")
            if char.vagina_pierced:
                parts.append("pierced pussy")
        else:
            v_bits: List[str] = []
            if species_adj:
                v_bits.append(species_adj)
            v_bits.extend(mods)
            v_bits.append("vagina")
            if char.labia_size >= 3:
                v_bits.append(f"with {labia_size_descriptor(char.labia_size)} labia")
            elif char.labia_size == 0 and not char.has_penis:
                v_bits.append("with neat labia")
            if char.clit_size_cm >= 2:
                clit_txt = clitoris_size_descriptor(char.clit_size_cm, include_cm_ref=False)
                clit_phrase = f"and {clit_txt} clitoris"
                if include_refs:
                    clit_phrase += f" (ref: {char.clit_size_cm} cm)"
                v_bits.append(clit_phrase)
            if char.vagina_pierced:
                v_bits.append("(pierced)")
            parts.append(" ".join(v_bits))

    return parts


def analyze_missing_clothing_slots(char: CharacterRecord) -> Tuple[List[str], str]:
    """Identify key unequipped slots and overall state of undress.

    A displaced garment (e.g., a lifted/pulled-up skirt) is still equipped and NOT
    reported as missing bottoms, preventing prompts from erasing displaced garments.
    When the character has non-morphed (human) legs and neither footwear nor socks
    equipped (including when nude), explicitly reports barefoot human feet.
    """
    has_morphed_legs = _is_anthro_body_part(char.leg_type)
    if not char.equipped_clothing:
        missing_nude = ["nude (no clothes equipped)"]
        if not has_morphed_legs:
            missing_nude.append("barefoot (human feet, no footwear or socks equipped)")
        return missing_nude, "nude"

    equipped_slots = {(item.slot or "").strip().upper() for item in char.equipped_clothing}
    equipped_names = " ".join(item.display_name.lower() for item in char.equipped_clothing)
    has_full_body = any(kw in equipped_names for kw in _FULL_BODY_KEYWORDS)
    has_lower_garment = any(kw in equipped_names for kw in _LOWER_COVERAGE_KEYWORDS)

    missing: List[str] = []
    has_top = bool(equipped_slots & {"TORSO_UNDER", "TORSO_OVER"}) or has_full_body
    has_bottom = ("LEG" in equipped_slots) or has_lower_garment
    has_underwear = ("GROIN" in equipped_slots) or any(
        kw in equipped_names for kw in ("swimsuit", "bodysuit", "catsuit", "leotard")
    )
    has_bra = ("CHEST" in equipped_slots) or has_full_body
    has_foot = "FOOT" in equipped_slots
    has_sock = "SOCK" in equipped_slots

    if not has_top:
        missing.append("no top/shirt covering torso")
    if not has_bottom:
        missing.append("no pants/bottoms covering groin")
    if char.breast_size > 0 and not has_bra and not has_top:
        missing.append("bare-chested (no bra/chest covering)")
    if not has_underwear:
        missing.append("no underwear covering groin")
    if not has_foot and not has_sock and not has_morphed_legs:
        missing.append("barefoot (human feet, no footwear or socks equipped)")
    elif not has_foot and has_sock:
        missing.append("wearing socks only (no shoes equipped)")

    if not has_top and not has_bottom:
        state = "mostly nude / minimal attire"
    elif not has_top or not has_bottom:
        state = "partially clothed"
    else:
        state = "clothed"

    return missing, state


def _build_direct_missing_tags(char: CharacterRecord, subject_tag: str) -> List[str]:
    """Return concise, image-gen-friendly tags for genuinely unequipped slots (Direct Tags/Mixed)."""
    has_morphed_legs = _is_anthro_body_part(char.leg_type)
    if not char.equipped_clothing:
        return ["barefoot"] if not has_morphed_legs else []
    equipped_slots = {(item.slot or "").strip().upper() for item in char.equipped_clothing}
    equipped_names = " ".join(item.display_name.lower() for item in char.equipped_clothing)
    has_full_body = any(kw in equipped_names for kw in _FULL_BODY_KEYWORDS)
    has_lower_garment = any(kw in equipped_names for kw in _LOWER_COVERAGE_KEYWORDS)

    has_top = bool(equipped_slots & {"TORSO_UNDER", "TORSO_OVER"}) or has_full_body
    has_bottom = ("LEG" in equipped_slots) or has_lower_garment
    has_underwear = ("GROIN" in equipped_slots) or any(
        kw in equipped_names for kw in ("swimsuit", "bodysuit", "catsuit", "leotard")
    )
    has_bra = ("CHEST" in equipped_slots) or has_full_body
    has_foot = "FOOT" in equipped_slots
    has_sock = "SOCK" in equipped_slots

    tags: List[str] = []
    if not has_top and not has_bra:
        tags.append("shirtless" if (subject_tag == "1boy" and char.breast_size <= 0) else "topless")
    if not has_bottom:
        tags.append("bottomless" if not has_underwear else "no pants")
    if not has_foot and not has_sock and not has_morphed_legs:
        tags.append("barefoot")
    return tags


def _display_age_info(char: CharacterRecord) -> Tuple[Optional[int], str]:
    age_val = char.apparent_age if char.apparent_age is not None else char.age
    if age_val is None:
        return None, ""
    return age_val, age_category_descriptor(age_val)


def extract_prompt_sections(
    char: CharacterRecord,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
    include_exposed_genitals: bool = False,
    include_equipped_weapons: bool = False,
    race_prompts: Optional[List[RacePromptEntry]] = None,
    race_prompts_enabled: bool = True,
    race_prompt_mode: str = "llm",
) -> CharacterPromptSections:
    """Extract ordered visual attributes from a CharacterRecord."""
    sections = CharacterPromptSections()

    # --- 1. Core Identity (subject, trap/distinct gender, age, race, race snippets, material/colour) ---
    gender_key = (char.gender_identity or "").strip().upper()
    gender = format_gender_identity(char.gender_identity, char.femininity)
    species = format_subspecies(char.subspecies)
    subject_tag = subject_tag_for_gender(char.gender_identity, char.femininity)

    sections.core_identity.append(subject_tag)
    if gender_key in TRAP_GENDERS:
        sections.core_identity.append("otoko no ko")
    elif gender and gender not in {"female", "male"}:
        # Keep distinct identities (futanari, trans woman, etc.) without 'feminine female' / 'masculine female'.
        sections.core_identity.append(gender)

    age_val, _age_cat = _display_age_info(char)
    if age_val is not None:
        sections.core_identity.append(f"{age_val} years old")

    sections.core_identity.append(species)
    if race_prompts_enabled and race_prompts:
        for rp in find_matching_race_prompts(char.subspecies, race_prompts, target_mode=race_prompt_mode):
            snippet = rp.prompt_snippet.strip()
            if snippet:
                sections.race_prompt_snippets.append(snippet)

    if char.feral:
        sections.core_identity.append("feral")

    mat_upper = (char.body_material or "FLESH").strip().upper()
    if _is_slime_material(char):
        slime_body = _find_first_covering(
            char,
            ("SLIME_MAIN_SKIN", "SLIME_MAIN_FUR", "SLIME_MAIN_HAIR", "SLIME_MAIN_SCALES", "SLIME_MAIN_FEATHER", "SLIME_MAIN_CHITIN"),
        )
        if slime_body is not None:
            sections.core_identity.append(f"{_slime_covering_phrase(slime_body, noun='slime')} body")
        else:
            sections.core_identity.append("slime body")
    elif mat_upper and mat_upper != "FLESH":
        mat_label = humanize_token(mat_upper)
        mat_cov = _find_first_covering(
            char,
            (
                f"{mat_upper}_MAIN_SKIN",
                f"{mat_upper}_MAIN_FUR",
                f"{mat_upper}_MAIN_SCALES",
                f"{mat_upper}_MAIN_FEATHER",
                f"{mat_upper}_MAIN_CHITIN",
            ),
        )
        if mat_cov is not None:
            mat_col = _covering_colour_phrase(mat_cov, respect_pattern=True)
            sections.core_identity.append(f"{mat_col} {mat_label} body".strip())
        else:
            sections.core_identity.append(f"{mat_label} body")
    else:
        morph_coats = [c for c in _find_morph_coat_coverings(char) if not c.covering_type.startswith("SLIME_")]
        has_anthro_coat_or_muzzle = bool(morph_coats) and (
            _is_anthro_body_part(char.torso_type) or _is_anthro_body_part(char.face_type)
        )
        if has_anthro_coat_or_muzzle:
            sections.core_identity.append("anthro")
            if any(c.covering_type.endswith(("_FUR", "_WOOL")) or c.covering_type == "HORSE_HAIR" for c in morph_coats):
                sections.core_identity.append("furry")

        # Only emit torso skin when torso is NOT covered by a full animal coat (fur/scales/feathers/wool/chitin)
        torso_covered_by_coat = _is_anthro_body_part(char.torso_type) and bool(morph_coats)
        if not torso_covered_by_coat:
            skin = _find_skin_covering(char)
            if skin:
                skin_desc = _format_skin_description(skin)
                if skin_desc:
                    sections.core_identity.append(skin_desc)

        for coat in morph_coats:
            coat_col = _covering_colour_phrase(coat, respect_pattern=True)
            coat_label = _format_coat_label(coat.covering_type)
            if coat_col:
                parts = [coat_col]
                if coat.pattern and coat.pattern.upper() not in {"NONE", "FLUID"}:
                    parts.append(humanize_token(coat.pattern))
                parts.append(coat_label)
                sections.core_identity.append(" ".join(parts))

    # --- 2. Head & Face (hair + pattern, eyes + heterochromia, ears, horns, antennae, face/makeup) ---
    hair_len = hair_length_descriptor(char.hair_length_cm)
    hair_style = humanize_token(char.hair_style)
    hair_style_tag = format_hair_style_tag(char.hair_style)
    hair_cov = _find_hair_covering(char)
    if hair_len == "bald":
        sections.head_face.append("bald head")
        sections.head_face_tags.append("bald")
    else:
        is_slime_hair = (
            _is_slime_material(char)
            and hair_cov is not None
            and hair_cov.covering_type.startswith("SLIME_")
        )
        pat_upper = (hair_cov.pattern or "").strip().upper() if hair_cov else ""
        pat_display = format_hair_pattern_display(pat_upper) if hair_cov else ""
        sections.hair_pattern_name = pat_display

        if is_slime_hair and hair_cov is not None:
            hair_c1 = _slime_covering_phrase(hair_cov, noun="slime")
            hair_c2 = (
                humanize_colour(hair_cov.c2)
                if covering_uses_second_colour(pat_upper)
                else ""
            )
        elif hair_cov is not None:
            hair_c1 = humanize_colour(hair_cov.c1)
            hair_c2 = (
                humanize_colour(hair_cov.c2)
                if covering_uses_second_colour(pat_upper)
                else ""
            )
        else:
            hair_c1 = ""
            hair_c2 = ""

        sections.hair_primary_colour = hair_c1
        has_distinct_c2 = bool(hair_c2 and hair_c2 != hair_c1)

        if has_distinct_c2:
            sections.hair_is_multicolored = True
            sections.hair_secondary_colour = hair_c2
            pat_tags = format_hair_pattern_tags(pat_upper, hair_c2)
            pat_nat = format_hair_pattern_natural(pat_upper, hair_c2)
            sections.hair_pattern_tags = pat_tags

            # Natural English / Character Details / LLM summary
            base_bits = [b for b in (hair_len, "multicolored", hair_c1, hair_style, "hair") if b]
            hair_nat = " ".join(base_bits)
            if pat_nat:
                hair_nat += f" with {pat_nat}"
            if pat_display:
                hair_nat += f" (pattern: {pat_display})"
            sections.head_face.append(hair_nat)

            # Direct Tags / Mixed: <length>, <style>, multicolored hair, <c1> hair, <pattern tags>
            if hair_len:
                sections.head_face_tags.append(f"{hair_len} hair")
            if hair_style_tag:
                sections.head_face_tags.append(hair_style_tag)
            sections.head_face_tags.append("multicolored hair")
            if hair_c1:
                sections.head_face_tags.append(f"{hair_c1} hair")
            sections.head_face_tags.extend(pat_tags)
        else:
            # Single-colour hair (pattern == NONE ignores leftover c2!)
            hair_bits = [b for b in (hair_len, hair_c1, hair_style, "hair") if b]
            hair_nat = " ".join(hair_bits)
            if pat_display:
                hair_nat += f" (pattern: {pat_display})"
            sections.head_face.append(hair_nat)

            if hair_len:
                sections.head_face_tags.append(f"{hair_len} hair")
            if hair_style_tag:
                sections.head_face_tags.append(hair_style_tag)
            if hair_c1:
                sections.head_face_tags.append(f"{hair_c1} hair")
            if pat_display:
                sections.head_face_tags.append(f"{pat_display} hair")

    eye_cov = _find_eye_covering(char)
    eye_is_slime = (
        _is_slime_material(char)
        and eye_cov is not None
        and eye_cov.covering_type.startswith("SLIME_")
    )
    if eye_is_slime and eye_cov is not None:
        eye_cols = unique_colours([eye_cov.c1, eye_cov.c2]) if covering_uses_second_colour(eye_cov.pattern) else unique_colours([eye_cov.c1])
        eye_col = f"{_join_colours(eye_cols)} slime".strip()
    elif eye_cov is not None:
        eye_cols = (
            unique_colours([eye_cov.c1, eye_cov.c2])
            if covering_uses_second_colour(eye_cov.pattern)
            else unique_colours([eye_cov.c1])
        )
        eye_col = _join_colours(eye_cols)
    else:
        eye_cols = []
        eye_col = ""

    is_heterochromia = len(eye_cols) >= 2 or (
        eye_cov is not None and (eye_cov.pattern or "").strip().upper() == "EYE_IRISES_HETEROCHROMATIC"
    )
    sections.eyes_are_heterochromatic = is_heterochromia
    sections.eye_colours = eye_cols

    eye_desc = f"{eye_col} eyes" if eye_col else "eyes"
    if is_heterochromia:
        eye_desc += " (heterochromia)"
    pupil_tag = ""
    if char.pupil_shape and char.pupil_shape.upper() not in {"NORMAL", "ROUND"}:
        pupil_tag = f"{humanize_token(char.pupil_shape)} pupils"
        eye_desc += f" with {pupil_tag}"
    if char.eye_pairs > 1:
        eye_desc = f"{char.eye_pairs} pairs of {eye_desc}"
    sections.head_face.append(eye_desc)

    # Direct Tags / Mixed: put 'heterochromia' BEFORE eye colours and separate pupil shape tag
    if is_heterochromia:
        sections.head_face_tags.append("heterochromia")
    eye_tag = f"{eye_col} eyes" if eye_col else "eyes"
    if char.eye_pairs > 1:
        eye_tag = f"{char.eye_pairs} pairs of {eye_tag}"
    sections.head_face_tags.append(eye_tag)
    if pupil_tag:
        sections.head_face_tags.append(pupil_tag)

    head_extras: List[str] = []
    ear_up = (char.ear_type or "").strip().upper()
    if ear_up and ear_up not in {"HUMAN", "NONE"}:
        if ear_up == "DEMON_COMMON":
            head_extras.append("pointed demon ears")
        elif ear_up == "ANGEL":
            head_extras.append("pointed angel ears")
        else:
            ear_name = format_subspecies(char.ear_type).replace("-morph", "")
            ear_col = ""
            if not _is_slime_material(char):
                ear_cov = _find_part_covering(char, char.ear_type, prefer_skin=False)
                if (
                    ear_cov is not None
                    and ear_cov.covering_type not in {"HUMAN", "DEMON_COMMON", "ANGEL"}
                    and not ear_cov.covering_type.endswith("_SKIN")
                ):
                    ear_col = _covering_colour_phrase(ear_cov, respect_pattern=True)
            head_extras.append(f"{ear_col} {ear_name} ears".strip())

    horn_up = (char.horn_type or "").strip().upper()
    if horn_up and horn_up != "NONE":
        h_len = horn_length_descriptor(char.horn_length_cm)
        is_antler = horn_up in {"ANTLERS", "REINDEER_RACK"} or "ANTLER" in horn_up
        h_cov = (
            char.coverings.get("ANTLER") or char.coverings.get("HORN")
            if is_antler
            else char.coverings.get("HORN")
        )
        h_col = _covering_colour_phrase(h_cov, respect_pattern=True) if h_cov else ""
        if horn_up == "ANTLERS":
            bits = [b for b in (h_len, h_col, "antlers") if b]
        elif horn_up == "REINDEER_RACK":
            bits = [b for b in (h_len, h_col, "reindeer antlers") if b]
        else:
            h_name = humanize_token(char.horn_type)
            noun = "antlers" if is_antler else "horns"
            if h_name.endswith(noun):
                bits = [b for b in (h_len, h_col, h_name) if b]
            else:
                bits = [b for b in (h_len, h_col, h_name, noun) if b]
        head_extras.append(" ".join(bits))

    if char.antenna_type and char.antenna_type.upper() != "NONE":
        a_name = humanize_token(char.antenna_type)
        head_extras.append(f"{a_name} antennae")

    face_up = (char.face_type or "").strip().upper()
    if face_up and face_up not in {"HUMAN", "NONE", "DEMON_COMMON", "ANGEL"}:
        face_species = format_subspecies(char.face_type)
        if _is_anthro_body_part(char.face_type):
            head_extras.append(f"anthropomorphic {face_species} face/muzzle")
        else:
            head_extras.append(f"{face_species} face")

    f_hair = facial_hair_descriptor(char.facial_hair)
    if f_hair:
        head_extras.append(f_hair)

    if char.lip_size >= 2:
        head_extras.append(lip_size_descriptor(char.lip_size))

    lipstick = char.coverings.get("MAKEUP_LIPSTICK")
    if lipstick and humanize_colour(lipstick.c1):
        head_extras.append(f"{humanize_colour(lipstick.c1)} lipstick")
    eyeliner = char.coverings.get("MAKEUP_EYE_LINER")
    if eyeliner and humanize_colour(eyeliner.c1):
        head_extras.append(f"{humanize_colour(eyeliner.c1)} eyeliner")
    eyeshadow = char.coverings.get("MAKEUP_EYE_SHADOW")
    if eyeshadow and humanize_colour(eyeshadow.c1):
        head_extras.append(f"{humanize_colour(eyeshadow.c1)} eyeshadow")

    sections.head_face.extend(head_extras)
    sections.head_face_tags.extend(head_extras)

    # --- 3. Body & Build (relative stature, frame, muscle, bust, hips, ass, tail, wings) ---
    # Keep direct prompt free of raw cm & cup letters; include them as ref-only in body_build_llm.
    h_prompt = height_descriptor(char.height_cm, include_cm=False)
    h_llm = height_descriptor(char.height_cm, include_cm=True)
    sections.body_build.append(h_prompt)
    sections.body_build_llm.append(h_llm)

    b_size = body_size_descriptor(char.body_size)
    m_desc = muscle_descriptor(char.muscle)
    sections.body_build.extend([b_size, m_desc])
    sections.body_build_llm.extend([b_size, m_desc])

    is_doll_body = any(k in gender_key for k in _DOLL_GENDER_KEYWORDS) or _is_doll_or_genitalless(char)
    stomach_exposed = _is_stomach_exposed(char, clothing_mode=clothing_mode, custom_clothes=custom_clothes)
    sections.stomach_exposed = stomach_exposed

    if char.breast_size > 0:
        bust_prompt = bust_size_descriptor(char.breast_size, include_cup_ref=False)
        bust_llm = bust_size_descriptor(char.breast_size, include_cup_ref=True)
        if char.breast_rows > 1:
            bust_prompt = f"{bust_prompt} ({char.breast_rows} rows)"
            bust_llm = f"{bust_llm} ({char.breast_rows} rows)"
        sections.body_build.append(bust_prompt)
        sections.body_build_llm.append(bust_llm)
    elif is_doll_body and stomach_exposed:
        sections.body_build.append("flat smooth chest, no breasts, nippleless")
        sections.body_build_llm.append("flat smooth chest, no breasts, nippleless (doll-like chest)")
    elif subject_tag == "1boy":
        sections.body_build.append("flat male chest")
        sections.body_build_llm.append("flat male chest")
    else:
        sections.body_build.append("flat chest")
        sections.body_build_llm.append("flat chest")

    hip_prompt = format_hip_description(char.hip_size, include_ref=False)
    hip_llm = format_hip_description(char.hip_size, include_ref=True)
    ass_txt = f"{ass_size_descriptor(char.ass_size)} ass"
    sections.body_build.extend([hip_prompt, ass_txt])
    sections.body_build_llm.extend([hip_llm, ass_txt])

    extra_anatomy: List[str] = []
    # Transformed non-human animal limbs, multi-arm rows, & foot structure
    arm_count_prefix = f"{char.arm_rows * 2} " if char.arm_rows > 1 else ""
    if _is_anthro_body_part(char.arm_type):
        arm_species = format_subspecies(char.arm_type).replace("-morph", "")
        arm_col = ""
        if not _is_slime_material(char):
            arm_cov = _find_part_covering(char, char.arm_type, prefer_skin=False)
            if (
                arm_cov is not None
                and arm_cov.covering_type not in {"HUMAN", "DEMON_COMMON", "ANGEL"}
                and not arm_cov.covering_type.endswith("_SKIN")
            ):
                arm_col = _covering_colour_phrase(arm_cov, respect_pattern=True)
        extra_anatomy.append(f"{arm_count_prefix}{arm_col} {arm_species} arms".replace("  ", " ").strip())
    elif char.arm_rows > 1:
        extra_anatomy.append(f"{char.arm_rows * 2} arms")

    if _is_anthro_body_part(char.leg_type):
        leg_up = (char.leg_type or "").strip().upper()
        leg_species_map = {
            "DEMON_HOOFED": "demon",
            "DEMON_HORSE_HOOFED": "demon horse",
            "DEMON_SNAKE": "demon snake",
            "DEMON_SPIDER": "demon spider",
            "DEMON_OCTOPUS": "demon octopus",
            "DEMON_FISH": "demon fish",
        }
        leg_species = leg_species_map.get(leg_up) or format_subspecies(char.leg_type).replace("-morph", "")
        leg_col = ""
        if not _is_slime_material(char):
            leg_cov = _find_part_covering(char, char.leg_type, prefer_skin=False)
            if (
                leg_cov is not None
                and leg_cov.covering_type not in {"HUMAN", "DEMON_COMMON", "ANGEL"}
                and not leg_cov.covering_type.endswith("_SKIN")
            ):
                leg_col = _covering_colour_phrase(leg_cov, respect_pattern=True)
        foot_prefix = ""
        fs_upper = (char.foot_structure or "").strip().upper()
        if fs_upper == "DIGITIGRADE":
            foot_prefix = "digitigrade"
        elif fs_upper == "UNGULIGRADE":
            foot_prefix = "hooved"
        elif fs_upper and fs_upper not in {"PLANTIGRADE", "NONE"}:
            foot_prefix = humanize_token(fs_upper)
        leg_bits = [b for b in (foot_prefix, leg_col, leg_species, "legs") if b]
        extra_anatomy.append(" ".join(leg_bits))

    if char.tail_type and char.tail_type.upper() != "NONE":
        tail_up = (char.tail_type or "").strip().upper()
        tail_species_map = {
            "DEMON_COMMON": "spaded demon",
            "DEMON_HAIR_TIP": "hair-tipped demon",
            "DEMON_TAPERED": "tapered demon",
            "DEMON_HORSE": "demon horse",
        }
        tail_species = tail_species_map.get(tail_up) or format_subspecies(char.tail_type).replace("-morph", "")
        tail_col = ""
        if not _is_slime_material(char):
            tail_prefixes = _extract_part_race_prefixes(char.tail_type)
            prefer_skin = any(p in _SKIN_TAIL_RACES for p in tail_prefixes)
            tail_cov = _find_part_covering(char, char.tail_type, prefer_skin=prefer_skin)
            if tail_cov is not None:
                tail_col = _covering_colour_phrase(tail_cov, respect_pattern=True)
        tail_direct = format_tail_description(
            tail_species=tail_species,
            tail_count=char.tail_count,
            tail_colour=tail_col,
            tail_length_ratio=char.tail_length,
            tail_girth=char.tail_girth,
            height_cm=char.height_cm,
            include_refs=False,
        )
        tail_llm = format_tail_description(
            tail_species=tail_species,
            tail_count=char.tail_count,
            tail_colour=tail_col,
            tail_length_ratio=char.tail_length,
            tail_girth=char.tail_girth,
            height_cm=char.height_cm,
            include_refs=True,
        )
        sections.body_build.append(tail_direct)
        sections.body_build_llm.append(tail_llm)

    if char.wing_type and char.wing_type.upper() != "NONE":
        w_up = (char.wing_type or "").strip().upper()
        w_size = wing_size_descriptor(char.wing_size)
        wing_name_map = {
            "DEMON_COMMON": "leathery demon",
            "DEMON_FEATHERED": "feathered demon",
            "ANGEL": "feathered angel",
            "LEATHERY": "leathery",
            "FEATHERED": "feathered",
            "INSECT": "insect",
        }
        w_name = wing_name_map.get(w_up) or format_subspecies(char.wing_type).replace("-morph", "")
        w_col = ""
        if not _is_slime_material(char):
            w_cov = _find_part_covering(char, char.wing_type, prefer_skin=False)
            if w_cov is not None:
                w_col = _covering_colour_phrase(w_cov, respect_pattern=True)
        w_bits = [b for b in (w_size, w_col, w_name, "wings") if b]
        extra_anatomy.append(" ".join(w_bits))

    if char.tentacle_type and char.tentacle_type.upper() != "NONE":
        extra_anatomy.append(f"{humanize_token(char.tentacle_type)} tentacles")

    if char.leg_config and char.leg_config.upper() not in {"BIPEDAL", "NONE"}:
        extra_anatomy.append(f"{humanize_token(char.leg_config)} lower body")

    sections.body_build.extend(extra_anatomy)
    sections.body_build_llm.extend(extra_anatomy)
    sections.body_build_tags.extend(sections.body_build)

    # --- 4. Clothing (STRICT Equipped vs Custom separation; weapons omitted) ---
    if clothing_mode == "custom":
        sections.is_custom_clothes = True
        custom_clean = (custom_clothes or "").strip()
        if custom_clean:
            sections.clothing.append(custom_clean)
            sections.clothing_tags.append(custom_clean)
            sections.clothing_slotted.append(custom_clean)
            # For human-legged characters in custom attire without mentioned footwear/socks/full outfit, note barefoot
            if not _is_anthro_body_part(char.leg_type) and not any(
                kw in custom_clean.lower() for kw in _CUSTOM_FOOTWEAR_OR_FULL_OUTFIT_KEYWORDS
            ):
                sections.direct_missing_tags.append("barefoot")
        else:
            sections.clothing.append("unclothed / simple portrait attire")
            sections.clothing_tags.append("unclothed / simple portrait attire")
            sections.clothing_slotted.append("unclothed / simple portrait attire")
            if not _is_anthro_body_part(char.leg_type):
                sections.direct_missing_tags.append("barefoot")
    else:
        sections.is_custom_clothes = False
        cloth_vis = analyze_clothing_visibility(char)
        equipped_visible = [
            _format_single_clothing_item(item, include_slots=False, comma_free_colours=False)
            for item in cloth_vis.visible_items
        ]
        equipped_visible_tags = [
            _format_single_clothing_item(item, include_slots=False, comma_free_colours=True)
            for item in cloth_vis.visible_items
        ]
        equipped_visible_slotted = [
            _format_single_clothing_item(
                item,
                include_slots=True,
                revealed_under=cloth_vis.revealed_by_displacement.get(id(item)),
                comma_free_colours=False,
            )
            for item in cloth_vis.visible_items
        ]
        covered_slotted = [
            f"{_format_single_clothing_item(item, include_slots=True)} (covered by {', '.join(coverers)})"
            for item, coverers in cloth_vis.covered_items
        ]
        missing, undress_state = analyze_missing_clothing_slots(char)
        sections.missing_slots = missing
        sections.direct_missing_tags = _build_direct_missing_tags(char, subject_tag)
        sections.undress_state = undress_state
        sections.covered_clothing_slotted = covered_slotted
        if equipped_visible:
            sections.clothing.extend(equipped_visible)
            sections.clothing_tags.extend(equipped_visible_tags)
            sections.clothing_slotted.extend(equipped_visible_slotted)
        elif char.equipped_clothing:
            # All items are covered (e.g., via extraBlockedParts)
            sections.clothing.append("concealed clothing")
            sections.clothing_tags.append("concealed clothing")
            sections.clothing_slotted.append("concealed clothing")
        else:
            sections.clothing.append("nude, no clothes equipped")
            sections.clothing_tags.append("nude")
            sections.clothing_slotted.append("nude (no clothes equipped)")

    if stomach_exposed:
        for tag in ("bare stomach", "navel"):
            if tag not in sections.direct_missing_tags:
                sections.direct_missing_tags.append(tag)

    # --- 5. Optional Exposed Genitals (or Doll smooth-crotch when uncovered) ---
    if include_exposed_genitals:
        vis = check_genital_visibility(
            char,
            clothing_mode=clothing_mode,
            custom_clothes=custom_clothes,
        )
        gen_prompt = format_genital_descriptions(char, vis, include_refs=False, tag_mode=False)
        gen_tags = format_genital_descriptions(char, vis, include_refs=False, tag_mode=True)
        gen_llm = format_genital_descriptions(char, vis, include_refs=True, tag_mode=False)
        sections.exposed_genitals.extend(gen_prompt)
        sections.exposed_genitals_tags.extend(gen_tags)
        sections.exposed_genitals_llm.extend(gen_llm)
        sections.is_smooth_doll_groin = _is_doll_or_genitalless(char) and vis.groin_exposed
        sections.body_build.extend(gen_prompt)
        sections.body_build_tags.extend(gen_tags)
        sections.body_build_llm.extend(gen_llm)

    # --- 6. Optional Equipped Weapons ---
    if include_equipped_weapons and char.equipped_weapons:
        sections.equipped_weapons.extend(w.strip() for w in char.equipped_weapons if w.strip())

    return sections


def apply_quality_placement(body_prompt: str, quality_style: str, placement: str = "prefix") -> str:
    """Attach Quality & Art Style as prefix or postfix (no-op if blank or already present at that edge).

    Checks whether the entire ``quality_style`` block is already present at the configured
    side (prefix or postfix, tolerant of duplicate commas / spacing) so LLM rewrites that
    already echoed the quality block do not receive a duplicated copy.
    """
    body = body_prompt.strip().strip(",").strip()
    qa = (quality_style or "").strip().strip(",").strip()
    if not qa:
        return body
    if not body:
        return qa
    side = "postfix" if (placement or "prefix").strip().lower() == "postfix" else "prefix"
    if has_quality_block_at_edge(body, qa, side):
        return body
    if side == "postfix":
        return f"{body}, {qa}"
    return f"{qa}, {body}"


def build_direct_prompt(
    char: CharacterRecord,
    style: StylePreset,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
    quality_style: str = "",
    quality_placement: str = "prefix",
    extra_notes: str = "",
    include_exposed_genitals: bool = False,
    include_equipped_weapons: bool = False,
    race_prompts: Optional[List[RacePromptEntry]] = None,
    race_prompts_enabled: bool = True,
) -> str:
    """Build a deterministic character prompt directly in code (Local LLM OFF)."""
    sec = extract_prompt_sections(
        char,
        clothing_mode=clothing_mode,
        custom_clothes=custom_clothes,
        include_exposed_genitals=include_exposed_genitals,
        include_equipped_weapons=include_equipped_weapons,
        race_prompts=race_prompts,
        race_prompts_enabled=race_prompts_enabled,
        race_prompt_mode="direct",
    )
    extra = (extra_notes or "").strip()

    missing_cues = [
        m for m in sec.missing_slots
        if m != "nude (no clothes equipped)" and "no underwear equipped" not in m
    ]

    if style.mode == "tags":
        tags: List[str] = []
        tags.extend(t.lower() for t in sec.core_identity if t)
        tags.extend(r.lower() for r in sec.race_prompt_snippets if r)
        tags.extend(t.lower() for t in (sec.head_face_tags or sec.head_face) if t)
        tags.extend(t.lower() for t in (sec.body_build_tags or sec.body_build) if t)
        if sec.is_custom_clothes:
            tags.extend(p.strip().lower() for p in sec.clothing_tags if p.strip())
            tags.extend(m.lower() for m in sec.direct_missing_tags if m)
        else:
            tags.extend(c.lower() for c in (sec.clothing_tags or sec.clothing) if c)
            tags.extend(m.lower() for m in sec.direct_missing_tags if m)
        if sec.equipped_weapons:
            tags.extend(f"holding {w.lower()}" for w in sec.equipped_weapons)
        if extra:
            tags.append(extra.lower())
        body = ", ".join(_dedupe_preserve(tags))

    elif style.mode == "mixed":
        tag_part = _dedupe_preserve(
            sec.core_identity + sec.race_prompt_snippets + (sec.head_face_tags or sec.head_face)
        )
        build_phrase = ", ".join(sec.body_build_tags or sec.body_build)
        cloth_list = sec.clothing_tags or sec.clothing
        if sec.is_custom_clothes:
            cloth_phrase = f"wearing {', '.join(cloth_list)}"
            if sec.direct_missing_tags:
                cloth_phrase += f", {', '.join(sec.direct_missing_tags)}"
        elif sec.undress_state == "nude":
            cloth_phrase = "nude, barefoot, no clothes equipped" if "barefoot" in sec.direct_missing_tags else "nude, no clothes equipped"
        else:
            cloth_phrase = f"wearing {', '.join(cloth_list)}"
            if sec.direct_missing_tags:
                cloth_phrase += f", {', '.join(sec.direct_missing_tags)}"
        parts = [", ".join(tag_part), build_phrase, cloth_phrase]
        if sec.equipped_weapons:
            parts.append(f"holding {', '.join(sec.equipped_weapons)}")
        if extra:
            parts.append(extra)
        body = ", ".join(p for p in parts if p)

    else:
        identity_items = [x for x in sec.core_identity if x not in {"1girl", "1boy", "1other"}]
        identity_items.extend(sec.race_prompt_snippets)
        s1 = f"A character portrait of a {', '.join(identity_items)}."
        s2 = f"Head and face: {', '.join(sec.head_face)}." if sec.head_face else ""
        s3 = f"Build and anatomy: {', '.join(sec.body_build)}." if sec.body_build else ""
        if sec.is_custom_clothes:
            s4 = f"Wearing {', '.join(sec.clothing)}."
            if "barefoot" in sec.direct_missing_tags:
                s4 += " Barefoot."
        elif sec.undress_state == "nude":
            s4 = "Nude, barefoot, not wearing any clothing." if "barefoot" in sec.direct_missing_tags else "Nude, not wearing any clothing."
        else:
            s4 = f"Wearing {', '.join(sec.clothing)}."
            if missing_cues:
                s4 += f" ({', '.join(missing_cues)}.)"
        s5 = f"Holding {', '.join(sec.equipped_weapons)}." if sec.equipped_weapons else ""
        sentences = [s for s in (s1, s2, s3, s4, s5, extra) if s]
        body = " ".join(sentences)

    return apply_quality_placement(body, quality_style, quality_placement)


def build_llm_messages(
    char: CharacterRecord,
    base_prompt: str,
    style: StylePreset,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
    quality_style: str = "",
    extra_notes: str = "",
    include_exposed_genitals: bool = False,
    include_equipped_weapons: bool = False,
    race_prompts: Optional[List[RacePromptEntry]] = None,
    race_prompts_enabled: bool = True,
) -> Tuple[str, str]:
    """Compose (system_prompt, user_message) for Local LLM refinement."""
    sec = extract_prompt_sections(
        char,
        clothing_mode=clothing_mode,
        custom_clothes=custom_clothes,
        include_exposed_genitals=include_exposed_genitals,
        include_equipped_weapons=include_equipped_weapons,
        race_prompts=race_prompts,
        race_prompts_enabled=race_prompts_enabled,
        race_prompt_mode="llm",
    )

    system_parts = [base_prompt.strip()]
    if style.llm_instruction.strip():
        system_parts.append(f"\n[Prompt Style: {style.name}]\n{style.llm_instruction.strip()}")

    if not (quality_style or "").strip():
        system_parts.append(EMPTY_QUALITY_FALLBACK_INSTRUCTION)
    else:
        system_parts.append(
            "\n[Quality/Style Reminder]: The user will add Quality & Art Style tags separately. "
            "Output ONLY the character prompt without quality or art-style tags."
        )

    system_prompt = "\n".join(system_parts).strip()

    cloth_label = (
        "Clothing (CUSTOM — ignore any game outfit)"
        if sec.is_custom_clothes
        else f"Clothing (Equipped — state: {sec.undress_state})"
    )
    fem_desc = femininity_descriptor(char.femininity)
    gender = format_gender_identity(char.gender_identity, char.femininity)
    user_lines = [
        "Character Visual Data (in strict priority order):",
        f"1. Core Identity: {'; '.join(sec.core_identity)}",
        f"   (Gender/Presentation Context — for framing only, do NOT output phrases like 'feminine female', 'masculine female', or 'feminine male' verbatim: {fem_desc} presentation, identity={gender}, femininity={char.femininity})",
    ]
    if sec.race_prompt_snippets:
        user_lines.append(
            f"   Race Prompt Guide(s) (LLM extra guide — integrate faithfully): {'; '.join(sec.race_prompt_snippets)}"
        )
    user_lines.append(f"2. Head & Face: {'; '.join(sec.head_face)}")
    if sec.hair_is_multicolored:
        pat_hint = ", ".join(sec.hair_pattern_tags) if sec.hair_pattern_tags else sec.hair_pattern_name
        user_lines.append(
            f"   (Multicolored Hair: include 'multicolored hair', base '{sec.hair_primary_colour} hair', "
            f"and pattern styling '{pat_hint}' so the dominant colour does not take over.)"
        )
    if sec.eyes_are_heterochromatic:
        user_lines.append(
            "   (Heterochromia: character has two eye colours — include 'heterochromia' alongside the eye colours.)"
        )
    user_lines.extend([
        f"3. Body & Build: {'; '.join(sec.body_build_llm or sec.body_build)}",
        "   (Reference only: any '(ref: ... cm)' height/length, '(ref: ...-cup)' bust, or '(ref: girly/womanly/manly hips)' labels are ONLY to help judge exact size/proportion — do NOT include raw cm numbers, cup sizes, or the phrases 'girly hips', 'womanly hips', or 'manly hips' verbatim in the final prompt. Standard width hip descriptors such as 'narrow hips', 'wide hips', 'very wide hips', etc. may be used directly.)",
        f"4. {cloth_label}: {'; '.join(sec.clothing_slotted)}",
    ])
    if not sec.is_custom_clothes and sec.covered_clothing_slotted:
        user_lines.append(
            "   Covered / Concealed Underlayers (reference only — hidden beneath outer garments; "
            "do NOT include in the final prompt unless displaced/open/visible): "
            f"{'; '.join(sec.covered_clothing_slotted)}"
        )
    if sec.equipped_weapons:
        user_lines.append(
            f"   Equipped Weapons (include holding/equipped): {'; '.join(sec.equipped_weapons)}"
        )
    if not include_exposed_genitals:
        user_lines.append("   Genital Inclusion: OFF (do NOT describe genitals).")
    elif not sec.exposed_genitals_llm:
        user_lines.append("   Genital Visibility: covered / not exposed (do NOT describe genitals).")
    elif sec.is_smooth_doll_groin:
        user_lines.append(
            "   Genital Visibility: UNCOVERED DOLL/GENITALLESS — this character has NO genitals. "
            "Explicitly describe a smooth, featureless crotch with no genitals (e.g., 'smooth crotch, featureless crotch, no genitals, ken doll anatomy') "
            "so the image generator does not invent genitalia."
        )
    else:
        gen_tag_hint = ", ".join(sec.exposed_genitals_tags) if sec.exposed_genitals_tags else ", ".join(sec.exposed_genitals)
        user_lines.append(
            "   Genital Visibility: UNCOVERED — include ONLY if visible in portrait framing. "
            "Do NOT compress genitals into just 'exposed penis' or 'exposed vagina'; separate the base organ, "
            f"exact size, and any non-human anatomy cleanly (e.g., {gen_tag_hint})."
        )
    if sec.stomach_exposed:
        user_lines.append(
            "   Exposed Torso / Stomach Rule: the character's stomach/midriff is uncovered — "
            "explicitly include 'bare stomach' and 'navel' (or describe the bare midriff/belly) in the prompt."
        )
    if not sec.is_custom_clothes and sec.missing_slots:
        user_lines.append(
            f"   Empty/Missing Slots (do NOT invent clothes for these): {'; '.join(sec.missing_slots)}"
        )
    if sec.is_custom_clothes and not _is_anthro_body_part(char.leg_type):
        user_lines.append(
            "   Human Feet / Barefoot Rule: this character has human (non-morphed) legs and feet — "
            "if no footwear, shoes, or socks are mentioned in (or implied as part of) the custom outfit above, "
            "assume they are barefoot and include 'barefoot' in the prompt."
        )
    elif not sec.is_custom_clothes and not _is_anthro_body_part(char.leg_type) and "barefoot" in sec.direct_missing_tags:
        user_lines.append(
            "   Human Feet / Barefoot Rule: this character has human (non-morphed) legs and feet with no footwear "
            "or socks equipped — include 'barefoot' in the prompt so human feet are preserved."
        )
    if char.personality_traits:
        user_lines.append(
            f"Expression/Vibe cues (optional): {', '.join(humanize_token(t) for t in char.personality_traits)}"
        )
    if extra_notes.strip():
        user_lines.append(f"Extra user notes: {extra_notes.strip()}")
    user_lines.append("\nOutput ONLY the final prompt text:")

    return system_prompt, "\n".join(user_lines)


def build_llm_variant_rewrite_messages(
    char: CharacterRecord,
    reference_prompt: str,
    variant_target: str,
    base_prompt: str,
    style: StylePreset,
    clothing_mode: str = "equipped",
    custom_clothes: str = "",
    quality_style: str = "",
    extra_notes: str = "",
    include_exposed_genitals: bool = False,
    include_equipped_weapons: bool = False,
    race_prompts: Optional[List[RacePromptEntry]] = None,
    race_prompts_enabled: bool = True,
) -> Tuple[str, str]:
    """Compose (system_prompt, user_prompt) to rewrite an existing portrait prompt into a naked or clothed variant.

    Preserves the pose, framing, expression, lighting, background, and overall prompt
    structure from ``reference_prompt`` so generating with the same seed keeps visual
    continuity while swapping only the clothing / nudity state.
    """
    target = (variant_target or "naked").strip().lower()
    cleaned_ref = strip_quality_from_prompt(reference_prompt, quality_style)

    if target == "naked":
        target_char = make_naked_character_copy(char)
        sys_prompt, usr_prompt = build_llm_messages(
            char=target_char,
            base_prompt=base_prompt,
            style=style,
            clothing_mode="equipped",
            custom_clothes="",
            quality_style=quality_style,
            extra_notes=extra_notes,
            include_exposed_genitals=True,
            include_equipped_weapons=include_equipped_weapons,
            race_prompts=race_prompts,
            race_prompts_enabled=race_prompts_enabled,
        )
        rewrite_sys = (
            "\n\n[Variant Rewrite Task — NAKED / NUDE VARIANT]:\n"
            "You are rewriting the provided Reference Positive Prompt into a NAKED (nude) variant of the SAME character "
            "intended to be rendered with the SAME seed.\n"
            "- Keep the EXACT same pose, camera framing, expression, lighting, background, tag ordering, and overall "
            "structure from the Reference Positive Prompt so the image changes as little as possible aside from removing clothes.\n"
            "- Remove ALL clothing, underwear, footwear, socks, and wearable accessories (keep permanent body features "
            "like ears, horns, wings, tail, hair, eyes, and skin/fur/slime).\n"
            "- Add the character's nude state ('naked'), uncovered torso/body parts ('bare stomach', 'navel', and "
            "'barefoot' if human/non-morphed feet), and the exact uncovered genital details (or smooth featureless doll "
            "crotch/chest anatomy if genitalless) from the Character Visual Data below."
        )
    else:
        sys_prompt, usr_prompt = build_llm_messages(
            char=char,
            base_prompt=base_prompt,
            style=style,
            clothing_mode=clothing_mode,
            custom_clothes=custom_clothes,
            quality_style=quality_style,
            extra_notes=extra_notes,
            include_exposed_genitals=include_exposed_genitals,
            include_equipped_weapons=include_equipped_weapons,
            race_prompts=race_prompts,
            race_prompts_enabled=race_prompts_enabled,
        )
        rewrite_sys = (
            "\n\n[Variant Rewrite Task — CLOTHED VARIANT]:\n"
            "You are rewriting the provided Reference Positive Prompt (currently a naked portrait) into a CLOTHED "
            "variant of the SAME character intended to be rendered with the SAME seed.\n"
            "- Keep the EXACT same pose, camera framing, expression, lighting, background, tag ordering, and overall "
            "structure from the Reference Positive Prompt so the image changes as little as possible aside from adding clothes.\n"
            "- Remove 'naked', 'nude', covered genital / smooth-crotch tags, and any 'barefoot' or 'bare stomach'/'navel' "
            "tags that are now covered by the outfit.\n"
            "- Dress the character strictly in the visible clothing/outfit specified in the Character Visual Data below "
            "(omitting concealed underlayers unless displaced/open/visible)."
        )

    if (quality_style or "").strip():
        rewrite_sys += (
            "\n- Do NOT include or repeat quality/art-style tags from the Reference Positive Prompt — "
            "the application attaches the user's Quality & Art Style automatically."
        )

    full_sys = sys_prompt + rewrite_sys
    ref_block = (
        f"Reference Positive Prompt (preserve pose, framing, lighting, background, and structure):\n"
        f"{cleaned_ref or '(none provided)'}\n\n"
    )
    full_usr = ref_block + usr_prompt
    return full_sys, full_usr


def build_disambiguation_summary(
    char: CharacterRecord,
    include_equipped_weapons: bool = False,
) -> str:
    """Return a structured plain-text summary for the GUI disambiguation panel."""
    gender = format_gender_identity(char.gender_identity, char.femininity)
    fem = femininity_descriptor(char.femininity)
    species = format_subspecies(char.subspecies)
    sec = extract_prompt_sections(char, clothing_mode="equipped")

    age_val, _age_cat = _display_age_info(char)
    if age_val is not None:
        age_text = f"{age_val}"
        if char.age is not None and char.apparent_age is not None and char.age != char.apparent_age:
            age_text = f"appears {char.apparent_age}, actual {char.age}"
    elif char.year_of_birth is not None:
        age_text = f"born {char.year_of_birth}"
    else:
        age_text = "—"

    lines = [
        f"ID: {char.char_id}  ({char.source_tag})",
        f"Display Name: {char.display_name}",
        f"Known Name: {char.full_known_name or '—'}   |   Generic Name: {char.generic_name or '—'}",
        f"Player Knows Name: {'Yes' if char.player_knows_name else 'No'}   |   Location: {humanize_token(char.world_location) or '—'}",
        f"Race / Subspecies: {species}   |   Gender: {gender} ({fem}, fem={char.femininity})",
        f"Age: {age_text}   |   Height: {char.height_cm} cm ({height_descriptor(char.height_cm)})",
        f"Level: {char.level}   |   History: {humanize_token(char.history) or '—'}",
        "",
        "Appearance Summary:",
        f"  Core / Skin: {', '.join(sec.core_identity) or '—'}  (material: {humanize_token(char.body_material) or 'flesh'})",
        f"  Head/Face: {', '.join(sec.head_face) or '—'}",
        f"  Body/Build: {', '.join(sec.body_build_llm or sec.body_build) or '—'}",
    ]
    if char.personality_traits:
        traits_txt = ", ".join(humanize_token(t) for t in char.personality_traits if humanize_token(t))
        if traits_txt:
            lines.append(f"  Personality / Vibe: {traits_txt}")
    lines.extend([
        "",
        f"Equipped Clothing ({sec.undress_state}):",
    ])
    if char.equipped_clothing:
        cloth_vis = analyze_clothing_visibility(char)
        covered_map = {id(item): coverers for item, coverers in cloth_vis.covered_items}
        for item in char.equipped_clothing:
            cols = _dedupe_colours_for_name(item.display_name, item.colours)
            col_txt = f" ({', '.join(cols)})" if cols else ""
            tags: List[str] = []
            if item.is_displaced:
                disp_txt = format_displacement_list(item.displaced_types)
                if disp_txt:
                    tags.append(disp_txt)
            if id(item) in covered_map:
                tags.append(f"covered by {', '.join(covered_map[id(item)])}")
            elif id(item) in cloth_vis.revealed_by_displacement:
                tags.append(f"visible under {', '.join(cloth_vis.revealed_by_displacement[id(item)])}")
            tag_txt = f" [{' | '.join(tags)}]" if tags else ""
            lines.append(f"  - [{item.slot}] {item.display_name}{col_txt}{tag_txt}")
    else:
        lines.append("  (none — nude)")

    if sec.missing_slots and char.equipped_clothing:
        lines.append(f"  Empty/Missing Slots: {', '.join(sec.missing_slots)}")

    # Genital anatomy & clothing-coverage status for user transparency
    if char.has_penis or char.has_vagina or _is_doll_or_genitalless(char):
        vis = check_genital_visibility(char, clothing_mode="equipped")
        gen_status: List[str] = []
        if _is_doll_or_genitalless(char):
            if vis.groin_exposed:
                gen_status.append("Doll / Genitalless: uncovered (smooth featureless crotch, no genitals)")
            else:
                gen_status.append("Doll / Genitalless: covered by clothing (no genitals)")
        if char.has_penis:
            if vis.penis_exposed:
                p_desc = format_genital_descriptions(
                    char,
                    GenitalVisibility(penis_exposed=True, vagina_exposed=False),
                    include_refs=True,
                )
                gen_status.append(f"Penis: exposed ({', '.join(p_desc)})")
            else:
                gen_status.append(f"Penis: covered by {', '.join(vis.penis_blockers)}")
        if char.has_vagina:
            if vis.vagina_exposed:
                v_desc = format_genital_descriptions(
                    char,
                    GenitalVisibility(penis_exposed=False, vagina_exposed=True),
                    include_refs=True,
                )
                gen_status.append(f"Vagina: exposed ({', '.join(v_desc)})")
            else:
                gen_status.append(f"Vagina: covered by {', '.join(vis.vagina_blockers)}")
        lines.append("\nGenitals (included in prompts only when toggle ON + exposed):")
        for entry in gen_status:
            lines.append(f"  - {entry}")

    if char.equipped_weapons:
        w_note = "included in prompt" if include_equipped_weapons else "omitted from prompt"
        lines.append(f"\nWeapons ({w_note}): {', '.join(char.equipped_weapons)}")

    if char.description:
        desc = char.description.strip()
        if len(desc) > 280:
            desc = desc[:277] + "..."
        lines.append(f"\nBio: {desc}")

    return "\n".join(lines)


def _dedupe_preserve(items: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        clean = item.strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out
