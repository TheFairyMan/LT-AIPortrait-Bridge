"""Lilith's Throne enum mappings and XML token/colour humanizers.

Numeric thresholds are aligned with:
liliths-throne-public/src/com/lilithsthrone/game/character/body/valueEnums/
"""
from __future__ import annotations

import re
from typing import Dict, List


# Known prefixes stripped when humanizing XML colour/type IDs.
_COLOUR_PREFIXES = (
    "COVERING_",
    "SKIN_",
    "EYE_",
    "CLOTHING_",
    "RACE_",
    "BASE_",
    "ORIFICE_",
)

_MODDED_AUTHOR_PREFIXES = (
    "innoxia_",
    "dsg_",
    "phobos_",
    "acexp_",
    "norin_",
    "mint_",
)

_SUBSPECIES_OVERRIDES: Dict[str, str] = {
    "CAT_MORPH": "cat-morph",
    "DOG_MORPH": "dog-morph",
    "FOX_MORPH": "fox-morph",
    "WOLF_MORPH": "wolf-morph",
    "HORSE_MORPH": "horse-morph",
    "COW_MORPH": "cow-morph",
    "RAT_MORPH": "rat-morph",
    "RABBIT_MORPH": "rabbit-morph",
    "BAT_MORPH": "bat-morph",
    "SQUIRREL_MORPH": "squirrel-morph",
    "DEER_MORPH": "deer-morph",
    "HYENA_MORPH": "hyena-morph",
    "HARPY": "harpy",
    "SLIME": "slime",
    "IMP": "imp",
    "IMP_ALPHA": "alpha imp",
    "DEMON": "demon",
    "HALF_DEMON": "half-demon",
    "ANGEL": "angel",
    "ELEMENTAL_FIRE": "fire elemental",
    "ELEMENTAL_WATER": "water elemental",
    "ELEMENTAL_AIR": "air elemental",
    "ELEMENTAL_EARTH": "earth elemental",
    "ELEMENTAL_ARCANE": "arcane elemental",
    "HUMAN": "human",
    "LILIN": "lilin",
    "REINDEER_MORPH": "reindeer-morph",
    "ALLIGATOR_MORPH": "alligator-morph",
    "BADGER_MORPH": "badger-morph",
    "SPIDER_MORPH": "spider-morph",
    "SNAKE_MORPH": "snake-morph",
}

_GENDER_IDENTITY_MAP: Dict[str, str] = {
    "F_V_B_FEMALE": "female",
    "F_V_FEMALE": "female",
    "F_P_B_SHEMALE": "shemale (trans woman)",
    "F_P_TRAP": "feminine male (otoko no ko / trap)",
    "N_P_TRAP": "androgynous male (otoko no ko / trap)",
    "F_P_V_B_HERMAPHRODITE": "futanari / hermaphrodite",
    "F_P_V_B_FUTANARI": "futanari",
    "F_P_V_FUTANARI": "futanari",
    "F_B_DOLL": "female doll",
    "F_DOLL": "female doll",
    "M_P_MALE": "male",
    "M_V_MALE": "trans male",
    "M_V_CUNTBOY": "trans male",
    "M_V_B_BUTCH": "masculine female / butch",
    "M_V_B_HERMAPHRODITE": "masculine hermaphrodite",
    "M_P_V_HERMAPHRODITE": "masculine hermaphrodite",
    "M_P_V_B_HERMAPHRODITE": "masculine hermaphrodite",
    "M_P_B_BUSTY_BOY": "busty male",
    "M_P_B_BUSTYBOY": "busty male",
    "M_B_MANNEQUIN": "male mannequin",
    "M_MANNEQUIN": "male mannequin",
    "N_NEUTER": "androgynous / neuter",
    "N_V_B_TOMBOY": "tomboy",
    "N_V_TOMBOY": "tomboy",
    "N_P_B_SHEMALE": "androgynous trans woman",
    "N_P_V_B_HERMAPHRODITE": "androgynous hermaphrodite",
    "N_P_V_HERMAPHRODITE": "androgynous hermaphrodite",
    "N_B_DOLL": "androgynous doll",
}

