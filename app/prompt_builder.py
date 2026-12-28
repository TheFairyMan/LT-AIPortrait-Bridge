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

from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple

from app.config_store import EMPTY_QUALITY_FALLBACK_INSTRUCTION
from app.lt_enums import (
    TRAP_GENDERS,
    age_category_descriptor,
    ass_size_descriptor,
    body_size_descriptor,
    bust_size_descriptor,
    clitoris_size_descriptor,
    facial_hair_descriptor,
    femininity_descriptor,
    format_displacement_list,
    format_gender_identity,
    format_subspecies,
    hair_length_descriptor,
    height_descriptor,
    hip_size_descriptor,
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
from app.models import BodyCovering, CharacterRecord, RacePromptEntry, StylePreset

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
_FULL_BODY_KEYWORDS = ("dress", "gown", "robe", "jumpsuit", "bodysuit", "catsuit", "onesie", "swimsuit")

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


@dataclass
class GenitalVisibility:
    """Result of clothing-coverage / displacement visibility gating for genitals."""
    penis_exposed: bool = False
    vagina_exposed: bool = False
    penis_blockers: List[str] = field(default_factory=list)
    vagina_blockers: List[str] = field(default_factory=list)
    displaced_notes: List[str] = field(default_factory=list)


@dataclass
class CharacterPromptSections:
    """Extracted visual features organized strictly by priority group."""
    core_identity: List[str] = field(default_factory=list)
    head_face: List[str] = field(default_factory=list)
    body_build: List[str] = field(default_factory=list)
    body_build_llm: List[str] = field(default_factory=list)
    clothing: List[str] = field(default_factory=list)
    clothing_slotted: List[str] = field(default_factory=list)
    missing_slots: List[str] = field(default_factory=list)
    exposed_genitals: List[str] = field(default_factory=list)
    exposed_genitals_llm: List[str] = field(default_factory=list)
    race_prompt_snippets: List[str] = field(default_factory=list)
    equipped_weapons: List[str] = field(default_factory=list)
    undress_state: str = ""
    is_custom_clothes: bool = False


def _join_colours(cols: List[str]) -> str:
    if not cols:
        return ""
    if len(cols) == 1:
        return cols[0]
    if len(cols) == 2:
        return f"{cols[0]} and {cols[1]}"
    return ", ".join(cols[:-1]) + f", and {cols[-1]}"


def _covering_colour_phrase(cov: BodyCovering) -> str:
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
        if key.startswith("BODY_HAIR_") or key.startswith("PUBIC_HAIR_") or key.startswith("SLIME_"):
            continue
        if key.startswith("HAIR_") or key.endswith("_HAIR"):
            return cov
    return None


def _find_eye_covering(char: CharacterRecord) -> BodyCovering | None:
    """Locate eye iris covering reliably for slime, vanilla, AND prefixed/modded types."""
    if _is_slime_material(char):
        slime_eye = _find_first_covering(char, ("SLIME_EYE_IRIS", "SLIME_MAIN_SKIN"))
        if slime_eye is not None:
            return slime_eye

    excluded = {"EYE_PUPILS", "EYE_SCLERA", "SLIME_EYE_PUPIL", "SLIME_EYE_SCLERA"}

    # 1. Exact match against <eye type="..."/>
    eye_type_key = (char.eye_type or "").strip().upper()
    if eye_type_key and eye_type_key in char.coverings and eye_type_key not in excluded:
        return char.coverings[eye_type_key]

    # 2. Match explicit iris pattern
    for key, cov in char.coverings.items():
        if key in excluded:
            continue
        if (cov.pattern or "").strip().upper() == "EYE_IRISES":
            return cov

    # 3. Match explicit EYE modifier (excluding pupils/sclera)
    for key, cov in char.coverings.items():
        if key in excluded:
            continue
        if (cov.modifier or "").strip().upper() == "EYE":
            return cov

    # 4. Prefix / suffix / substring fallback for modded covering IDs
    for key, cov in char.coverings.items():
        if key in excluded:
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


def _find_skin_covering(char: CharacterRecord) -> BodyCovering | None:
    """Resolve active skin covering, preferring race/mod-specific *_SKIN over leftover HUMAN."""
    torso_key = (char.torso_type or "").strip().upper()
    if torso_key in char.coverings and "SKIN" in torso_key:
        return char.coverings[torso_key]

    # Match modded/racial skins like WARWAR_ALRAUNE_SKIN or GURETO_NOMU_SKIN before leftover HUMAN.
    sub_key = (char.subspecies or "").strip().upper()
    sub_match = re.match(r"^([A-Z0-9]+)_([A-Z0-9]+)_SUBSPECIES_", sub_key)
    if sub_match:
        author, race = sub_match.group(1), sub_match.group(2)
        for key, cov in char.coverings.items():
            if key.startswith(f"{author}_{race}_") and key.endswith("_SKIN") and not key.startswith("SLIME_"):
                return cov
        for key, cov in char.coverings.items():
            if f"_{race}_" in key and key.endswith("_SKIN") and not key.startswith("SLIME_"):
                return cov

    # Also match torso author/race prefix (e.g. GURETO_NOMU_TORSO -> GURETO_NOMU_SKIN)
    if torso_key and torso_key not in {"HUMAN", "NONE"}:
        torso_base = re.sub(r"_TORSO.*$", "", torso_key)
        for candidate in (f"{torso_base}_SKIN",):
            if candidate in char.coverings:
                return char.coverings[candidate]

    for key in ("HUMAN", "DEMON_SKIN", "SKIN"):
        if key in char.coverings:
            return char.coverings[key]
    for key, cov in char.coverings.items():
        if (key.endswith("_SKIN") or "_SKIN_" in key) and not key.startswith("SLIME_"):
            return cov
    return None


def _has_full_body_coat(char: CharacterRecord) -> bool:
    """True when the main torso/arms/legs/face are non-human morph parts."""
    main_parts = (char.torso_type, char.arm_type, char.leg_type, char.face_type)
    return any((p or "").upper() not in {"", "HUMAN", "NONE"} for p in main_parts)


def _find_morph_coat_coverings(char: CharacterRecord) -> List[BodyCovering]:
    """Return fur/scale/feather coverings only when actually present on main body or morph parts."""
    if not _has_full_body_coat(char):
        return []
    coat_suffixes = ("_FUR", "_SCALES", "_FEATHERS", "_SLIME", "_CHITIN")
    found: List[BodyCovering] = []
    for key, cov in char.coverings.items():
        if key.startswith("HAIR_") or key.startswith("BODY_HAIR_"):
            continue
        if key.endswith(coat_suffixes):
            found.append(cov)
    return found


def _dedupe_colours_for_name(name: str, raw_colours: List[str]) -> List[str]:
    """Deduplicate colour list and avoid repeating a colour already stated in the garment name."""
    name_lower = name.lower()
    cleaned = unique_colours(raw_colours)
    filtered = [c for c in cleaned if c and c not in name_lower]
    return filtered or cleaned


def format_clothing_items(char: CharacterRecord, include_slots: bool = False) -> List[str]:
    """Return readable colour + item descriptions (with displacement states, no weapons)."""
    lines: List[str] = []
    for item in char.equipped_clothing:
        name = item.display_name
        cols = _dedupe_colours_for_name(name, item.colours)
        col_text = _join_colours(cols)
        desc = f"{col_text} {name}" if col_text else name
        if item.is_displaced:
            disp_txt = format_displacement_list(item.displaced_types)
            if disp_txt:
                desc = f"{desc} ({disp_txt})"
        if include_slots and item.slot:
            lines.append(f"[{item.slot.upper()}] {desc}")
        else:
            lines.append(desc)
    return lines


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
    """Determine whether penis/vagina are uncovered and visible based on clothing & displacement.

    Because exact per-item ``blockedParts`` tables live outside the save XML in
    ``res/clothing/``, coverage is evaluated from equipped slots (PENIS, VAGINA,
    GROIN, LEG, plus lower/full-body torso garments) combined with each garment's
    saved ``<displacedList>``. Any displaced garment is treated as exposing the area
    it otherwise covers; ALL covering layers must be absent or displaced for an organ
    to be considered exposed.
    """
    vis = GenitalVisibility()
    if not char.has_penis and not char.has_vagina:
        return vis

    if clothing_mode == "custom":
        text = (custom_clothes or "").strip().lower()
        explicitly_exposed = bool(text) and any(kw in text for kw in _CUSTOM_EXPOSED_KEYWORDS)
        if not text or explicitly_exposed:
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

    vis.penis_blockers = penis_blockers
    vis.vagina_blockers = vagina_blockers
    vis.displaced_notes = displaced_notes
    vis.penis_exposed = char.has_penis and len(penis_blockers) == 0
    vis.vagina_exposed = char.has_vagina and len(vagina_blockers) == 0
    return vis


def format_genital_descriptions(
    char: CharacterRecord,
    visibility: GenitalVisibility,
    include_refs: bool = False,
) -> List[str]:
    """Format concise, faithful genital descriptions ONLY for exposed organs (single or dual)."""
    parts: List[str] = []

    if char.has_penis and visibility.penis_exposed:
        p_bits: List[str] = []
        len_desc = penis_length_descriptor(char.penis_size_cm, include_cm_ref=include_refs)
        if len_desc:
            p_bits.append(len_desc)
        if char.penis_girth != 3:  # omit redundant default 'averagely-girthed'
            p_bits.append(penis_girth_descriptor(char.penis_girth))
        if char.penis_type and char.penis_type.upper() not in {"HUMAN", "NONE"}:
            species_adj = format_subspecies(char.penis_type).replace("-morph", "")
            p_bits.append(species_adj)
        for mod in char.penis_mods:
            mod_txt = humanize_token(mod)
            if mod_txt and mod_txt not in {"smooth"}:
                p_bits.append(mod_txt)
        p_bits.append("penis")
        if char.penis_pierced:
            p_bits.append("(pierced)")
        parts.append("exposed " + " ".join(p_bits))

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
        v_bits: List[str] = []
        if char.vagina_type and char.vagina_type.upper() not in {"HUMAN", "NONE"}:
            species_adj = format_subspecies(char.vagina_type).replace("-morph", "")
            v_bits.append(species_adj)
        for mod in char.vagina_mods:
            mod_txt = humanize_token(mod)
            if mod_txt and mod_txt not in {"smooth", "muscle control"}:
                v_bits.append(mod_txt)
        v_bits.append("vagina")
        if char.labia_size >= 3:
            v_bits.append(f"with {labia_size_descriptor(char.labia_size)} labia")
        elif char.labia_size == 0 and not char.has_penis:
            v_bits.append("with neat labia")
        if char.clit_size_cm >= 2:
            clit_txt = clitoris_size_descriptor(char.clit_size_cm, include_cm_ref=include_refs)
            v_bits.append(f"and {clit_txt} clitoris")
        if char.vagina_pierced:
            v_bits.append("(pierced)")
        parts.append("exposed " + " ".join(v_bits))

    return parts


def analyze_missing_clothing_slots(char: CharacterRecord) -> Tuple[List[str], str]:
    """Identify key unequipped slots and overall state of undress (respecting displaced items)."""
    if not char.equipped_clothing:
        return ["nude (no clothes equipped)"], "nude"

    active_items = [item for item in char.equipped_clothing if not item.is_displaced]
    slots = {(item.slot or "").strip().upper() for item in active_items}
    names = " ".join(item.display_name.lower() for item in active_items)
    has_full_body = any(kw in names for kw in _FULL_BODY_KEYWORDS)
    has_lower_garment = any(kw in names for kw in _LOWER_COVERAGE_KEYWORDS)

    missing: List[str] = []
    has_top = bool(slots & {"TORSO_UNDER", "TORSO_OVER"}) or has_full_body
    has_bottom = ("LEG" in slots) or has_lower_garment
    has_underwear = ("GROIN" in slots) or any(kw in names for kw in ("swimsuit", "bodysuit", "catsuit", "leotard"))
    has_bra = ("CHEST" in slots) or has_full_body
    has_foot = any((item.slot or "").strip().upper() == "FOOT" for item in char.equipped_clothing)

    if not has_top:
        missing.append("no top/shirt covering torso")
    if not has_bottom:
        missing.append("no pants/bottoms covering groin")
    if char.breast_size > 0 and not has_bra and not has_top:
        missing.append("bare-chested (no bra/chest covering)")
    if not has_underwear:
        missing.append("no underwear covering groin")
    if not has_foot:
        missing.append("barefoot (no footwear equipped)")

    if not has_top and not has_bottom:
        state = "mostly nude / minimal attire"
    elif not has_top or not has_bottom:
        state = "partially clothed"
    else:
        state = "clothed"

    return missing, state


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

    if _is_slime_material(char):
        slime_body = _find_first_covering(
            char,
            ("SLIME_MAIN_SKIN", "SLIME_MAIN_FUR", "SLIME_MAIN_HAIR", "SLIME_MAIN_SCALES", "SLIME_MAIN_FEATHER", "SLIME_MAIN_CHITIN"),
        )
        if slime_body is not None:
            sections.core_identity.append(f"{_slime_covering_phrase(slime_body, noun='slime')} body")
        else:
            sections.core_identity.append("slime body")
    else:
        if char.body_material and char.body_material.upper() != "FLESH":
            sections.core_identity.append(f"{humanize_token(char.body_material)} body")

        skin = _find_skin_covering(char)
        if skin:
            skin_col = humanize_colour(skin.c1)
            if skin_col:
                sections.core_identity.append(f"{skin_col} skin")

        for coat in _find_morph_coat_coverings(char):
            if coat.covering_type.startswith("SLIME_"):
                continue
            coat_col = _covering_colour_phrase(coat)
            coat_label = humanize_token(coat.covering_type)
            if coat_col:
                parts = [coat_col]
                if coat.pattern and coat.pattern.upper() not in {"NONE", "FLUID"}:
                    parts.append(humanize_token(coat.pattern))
                parts.append(coat_label)
                sections.core_identity.append(" ".join(parts))

    # --- 2. Head & Face (hair, eyes, ears, horns, antennae, face/makeup) ---
    hair_len = hair_length_descriptor(char.hair_length_cm)
    hair_style = humanize_token(char.hair_style)
    hair_cov = _find_hair_covering(char)
    if _is_slime_material(char) and hair_cov is not None and hair_cov.covering_type.startswith("SLIME_"):
        hair_col = _slime_covering_phrase(hair_cov, noun="slime")
    else:
        hair_col = _covering_colour_phrase(hair_cov) if hair_cov else ""
    if hair_len == "bald":
        sections.head_face.append("bald head")
    else:
        hair_bits = [b for b in (hair_len, hair_col, hair_style, "hair") if b]
        sections.head_face.append(" ".join(hair_bits))

    eye_cov = _find_eye_covering(char)
    if _is_slime_material(char) and eye_cov is not None and eye_cov.covering_type.startswith("SLIME_"):
        eye_col = f"{_covering_colour_phrase(eye_cov)} slime".strip()
    else:
        eye_col = _covering_colour_phrase(eye_cov) if eye_cov else ""
    eye_desc = f"{eye_col} eyes" if eye_col else "eyes"
    if char.pupil_shape and char.pupil_shape.upper() not in {"NORMAL", "ROUND"}:
        eye_desc += f" with {humanize_token(char.pupil_shape)} pupils"
    if char.eye_pairs > 1:
        eye_desc = f"{char.eye_pairs} pairs of {eye_desc}"
    sections.head_face.append(eye_desc)

    if char.ear_type and char.ear_type.upper() not in {"HUMAN", "NONE"}:
        ear_name = format_subspecies(char.ear_type).replace("-morph", "")
        sections.head_face.append(f"{ear_name} ears")

    if char.horn_type and char.horn_type.upper() != "NONE":
        h_len = horn_length_descriptor(char.horn_length_cm)
        h_cov = char.coverings.get("HORN")
        h_col = _covering_colour_phrase(h_cov) if h_cov else ""
        h_name = humanize_token(char.horn_type)
        bits = [b for b in (h_len, h_col, h_name, "horns") if b]
        sections.head_face.append(" ".join(bits))

    if char.antenna_type and char.antenna_type.upper() != "NONE":
        a_name = humanize_token(char.antenna_type)
        sections.head_face.append(f"{a_name} antennae")

    if char.face_type and char.face_type.upper() not in {"HUMAN", "NONE"}:
        sections.head_face.append(f"{format_subspecies(char.face_type)} face")

    f_hair = facial_hair_descriptor(char.facial_hair)
    if f_hair:
        sections.head_face.append(f_hair)

    if char.lip_size >= 2:
        sections.head_face.append(lip_size_descriptor(char.lip_size))

    lipstick = char.coverings.get("MAKEUP_LIPSTICK")
    if lipstick and humanize_colour(lipstick.c1):
        sections.head_face.append(f"{humanize_colour(lipstick.c1)} lipstick")
    eyeliner = char.coverings.get("MAKEUP_EYE_LINER")
    if eyeliner and humanize_colour(eyeliner.c1):
        sections.head_face.append(f"{humanize_colour(eyeliner.c1)} eyeliner")
    eyeshadow = char.coverings.get("MAKEUP_EYE_SHADOW")
    if eyeshadow and humanize_colour(eyeshadow.c1):
        sections.head_face.append(f"{humanize_colour(eyeshadow.c1)} eyeshadow")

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

    if char.breast_size > 0:
        bust_prompt = bust_size_descriptor(char.breast_size, include_cup_ref=False)
        bust_llm = bust_size_descriptor(char.breast_size, include_cup_ref=True)
        if char.breast_rows > 1:
            bust_prompt = f"{bust_prompt} ({char.breast_rows} rows)"
            bust_llm = f"{bust_llm} ({char.breast_rows} rows)"
        sections.body_build.append(bust_prompt)
        sections.body_build_llm.append(bust_llm)
    elif subject_tag == "1boy":
        sections.body_build.append("flat male chest")
        sections.body_build_llm.append("flat male chest")
    else:
        sections.body_build.append("flat chest")
        sections.body_build_llm.append("flat chest")

    hip_txt = f"{hip_size_descriptor(char.hip_size)} hips"
    ass_txt = f"{ass_size_descriptor(char.ass_size)} ass"
    sections.body_build.extend([hip_txt, ass_txt])
    sections.body_build_llm.extend([hip_txt, ass_txt])

    extra_anatomy: List[str] = []
    if char.tail_type and char.tail_type.upper() != "NONE":
        tail_species = format_subspecies(char.tail_type).replace("-morph", "")
        if char.tail_count > 1:
            extra_anatomy.append(f"{char.tail_count} {tail_species} tails")
        else:
            extra_anatomy.append(f"{tail_species} tail")

    if char.wing_type and char.wing_type.upper() != "NONE":
        w_size = wing_size_descriptor(char.wing_size)
        w_name = format_subspecies(char.wing_type).replace("-morph", "")
        extra_anatomy.append(f"{w_size} {w_name} wings")

    if char.tentacle_type and char.tentacle_type.upper() != "NONE":
        extra_anatomy.append(f"{humanize_token(char.tentacle_type)} tentacles")

    if char.leg_config and char.leg_config.upper() not in {"BIPEDAL", "NONE"}:
        extra_anatomy.append(f"{humanize_token(char.leg_config)} lower body")

    sections.body_build.extend(extra_anatomy)
    sections.body_build_llm.extend(extra_anatomy)

    # --- 4. Clothing (STRICT Equipped vs Custom separation; weapons omitted) ---
    if clothing_mode == "custom":
        sections.is_custom_clothes = True
        custom_clean = (custom_clothes or "").strip()
        if custom_clean:
            sections.clothing.append(custom_clean)
            sections.clothing_slotted.append(custom_clean)
        else:
            sections.clothing.append("unclothed / simple portrait attire")
            sections.clothing_slotted.append("unclothed / simple portrait attire")
    else:
        sections.is_custom_clothes = False
        equipped = format_clothing_items(char, include_slots=False)
        equipped_slotted = format_clothing_items(char, include_slots=True)
        missing, undress_state = analyze_missing_clothing_slots(char)
        sections.missing_slots = missing
        sections.undress_state = undress_state
        if equipped:
            sections.clothing.extend(equipped)
            sections.clothing_slotted.extend(equipped_slotted)
        else:
            sections.clothing.append("nude, no clothes equipped")
            sections.clothing_slotted.append("nude (no clothes equipped)")

    # --- 5. Optional Exposed Genitals (ONLY when enabled AND uncovered/displaced) ---
    if include_exposed_genitals:
        vis = check_genital_visibility(
            char,
            clothing_mode=clothing_mode,
            custom_clothes=custom_clothes,
        )
        gen_prompt = format_genital_descriptions(char, vis, include_refs=False)
        gen_llm = format_genital_descriptions(char, vis, include_refs=True)
        sections.exposed_genitals.extend(gen_prompt)
        sections.exposed_genitals_llm.extend(gen_llm)
        sections.body_build.extend(gen_prompt)
        sections.body_build_llm.extend(gen_llm)

    # --- 6. Optional Equipped Weapons ---
    if include_equipped_weapons and char.equipped_weapons:
        sections.equipped_weapons.extend(w.strip() for w in char.equipped_weapons if w.strip())

    return sections


def apply_quality_placement(body_prompt: str, quality_style: str, placement: str = "prefix") -> str:
    """Attach Quality & Art Style as prefix or postfix (no-op if blank)."""
    body = body_prompt.strip().strip(",").strip()
    qa = (quality_style or "").strip().strip(",").strip()
    if not qa:
        return body
    if not body:
        return qa
    if placement.lower() == "postfix":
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
        tags.extend(t.lower() for t in sec.head_face if t)
        tags.extend(t.lower() for t in sec.body_build if t)
        if sec.is_custom_clothes:
            tags.extend(p.strip().lower() for p in sec.clothing if p.strip())
        else:
            tags.extend(c.lower() for c in sec.clothing if c)
            tags.extend(m.lower() for m in missing_cues)
        if sec.equipped_weapons:
            tags.extend(f"holding {w.lower()}" for w in sec.equipped_weapons)
        if extra:
            tags.append(extra.lower())
        body = ", ".join(_dedupe_preserve(tags))

    elif style.mode == "mixed":
        tag_part = _dedupe_preserve(sec.core_identity + sec.race_prompt_snippets + sec.head_face)
        build_phrase = ", ".join(sec.body_build)
        if sec.is_custom_clothes:
            cloth_phrase = f"wearing {', '.join(sec.clothing)}"
        elif sec.undress_state == "nude":
            cloth_phrase = "nude, no clothes equipped"
        else:
            cloth_phrase = f"wearing {', '.join(sec.clothing)}"
            if missing_cues:
                cloth_phrase += f", {', '.join(missing_cues)}"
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
        elif sec.undress_state == "nude":
            s4 = "Nude, not wearing any clothing."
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
    user_lines.extend([
        f"2. Head & Face: {'; '.join(sec.head_face)}",
        f"3. Body & Build: {'; '.join(sec.body_build_llm or sec.body_build)}",
        "   (Reference only: any '(ref: ... cm)' height/length or '(ref: ...-cup)' bust labels are ONLY to help judge exact size/proportion when descriptors overlap — do NOT include raw cm numbers or cup sizes in the final prompt.)",
        f"4. {cloth_label}: {'; '.join(sec.clothing_slotted)}",
    ])
    if sec.equipped_weapons:
        user_lines.append(
            f"   Equipped Weapons (include holding/equipped): {'; '.join(sec.equipped_weapons)}"
        )
    if not include_exposed_genitals:
        user_lines.append("   Genital Inclusion: OFF (do NOT describe genitals).")
    elif not sec.exposed_genitals_llm:
        user_lines.append("   Genital Visibility: covered / not exposed (do NOT describe genitals).")
    else:
        user_lines.append(
            "   Genital Visibility: exposed — include ONLY if visible in the intended portrait framing."
        )
    if not sec.is_custom_clothes and sec.missing_slots:
        user_lines.append(
            f"   Empty/Missing Slots (do NOT invent clothes for these): {'; '.join(sec.missing_slots)}"
        )
    if char.personality_traits:
        user_lines.append(
            f"Expression/Vibe cues (optional): {', '.join(humanize_token(t) for t in char.personality_traits)}"
        )
    if extra_notes.strip():
        user_lines.append(f"Extra user notes: {extra_notes.strip()}")
    user_lines.append("\nOutput ONLY the final prompt text:")

    return system_prompt, "\n".join(user_lines)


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
        f"  Head/Face: {', '.join(sec.head_face) or '—'}",
        f"  Body/Build: {', '.join(sec.body_build_llm or sec.body_build) or '—'}",
        "",
        f"Equipped Clothing ({sec.undress_state}):",
    ]
    if char.equipped_clothing:
        for item in char.equipped_clothing:
            cols = _dedupe_colours_for_name(item.display_name, item.colours)
            col_txt = f" ({', '.join(cols)})" if cols else ""
            disp_txt = f" [{format_displacement_list(item.displaced_types)}]" if item.is_displaced else ""
            lines.append(f"  - [{item.slot}] {item.display_name}{col_txt}{disp_txt}")
    else:
        lines.append("  (none — nude)")

    if sec.missing_slots and char.equipped_clothing:
        lines.append(f"  Empty/Missing Slots: {', '.join(sec.missing_slots)}")

    # Genital anatomy & clothing-coverage status for user transparency
    if char.has_penis or char.has_vagina:
        vis = check_genital_visibility(char, clothing_mode="equipped")
        gen_status: List[str] = []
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