TRAP_GENDERS = {"F_P_TRAP", "N_P_TRAP"}
MALE_GENDERS = {
    "M_P_MALE",
    "M_V_MALE",
    "M_V_CUNTBOY",
    "M_P_B_BUSTYBOY",
    "M_P_B_BUSTY_BOY",
    "M_V_B_BUTCH",
    "M_V_B_HERMAPHRODITE",
    "M_P_V_HERMAPHRODITE",
    "M_P_V_B_HERMAPHRODITE",
    "M_B_MANNEQUIN",
    "M_MANNEQUIN",
    "F_P_TRAP",
    "N_P_TRAP",
}
FEMALE_GENDERS = {
    "F_V_B_FEMALE",
    "F_V_FEMALE",
    "F_P_B_SHEMALE",
    "F_P_V_B_FUTANARI",
    "F_P_V_FUTANARI",
    "F_P_V_B_HERMAPHRODITE",
    "F_B_DOLL",
    "F_DOLL",
}

MONTH_NAME_TO_NUM: Dict[str, int] = {
    "JANUARY": 1,
    "FEBRUARY": 2,
    "MARCH": 3,
    "APRIL": 4,
    "MAY": 5,
    "JUNE": 6,
    "JULY": 7,
    "AUGUST": 8,
    "SEPTEMBER": 9,
    "OCTOBER": 10,
    "NOVEMBER": 11,
    "DECEMBER": 12,
}

# Slot ordering for clean outfit descriptions (outer/main -> accessories -> footwear).
CLOTHING_SLOT_ORDER: Dict[str, int] = {
    "HEAD": 1,
    "EYES": 2,
    "MOUTH": 3,
    "NECK": 4,
    "TORSO_OVER": 5,
    "TORSO_UNDER": 6,
    "STOMACH": 7,
    "CHEST": 8,
    "HAND": 9,
    "WRIST": 10,
    "FINGER": 11,
    "HIPS": 12,
    "LEG": 13,
    "GROIN": 14,
    "ANUS": 15,
    "SOCK": 16,
    "FOOT": 17,
}


def humanize_token(raw: str) -> str:
    """Convert an UPPER_SNAKE or camel/modded ID into readable lowercase English."""
    text = (raw or "").strip()
    if not text or text.upper() == "NONE":
        return ""
    lower = text.lower()
    for prefix in _MODDED_AUTHOR_PREFIXES:
        if lower.startswith(prefix):
            text = text[len(prefix):]
            break
    for prefix in _COLOUR_PREFIXES:
        if text.upper().startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.replace("_", " ").replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text.lower()


def humanize_colour(raw: str) -> str:
    """Convert vanilla or modded colour IDs (e.g. 'Phobos_burgundy purple') into clean text."""
    text = (raw or "").strip()
    if not text:
        return ""
    lower = text.lower()
    if lower in {"none", "null", "transparent", "clear"}:
        return "clear" if lower == "clear" else ""
    for prefix in _COLOUR_PREFIXES:
        if text.upper().startswith(prefix):
            text = text[len(prefix):]
            break
    else:
        # Handle modded colour namespaces such as "Phobos_fiery magenta craiola"
        if "_" in text:
            head, tail = text.split("_", 1)
            if head and head[0].isupper() and any(c.islower() for c in head):
                text = tail
            elif lower.startswith(_MODDED_AUTHOR_PREFIXES):
                text = tail

    text = text.replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip().lower()
    if text.startswith("the ") and len(text) > 4:
        text = text[4:].strip()
    if text in {"none", "null", "transparent"}:
        return ""

    # Improve common LT ordering like "red light" -> "light red", "pink dark" -> "dark pink"
    tokens = text.split()
    if len(tokens) == 2 and tokens[1] in {"light", "dark", "pale", "bright", "deep"}:
        text = f"{tokens[1]} {tokens[0]}"
    elif len(tokens) == 3 and tokens[1] == "very" and tokens[2] in {"light", "dark"}:
        text = f"very {tokens[2]} {tokens[0]}"
    return text


def format_subspecies(raw: str) -> str:
    """Format vanilla or modded subspecies/body-part XML IDs into clean readable text.

    Handles arbitrary mod author prefixes in ``<author>_<race>_subspecies_<subspecies>``
    and ``<author>_<race>_<part>`` patterns without repeating words (e.g.
    ``dsg_bear_subspecies_bear`` -> ``bear``, ``WarWar_alraune_subspecies_alraune`` -> ``alraune``,
    ``innoxia_wolf_subspecies_arctic`` -> ``arctic wolf``).
    """
    text = (raw or "").strip()
    if not text:
        return "unknown"
    key = text.upper()
    if key in _SUBSPECIES_OVERRIDES:
        return _SUBSPECIES_OVERRIDES[key]

    # Match any modder's "<author>_<race>_subspecies_<subspecies>" format (case-insensitive)
    sub_match = re.match(r"^[A-Za-z0-9]+_([A-Za-z0-9]+)_subspecies_([A-Za-z0-9_]+)$", text, re.IGNORECASE)
    if sub_match:
        race = sub_match.group(1).replace("_", " ").strip().lower()
        sub = sub_match.group(2).replace("_", " ").strip().lower()
        if sub == race:
            return sub
        if sub in {"spotted", "arctic", "red", "white", "black", "brown", "golden", "silver", "dark", "frost"}:
            return f"{sub} {race}"
        return f"{sub} {race}" if race in {"dog", "cat", "fox", "wolf", "raptor", "bird"} and sub not in race else sub

    # Match any modder's "<author>_<race>_<body_part>" (e.g. WarWar_alraune_ear, dsg_bear_tail)
    part_match = re.match(
        r"^[A-Za-z0-9]+_([A-Za-z0-9]+)_(?:ear|ears|eye|eyes|tail|horn|horns|wing|wings|hair|face|penis|vagina|breast|breasts|arm|leg|torso|ass)(?:_[A-Za-z0-9]+)?$",
        text,
        re.IGNORECASE,
    )
    if part_match:
        return part_match.group(1).replace("_", " ").strip().lower()

    cleaned = humanize_token(text)
    cleaned = re.sub(r"\bsubspecies\b", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "unknown"


def parse_month_number(raw: str | int | None) -> Optional[int]:
    """Parse a month name (e.g. 'MARCH') or numeric string ('3') into 1..12."""
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw if 1 <= raw <= 12 else None
    text = str(raw).strip().upper()
    if not text:
        return None
    if text in MONTH_NAME_TO_NUM:
        return MONTH_NAME_TO_NUM[text]
    try:
        num = int(text)
        return num if 1 <= num <= 12 else None
    except ValueError:
        return None


def age_category_descriptor(age: int) -> str:
    """Map numeric age to Lilith's Throne AgeCategory wording."""
    if age < 20:
        return "late teens"
    if age < 23:
        return "early twenties"
    if age < 27:
        return "mid-twenties"
    if age < 30:
        return "late twenties"
    if age < 33:
        return "early thirties"
    if age < 37:
        return "mid-thirties"
    if age < 40:
        return "late thirties"
    if age < 43:
        return "early forties"
    if age < 47:
        return "mid-forties"
    if age < 50:
        return "late forties"
    if age < 53:
        return "early fifties"
    if age < 57:
        return "mid-fifties"
    if age < 60:
        return "late fifties"
    if age < 63:
        return "early sixties"
    if age < 67:
        return "mid-sixties"
    if age < 70:
        return "late sixties"
    return "elderly, past seventy"


def subject_tag_for_gender(raw_gender: str, femininity: int = 50) -> str:
    """Choose accurate subject tag (1boy/1girl/1other) respecting genderIdentity first."""
    key = (raw_gender or "").strip().upper()
    if key in TRAP_GENDERS or key in MALE_GENDERS:
        return "1boy"
    if key in FEMALE_GENDERS:
        return "1girl"
    if key.startswith("N_"):
        return "1other"
    if femininity >= 60:
        return "1girl"
    if femininity < 40:
        return "1boy"
    return "1other"


def format_gender_identity(raw: str, femininity: int = 50) -> str:
    """Return concise gender presentation text from genderIdentity and femininity."""
    key = (raw or "").strip().upper()
    if key in _GENDER_IDENTITY_MAP:
        return _GENDER_IDENTITY_MAP[key]
    if femininity >= 60:
        return "female"
    if femininity < 40:
        return "male"
    return "androgynous"


def femininity_descriptor(value: int) -> str:
    """Map LT femininity (0..100) to Femininity enum wording."""
    if value <= 19:
        return "very masculine"
    if value <= 39:
        return "masculine"
    if value <= 59:
        return "androgynous"
    if value <= 79:
        return "feminine"
    return "very feminine"


def body_size_descriptor(value: int) -> str:
    """Map LT bodySize (0..100) to BodySize enum wording."""
    if value < 20:
        return "skinny"
    if value < 40:
        return "slender"
    if value < 60:
        return "average build"
    if value < 80:
        return "curvy/large build"
    return "huge/heavyset build"


def muscle_descriptor(value: int) -> str:
    """Map LT muscle (0..100) to Muscle enum wording."""
    if value < 20:
        return "soft"
    if value < 40:
        return "lightly muscled"
    if value < 60:
        return "toned"
    if value < 80:
        return "muscular"
    return "ripped"


def cup_size_label(value: int) -> str:
    """Return the exact Lilith's Throne cup-size label for reference ('' when flat)."""
    if value <= 0:
        return ""
    training = {1: "training-AAA", 2: "training-AA", 3: "training-A"}
    if value in training:
        return training[value]
    normal = {
        4: "AA", 5: "A", 6: "B", 7: "C", 8: "D", 9: "DD",
        10: "E", 11: "F", 12: "FF", 13: "G", 14: "GG", 15: "H",
        16: "HH", 17: "J", 18: "JJ", 19: "K", 20: "KK", 21: "L",
        22: "LL", 23: "M", 24: "MM", 25: "N",
    }
    if value in normal:
        return normal[value]
    hyper_letters = ["AA", "A", "B", "C", "D", "DD", "E", "F", "FF", "G", "GG", "H", "HH", "J", "JJ", "K", "KK", "L", "LL", "M", "MM", "N"]
    if value <= 47:
        return f"X-{hyper_letters[value - 26]}"
    if value <= 69:
        return f"XX-{hyper_letters[value - 48]}"
    if value <= 91:
        return f"XXX-{hyper_letters[value - 70]}"
    return "XXX-N+"


def cup_size_descriptor(value: int, include_cup_ref: bool = False) -> str:
    """Map LT breast size int to natural visual bust wording (optionally with ref-only cup label)."""
    if value <= 0:
        return "flat chest"
    if value <= 3:
        label = "barely noticeable breasts"
    else:
        bust_map = {
            4: "very tiny breasts",
            5: "tiny breasts",
            6: "small breasts",
            7: "medium breasts",
            8: "full breasts",
            9: "large breasts",
            10: "very large breasts",
            11: "very large breasts",
            12: "heavy, very full breasts",
            13: "huge breasts",
            14: "huge breasts",
            15: "huge breasts",
            16: "massive breasts",
            17: "massive breasts",
            18: "massive breasts",
            19: "gigantic breasts",
            20: "gigantic breasts",
            21: "gigantic breasts",
            22: "colossal breasts",
            23: "colossal breasts",
            24: "colossal breasts",
            25: "colossal breasts",
        }
        if value in bust_map:
            label = bust_map[value]
        elif value <= 47:
            label = "extreme hyper-sized breasts"
        elif value <= 69:
            label = "monstrous hyper-sized breasts"
        else:
            label = "hyper-sized breasts"

    if include_cup_ref:
        cup = cup_size_label(value)
        if cup:
            return f"{label} (ref: {cup}-cup)"
    return label


bust_size_descriptor = cup_size_descriptor


def ass_size_descriptor(value: int) -> str:
    """Map LT assSize (0..7) to AssSize enum wording."""
    labels = {
        0: "flat",
        1: "tiny",
        2: "small",
        3: "round",
        4: "large",
        5: "huge",
        6: "massive",
        7: "gigantic",
    }
    return labels.get(max(0, min(7, value)), "round")


def hip_size_descriptor(value: int) -> str:
    """Map LT hipSize (0..7) to HipSize enum wording."""
    labels = {
        0: "straight",
        1: "very narrow",
        2: "narrow",
        3: "girly",
        4: "womanly",
        5: "very wide",
        6: "extremely wide",
        7: "absurdly wide",
    }
    return labels.get(max(0, min(7, value)), "average")


# Gendered hip descriptors that must NOT be echoed verbatim into final prompts.
# Width descriptors containing 'wide' or 'narrow' (e.g. 'very narrow hips', 'wide hips')
# are explicitly excluded and passed through as-is.
GENDERED_HIP_DESCRIPTORS = {"girly", "womanly", "manly"}

_GENDERED_HIP_NEUTRAL_FALLBACK: Dict[str, str] = {
    "girly": "softly curved",
    "womanly": "curvy",
    "manly": "straight",
}


def format_hip_description(value: int | str, include_ref: bool = False) -> str:
    """Format hip proportions safely for direct prompts vs. LLM/UI reference context.

    - ``girly hips``, ``womanly hips``, and ``manly hips`` are never emitted verbatim
      in direct mode (replaced with neutral proportion wording) and are wrapped as
      ``(ref: ... hips)`` when ``include_ref=True`` for LLM / Appearance Summary context.
    - Descriptors with ``wide`` or ``narrow`` (and ``straight``) are kept verbatim.
    """
    if isinstance(value, str):
        raw_desc = value.strip().lower()
        if raw_desc.endswith(" hips"):
            raw_desc = raw_desc[:-5].strip()
    else:
        raw_desc = hip_size_descriptor(value).strip().lower()

    if not raw_desc:
        raw_desc = "average"

    if raw_desc in GENDERED_HIP_DESCRIPTORS:
        neutral = _GENDERED_HIP_NEUTRAL_FALLBACK[raw_desc]
        if include_ref:
            return f"{neutral} hips (ref: {raw_desc} hips)"
        return f"{neutral} hips"

    return f"{raw_desc} hips"


def hair_length_descriptor(cm: int) -> str:
    """Map LT hair length in cm to HairLength enum wording."""
    if cm < 1:
        return "bald"
    if cm < 8:
        return "very short"
    if cm < 15:
        return "short"
    if cm < 30:
        return "shoulder-length"
    if cm < 60:
        return "long"
    if cm < 100:
        return "very long"
    if cm < 180:
        return "incredibly long"
    return "floor-length"


# ---------------------------------------------------------------------------
# Modular Hair / Covering Pattern Tables (aligned with CoveringPattern.java)
# Kept cleanly modular so a future Prompt Builder Editor can customize entries.
# ---------------------------------------------------------------------------

SINGLE_COLOUR_PATTERNS = {"", "NONE", "FLUID", "FRECKLED_FACE"}

MULTI_COLOUR_PATTERNS = {
    "HIGHLIGHTS",
    "STRIPED",
    "SPOTTED",
    "MOTTLED",
    "MARKED",
    "FRECKLED",
    "OMBRE",
}

HAIR_PATTERN_DISPLAY_NAMES: Dict[str, str] = {
    "HIGHLIGHTS": "highlighted",
    "STRIPED": "striped",
    "MOTTLED": "mottled",
    "SPOTTED": "spotted",
    "MARKED": "marked",
    "OMBRE": "ombre",
    "FRECKLED": "freckled",
}

# Modular tag templates for multi-coloured hair patterns ({color} = secondary hair colour).
HAIR_PATTERN_TAG_TEMPLATES: Dict[str, List[str]] = {
    "HIGHLIGHTS": ["{color} highlights"],
    "STRIPED": ["{color} striped hair"],
    "MOTTLED": ["{color} patchy hair", "dappled {color} hair"],
    "SPOTTED": ["{color} spotted hair"],
    "MARKED": ["two-tone hair", "{color} colored inner hair"],
    "OMBRE": ["two-tone hair", "gradient hair", "{color} colored tips"],
    "FRECKLED": ["{color} speckled hair"],
}

# Modular natural-English templates for multi-coloured hair patterns.
HAIR_PATTERN_NATURAL_TEMPLATES: Dict[str, str] = {
    "HIGHLIGHTS": "{color} highlights",
    "STRIPED": "{color} stripes",
    "MOTTLED": "{color} patchy dappled patterning",
    "SPOTTED": "{color} spots",
    "MARKED": "two-tone {color} inner hair markings",
    "OMBRE": "a two-tone gradient fading into {color} tips",
    "FRECKLED": "{color} speckles",
}

# Modular hair-style tag overrides (maps LT HairStyle enum -> clean image-gen tag).
HAIR_STYLE_TAG_OVERRIDES: Dict[str, str] = {
    "NONE": "",
    "PIXIE": "pixie cut",
    "BOB_CUT": "bob cut",
    "HIME_CUT": "hime cut",
    "CHONMAGE": "topknot",
    "TWIN_TAILS": "twintails",
    "TWIN_BRAIDS": "twin braids",
    "PONYTAIL": "ponytail",
    "SIDE_PONYTAIL": "side ponytail",
    "HIGH_PONYTAIL": "high ponytail",
    "LOW_PONYTAIL": "low ponytail",
}


def covering_uses_second_colour(pattern: str) -> bool:
    """Return True if a CoveringPattern activates c2 (aligned with CoveringPattern.java)."""
    key = (pattern or "").strip().upper()
    if key in MULTI_COLOUR_PATTERNS:
        return True
    if key.endswith("_HETEROCHROMATIC"):
        return True
    return False


def format_hair_style_tag(raw_style: str) -> str:
    """Format LT HairStyle enum into a clean tag (e.g. 'PIXIE' -> 'pixie cut')."""
    key = (raw_style or "").strip().upper()
    if not key or key == "NONE":
        return ""
    if key in HAIR_STYLE_TAG_OVERRIDES:
        return HAIR_STYLE_TAG_OVERRIDES[key]
    return humanize_token(raw_style)


def format_hair_pattern_display(pattern: str) -> str:
    """Return human-readable in-game hair pattern label ('' for plain/NONE)."""
    key = (pattern or "").strip().upper()
    if key in SINGLE_COLOUR_PATTERNS:
        return ""
    return HAIR_PATTERN_DISPLAY_NAMES.get(key, humanize_token(key))


def format_hair_pattern_tags(pattern: str, secondary_colour: str) -> List[str]:
    """Render modular Direct-Mode tags for a multi-colour hair pattern."""
    key = (pattern or "").strip().upper()
    col = (secondary_colour or "").strip().lower()
    if not col or key in SINGLE_COLOUR_PATTERNS:
        return []
    templates = HAIR_PATTERN_TAG_TEMPLATES.get(key)
    if templates:
        return [tpl.format(color=col) for tpl in templates]
    pat_name = format_hair_pattern_display(key)
    return [f"{col} {pat_name} hair".strip()] if pat_name else [f"{col} highlights"]


def format_hair_pattern_natural(pattern: str, secondary_colour: str) -> str:
    """Render modular Natural-English phrasing for a multi-colour hair pattern."""
    key = (pattern or "").strip().upper()
    col = (secondary_colour or "").strip().lower()
    if not col or key in SINGLE_COLOUR_PATTERNS:
        return ""
    tpl = HAIR_PATTERN_NATURAL_TEMPLATES.get(key)
    if tpl:
        return tpl.format(color=col)
    pat_name = format_hair_pattern_display(key)
    return f"{col} {pat_name} pattern".strip() if pat_name else f"{col} highlights"


def lip_size_descriptor(value: int) -> str:
    """Map LT lipSize (0..7) to LipSize enum wording."""
    labels = {
        0: "thin lips",
        1: "average lips",
        2: "full lips",
        3: "plump lips",
        4: "huge lips",
        5: "massive lips",
        6: "gigantic lips",
        7: "absurdly thick lips",
    }
    return labels.get(max(0, min(7, value)), "average lips")


def horn_length_descriptor(cm: int) -> str:
    """Map LT horn length in cm to HornLength enum wording."""
    if cm < 5:
        return "tiny"
    if cm < 15:
        return "small"
    if cm < 30:
        return "long"
    if cm < 50:
        return "huge"
    return "massive"


def wing_size_descriptor(value: int) -> str:
    """Map LT wing size (0..4) to WingSize enum wording."""
    labels = {0: "tiny", 1: "small", 2: "average-sized", 3: "large", 4: "huge"}
    return labels.get(max(0, min(4, value)), "medium")


def tail_girth_descriptor(value: int) -> str:
    """Map LT tail girth (0..7, PenetrationGirth.java) to clear visual thickness wording."""
    labels = {
        0: "very thin",
        1: "thin, slender",
        2: "slender",
        3: "",  # PenetrationGirth.THREE_AVERAGE — omit redundant 'average' in direct tags
        4: "thick",
        5: "very thick",
        6: "heavy, thick",
        7: "massive, thick",
    }
    return labels.get(max(0, min(7, value)), "")


def tail_length_descriptor(length_ratio: float) -> str:
    """Map LT tail lengthAsPercentageOfHeight (0.05..2.5, Tail.java) to relative length wording."""
    if length_ratio <= 0.0:
        return ""
    if length_ratio < 0.12:
        return "very short, stubby"
    if length_ratio < 0.25:
        return "short"
    if length_ratio < 0.45:
        return "medium-length"
    if length_ratio < 0.75:
        return "long"
    if length_ratio < 1.15:
        return "very long"
    return "extremely long"


def format_tail_description(
    tail_species: str,
    tail_count: int = 1,
    tail_colour: str = "",
    tail_length_ratio: float = 0.0,
    tail_girth: int = 3,
    height_cm: int = 165,
    include_refs: bool = False,
) -> str:
    """Build concise tail description with optional trailing `(ref: ...)` length/girth cues."""
    len_desc = tail_length_descriptor(tail_length_ratio)
    girth_desc = tail_girth_descriptor(tail_girth)
    noun = "tails" if tail_count > 1 else "tail"
    count_txt = str(tail_count) if tail_count > 1 else ""

    bits = [b for b in (count_txt, len_desc, girth_desc, tail_colour, tail_species, noun) if b]
    desc = " ".join(bits)

    if include_refs and (tail_length_ratio > 0.0 or tail_girth >= 0):
        ref_parts: List[str] = []
        if tail_length_ratio > 0.0:
            approx_cm = max(1, int(round(height_cm * tail_length_ratio)))
            pct = int(round(tail_length_ratio * 100))
            ref_parts.append(f"length ~{approx_cm} cm / {pct}% height")
        girth_raw = penis_girth_descriptor(tail_girth)
        if girth_raw:
            ref_parts.append(f"girth: {girth_raw}")
        if ref_parts:
            desc = f"{desc} (ref: {', '.join(ref_parts)})"
    return desc


def facial_hair_descriptor(raw: str) -> str:
    """Map LT BodyHair enum on face to concise descriptor."""
    key = (raw or "").strip().upper()
    mapping = {
        "ZERO_NONE": "",
        "ONE_STUBBLE": "light stubble",
        "TWO_MANICURED": "trimmed beard",
        "THREE_TRIMMED": "neat beard",
        "FOUR_NATURAL": "natural beard",
        "FIVE_UNKEMPT": "scruffy beard",
        "SIX_BUSHY": "bushy beard",
        "SEVEN_WILD": "wild beard",
    }
    return mapping.get(key, "")


def height_descriptor(cm: int, include_cm: bool = False) -> str:
    """Return clear relative stature wording (optionally with ref-only cm value for LLMs)."""
    if cm < 130:
        label = "very short, petite stature"
    elif cm < 148:
        label = "short, petite stature"
    elif cm < 162:
        label = "below-average height"
    elif cm < 176:
        label = "average height"
    elif cm < 188:
        label = "tall"
    else:
        label = "very tall, towering stature"
    return f"{label} (ref: {cm} cm)" if include_cm else label


# ---------------------------------------------------------------------------
# Genital & clothing displacement descriptors (aligned with liliths-throne-public)
# ---------------------------------------------------------------------------

DISPLACEMENT_PAST_LABELS: Dict[str, str] = {
    "OPEN": "opened",
    "PULLS_UP": "pulled up",
    "PULLS_DOWN": "pulled down",
    "PULLS_OUT": "pulled out",
    "PULLS_OFF": "pulled off",
    "SHIFTS_ASIDE": "shifted aside",
    "UNZIPS": "unzipped",
    "UNTIE": "untied",
    "UNBUCKLE": "unbuckled",
    "UNBUTTONS": "unbuttoned",
}

EXPOSING_DISPLACEMENT_TYPES = set(DISPLACEMENT_PAST_LABELS.keys())

# Aligned with liliths-throne-public PresetConcealmentLists.java
PRESET_CONCEALMENT_LISTS: Dict[str, List[str]] = {
    "NONE": [],
    "CONCEALED_PARTIAL_TORSO": [
        "STOMACH", "CHEST", "NIPPLE", "PIERCING_NIPPLE", "PIERCING_STOMACH",
    ],
    "CONCEALED_PARTIAL_TORSO_STOMACH_VISIBLE": [
        "CHEST", "NIPPLE", "PIERCING_NIPPLE",
    ],
    "CONCEALED_STOMACH": ["PIERCING_STOMACH"],
    "CONCEALED_BREASTS": ["NIPPLE", "PIERCING_NIPPLE"],
    "CONCEALED_FULL_TORSO": [
        "TORSO_UNDER", "STOMACH", "CHEST", "NIPPLE", "PIERCING_NIPPLE", "PIERCING_STOMACH",
    ],
    "CONCEALED_GENITALS": [
        "VAGINA", "ANUS", "PENIS", "PIERCING_PENIS", "PIERCING_VAGINA",
    ],
    "CONCEALED_GENITALS_NO_PENIS": [
        "VAGINA", "ANUS", "PIERCING_VAGINA",
    ],
    "CONCEALED_GENITALS_NO_ANUS": [
        "VAGINA", "PENIS", "PIERCING_PENIS", "PIERCING_VAGINA",
    ],
    "CONCEALED_GROIN": [
        "GROIN", "VAGINA", "ANUS", "PENIS", "PIERCING_PENIS", "PIERCING_VAGINA",
    ],
    "CONCEALED_TAUR": [
        "STOMACH", "PIERCING_STOMACH", "GROIN", "VAGINA", "ANUS", "PENIS", "PIERCING_PENIS", "PIERCING_VAGINA",
    ],
    "CONCEALED_DRESS_FRONT_FULL": [
        "STOMACH", "CHEST", "NIPPLE", "PIERCING_NIPPLE", "PIERCING_STOMACH",
        "GROIN", "VAGINA", "PENIS", "PIERCING_PENIS", "PIERCING_VAGINA",
    ],
    "CONCEALED_UNZIPS_GROIN": ["GROIN", "PENIS", "PIERCING_PENIS"],
    "CONCEALED_ANKLES_FROM_TROUSERS": ["ANKLE", "SOCK"],
}


def format_displacement_list(displaced_types: List[str]) -> str:
    """Convert raw DisplacementType enum names to readable past-participle phrasing."""
    labels: List[str] = []
    seen = set()
    for raw in displaced_types:
        key = (raw or "").strip().upper()
        if not key or key in {"NONE", "REMOVE_OR_EQUIP"}:
            continue
        label = DISPLACEMENT_PAST_LABELS.get(key, humanize_token(key))
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return ", ".join(labels)


def penis_length_descriptor(cm: int, include_cm_ref: bool = False) -> str:
    """Map LT penis length in cm to PenisLength.java descriptor (optionally with ref-only cm)."""
    if cm < 0:
        return ""
    if cm < 5:
        label = "tiny"
    elif cm < 10:
        label = "small"
    elif cm < 20:
        label = "average-sized"
    elif cm < 30:
        label = "large"
    elif cm < 40:
        label = "huge"
    elif cm < 50:
        label = "enormous"
    elif cm < 60:
        label = "gigantic"
    else:
        label = "stallion-sized"
    return f"{label} (ref: {cm} cm)" if include_cm_ref else label


def penis_girth_descriptor(value: int) -> str:
    """Map LT girth (0..7) to PenetrationGirth.java wording."""
    labels = {
        0: "thin",
        1: "slender",
        2: "narrow",
        3: "averagely-girthed",
        4: "girthy",
        5: "thick",
        6: "chubby",
        7: "fat",
    }
    return labels.get(max(0, min(7, value)), "averagely-girthed")


def testicle_size_descriptor(value: int) -> str:
    """Map LT testicleSize (0..7) to TesticleSize.java wording."""
    labels = {
        0: "vestigial",
        1: "tiny",
        2: "average-sized",
        3: "large",
        4: "huge",
        5: "massive",
        6: "gigantic",
        7: "absurdly enormous",
    }
    return labels.get(max(0, min(7, value)), "average-sized")


def labia_size_descriptor(value: int) -> str:
    """Map LT labiaSize (0..4) to LabiaSize.java wording."""
    labels = {
        0: "tiny",
        1: "small",
        2: "average-sized",
        3: "large",
        4: "massive",
    }
    return labels.get(max(0, min(4, value)), "average-sized")


def clitoris_size_descriptor(cm: int, include_cm_ref: bool = False) -> str:
    """Map LT clitSize in cm to ClitorisSize.java wording (optionally with ref-only cm)."""
    if cm < 1:
        label = "small"
    elif cm < 5:
        label = "big"
    elif cm < 10:
        label = "large"
    elif cm < 25:
        label = "huge"
    elif cm < 40:
        label = "massive"
    elif cm < 50:
        label = "enormous"
    elif cm < 60:
        label = "gigantic"
    else:
        label = "absurdly colossal"
    return f"{label} (ref: {cm} cm)" if include_cm_ref else label


def unique_colours(raw_colours: List[str]) -> List[str]:
    """Humanize and deduplicate a list of XML colour strings preserving order."""
    seen = set()
    out: List[str] = []
    for raw in raw_colours:
        clean = humanize_colour(raw)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out
