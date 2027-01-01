"""Save directory scanner and streaming XML parser for Lilith's Throne saves.

Parses:
- Full save XML files containing <coreInfo id="...">, <playerCharacter><character>, and <NPC><character>.
- Standalone <NPC> or <exportedCharacter> fixture snippets for local testing/preview only.
  (Exported-character image folder handling data/characters/... is intentionally NOT implemented.)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional
import xml.etree.ElementTree as ET

from app.lt_enums import CLOTHING_SLOT_ORDER, PRESET_CONCEALMENT_LISTS, parse_month_number
from app.models import BodyCovering, CharacterRecord, ClothingItem, ParsedSave, SaveFileInfo

DEFAULT_AGE_OFFSET = 18


@dataclass
class MinAgeFetchResult:
    """Result of reading <properties><settings><minAge value="..."/> from properties.xml."""
    status: str  # "found", "missing_tag", "missing_file", "parse_error"
    min_age: Optional[int] = None
    properties_path: Optional[Path] = None
    error: str = ""


def resolve_properties_xml_path(game_folder: str | Path) -> Optional[Path]:
    """Locate <Game Root>/data/properties.xml from a game root, data, or saves path."""
    if not game_folder:
        return None
    base = Path(str(game_folder).strip())
    if not str(base):
        return None
    if base.is_file() and base.name.lower() == "properties.xml":
        return base

    candidates = [
        base / "data" / "properties.xml",
        base / "properties.xml",
    ]
    if base.name.lower() == "saves" and base.parent.name.lower() == "data":
        candidates.insert(0, base.parent / "properties.xml")

    for cand in candidates:
        if cand.is_file():
            return cand
    return base / "data" / "properties.xml"


def read_min_age_from_properties(game_folder: str | Path) -> MinAgeFetchResult:
    """Stream-parse <properties><settings><minAge value="..."/> from data/properties.xml.

    Uses streaming iterparse so large properties.xml files return immediately once
    <minAge> or </settings> is reached.
    """
    prop_path = resolve_properties_xml_path(game_folder)
    if prop_path is None or not prop_path.is_file():
        return MinAgeFetchResult(status="missing_file", properties_path=prop_path)

    in_settings = False
    try:
        context = ET.iterparse(str(prop_path), events=("start", "end"))
        for event, elem in context:
            tag = elem.tag
            if event == "start":
                if tag == "settings":
                    in_settings = True
                elif tag == "minAge" and in_settings:
                    raw = _attr_str(elem, "value", "")
                    try:
                        parsed_val = max(0, int(raw))
                    except ValueError:
                        return MinAgeFetchResult(
                            status="parse_error",
                            properties_path=prop_path,
                            error=f"Invalid <minAge> value '{raw}' in {prop_path.name}.",
                        )
                    return MinAgeFetchResult(
                        status="found",
                        min_age=parsed_val,
                        properties_path=prop_path,
                    )
            else:  # end event
                if tag == "settings" and in_settings:
                    return MinAgeFetchResult(status="missing_tag", properties_path=prop_path)
                if tag not in {"properties", "settings"}:
                    elem.clear()
    except (ET.ParseError, OSError) as exc:
        return MinAgeFetchResult(
            status="parse_error",
            properties_path=prop_path,
            error=str(exc),
        )

    return MinAgeFetchResult(status="missing_tag", properties_path=prop_path)


def classify_save_filename(filename: str) -> str:
    """Classify save XML filename into AutoSave, QuickSave, or Manual."""
    lower = filename.lower()
    if lower.startswith("autosave_"):
        return "AutoSave"
    if lower.startswith("quicksave_"):
        return "QuickSave"
    return "Manual"


def infer_game_folder_from_save(save_path: Path) -> Optional[Path]:
    """If save_path is inside .../data/saves/<file>.xml, return the game root folder."""
    resolved = save_path.resolve()
    parts = [p.lower() for p in resolved.parts]
    for idx in range(len(parts) - 2, -1, -1):
        if parts[idx] == "data" and idx + 1 < len(parts) and parts[idx + 1] == "saves":
            return Path(*resolved.parts[:idx])
    return None


def resolve_saves_dir(folder: Path) -> Path:
    """Accept either a game root folder or a direct data/saves folder."""
    candidate = folder / "data" / "saves"
    if candidate.is_dir():
        return candidate
    return folder


def scan_save_files(folder: Path) -> List[SaveFileInfo]:
    """Return XML save files sorted by most recently modified first."""
    if not folder or not folder.exists():
        return []
    saves_dir = resolve_saves_dir(folder)
    if not saves_dir.is_dir():
        return []

    found: List[SaveFileInfo] = []
    for entry in saves_dir.iterdir():
        if not entry.is_file() or entry.suffix.lower() != ".xml":
            continue
        try:
            stat = entry.stat()
            mtime = datetime.fromtimestamp(stat.st_mtime)
            size = stat.st_size
        except OSError:
            continue
        found.append(
            SaveFileInfo(
                path=entry,
                name=entry.name,
                modified_time=mtime,
                save_kind=classify_save_filename(entry.name),
                size_bytes=size,
            )
        )

    found.sort(key=lambda s: s.modified_time, reverse=True)
    return found


def _attr_str(elem: Optional[ET.Element], attr: str, default: str = "") -> str:
    if elem is None:
        return default
    return elem.attrib.get(attr, default).strip()


def _attr_int(elem: Optional[ET.Element], attr: str, default: int = 0) -> int:
    raw = _attr_str(elem, attr, "")
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _attr_float(elem: Optional[ET.Element], attr: str, default: float = 0.0) -> float:
    raw = _attr_str(elem, attr, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _attr_bool(elem: Optional[ET.Element], attr: str, default: bool = False) -> bool:
    raw = _attr_str(elem, attr, "").lower()
    if raw in {"true", "1", "yes"}:
        return True
    if raw in {"false", "0", "no"}:
        return False
    return default


def _child_value(parent: Optional[ET.Element], tag: str, default: str = "") -> str:
    if parent is None:
        return default
    return _attr_str(parent.find(tag), "value", default)


def calculate_character_age(
    current_date: Optional[datetime],
    year_of_birth: Optional[int],
    month_of_birth: str,
    day_of_birth: Optional[int],
    is_player: bool = False,
    age_appearance_absolute: int = 0,
    age_appearance_difference: int = 0,
    age_offset: int = DEFAULT_AGE_OFFSET,
) -> tuple[Optional[int], Optional[int]]:
    """Compute (actual_age, apparent_age) from save date, birth fields, and age offset.

    Mirrors Lilith's Throne's GameCharacter.getAgeValue() / getAppearsAsAgeValue() using
    a configurable ``age_offset`` (default 18 for vanilla Lilith's Throne; forks may set
    ``<minAge value="..."/>`` in ``data/properties.xml``, e.g. 3):
    - Player: ``actual_age = max(age_offset, raw_years)``
    - NPC:    ``actual_age = age_offset + raw_years``
    - Apparent age: ``max(age_offset, age_appearance_absolute)`` when non-zero,
      otherwise ``max(age_offset, actual_age + age_appearance_difference)``.
    """
    offset = max(0, int(age_offset))
    actual_age: Optional[int] = None
    if current_date is not None and year_of_birth is not None:
        mob = parse_month_number(month_of_birth) or 1
        dob = day_of_birth if (day_of_birth is not None and 1 <= day_of_birth <= 31) else 1
        before_birthday = (current_date.month, current_date.day) < (mob, dob)
        raw_years = max(0, current_date.year - year_of_birth - (1 if before_birthday else 0))
        if is_player:
            actual_age = max(offset, raw_years)
        else:
            actual_age = offset + raw_years

    apparent_age: Optional[int] = None
    if age_appearance_absolute > 0:
        apparent_age = max(offset, age_appearance_absolute)
    elif actual_age is not None:
        apparent_age = max(offset, actual_age + age_appearance_difference)

    return actual_age, apparent_age


def parse_character_element(
    char_elem: ET.Element,
    source_tag: str = "NPC",
    current_date: Optional[datetime] = None,
    age_offset: int = DEFAULT_AGE_OFFSET,
) -> Optional[CharacterRecord]:
    """Parse a single <character> XML element into a CharacterRecord."""
    core = char_elem.find("core")
    if core is None:
        return None

    char_id = _child_value(core, "id", "")
    if not char_id:
        char_id = "PlayerCharacter" if source_tag == "playerCharacter" else "unknown"

    name_el = core.find("name")
    traits = [
        t.text.strip()
        for t in core.findall("./personality/trait")
        if t.text and t.text.strip()
    ]

    yob_raw = _child_value(core, "yearOfBirth", "")
    yob: Optional[int] = None
    if yob_raw:
        try:
            yob = int(yob_raw)
        except ValueError:
            yob = None

    mob_raw = _child_value(core, "monthOfBirth", "")
    dob_raw = _child_value(core, "dayOfBirth", "")
    dob: Optional[int] = None
    if dob_raw:
        try:
            dob = int(dob_raw)
        except ValueError:
            dob = None

    age_abs = _attr_int(core.find("ageAppearanceAbsolute"), "value", 0)
    age_diff = _attr_int(core.find("ageAppearanceDifference"), "value", 0)
    is_player = source_tag == "playerCharacter" or char_id == "PlayerCharacter"
    actual_age, apparent_age = calculate_character_age(
        current_date=current_date,
        year_of_birth=yob,
        month_of_birth=mob_raw,
        day_of_birth=dob,
        is_player=is_player,
        age_appearance_absolute=age_abs,
        age_appearance_difference=age_diff,
        age_offset=age_offset,
    )

    loc_el = char_elem.find("locationInformation")
    world_location = _child_value(loc_el, "worldLocation", "")

    record = CharacterRecord(
        char_id=char_id,
        source_tag=source_tag,
        path_name=_child_value(core, "pathName", ""),
        name_feminine=_attr_str(name_el, "nameFeminine", ""),
        name_masculine=_attr_str(name_el, "nameMasculine", ""),
        name_androgynous=_attr_str(name_el, "nameAndrogynous", ""),
        surname=_child_value(core, "surname", ""),
        generic_name=_child_value(core, "genericName", ""),
        description=_child_value(core, "description", ""),
        player_knows_name=_attr_bool(core.find("playerKnowsName"), "value", True),
        gender_identity=_child_value(core, "genderIdentity", ""),
        history=_child_value(core, "history", ""),
        sexual_orientation=_child_value(core, "sexualOrientation", ""),
        personality_traits=traits,
        level=_attr_int(core.find("level"), "value", 0),
        year_of_birth=yob,
        month_of_birth=mob_raw,
        day_of_birth=dob,
        age_appearance_difference=age_diff,
        age_appearance_absolute=age_abs,
        age=actual_age,
        apparent_age=apparent_age,
        world_location=world_location,
    )

    body = char_elem.find("body")
    if body is not None:
        _parse_body(body, record)

    inv = char_elem.find("characterInventory")
    if inv is not None:
        _parse_inventory(inv, record)

    return record


def _parse_body(body: ET.Element, record: CharacterRecord) -> None:
    """Populate body attributes and coverings on a CharacterRecord."""
    body_core = body.find("bodyCore")
    if body_core is not None:
        record.subspecies = _attr_str(body_core, "subspecies", "")
        record.body_material = _attr_str(body_core, "bodyMaterial", "FLESH")
        record.feral = _attr_bool(body_core, "feral", False)
        record.femininity = _attr_int(body_core, "femininity", 50)
        record.height_cm = _attr_int(body_core, "height", 165)
        record.body_size = _attr_int(body_core, "bodySize", 50)
        record.muscle = _attr_int(body_core, "muscle", 50)

        coverings: Dict[str, BodyCovering] = {}
        for cov in body_core.findall("bodyCovering"):
            cov_type = _attr_str(cov, "type", "").upper()
            if not cov_type:
                continue
            coverings[cov_type] = BodyCovering(
                covering_type=cov_type,
                c1=_attr_str(cov, "c1", ""),
                c2=_attr_str(cov, "c2", ""),
                modifier=_attr_str(cov, "modifier", ""),
                pattern=_attr_str(cov, "pattern", ""),
            )
        record.coverings = coverings

    hair = body.find("hair")
    if hair is not None:
        record.hair_type = _attr_str(hair, "type", "")
        record.hair_style = _attr_str(hair, "hairStyle", "")
        record.hair_length_cm = _attr_int(hair, "length", 0)

    eye = body.find("eye")
    if eye is not None:
        record.eye_type = _attr_str(eye, "type", "")
        record.eye_pairs = _attr_int(eye, "eyePairs", 1)
        record.iris_shape = _attr_str(eye, "irisShape", "")
        record.pupil_shape = _attr_str(eye, "pupilShape", "")

    ear = body.find("ear")
    if ear is not None:
        record.ear_type = _attr_str(ear, "type", "")

    face = body.find("face")
    if face is not None:
        record.face_type = _attr_str(face, "type", "")
        record.facial_hair = _attr_str(face, "facialHair", "ZERO_NONE")

    mouth = body.find("mouth")
    if mouth is not None:
        record.lip_size = _attr_int(mouth, "lipSize", 1)

    horn = body.find("horn")
    if horn is not None:
        record.horn_type = _attr_str(horn, "type", "NONE")
        record.horn_length_cm = _attr_int(horn, "length", 0)
        record.horns_per_row = _attr_int(horn, "hornsPerRow", 2)
        record.horn_rows = _attr_int(horn, "rows", 1)

    ant = body.find("antennae")
    if ant is not None:
        record.antenna_type = _attr_str(ant, "type", "NONE")

    arm = body.find("arm")
    if arm is not None:
        record.arm_type = _attr_str(arm, "type", "HUMAN")
        record.arm_rows = _attr_int(arm, "rows", 1)

    torso = body.find("torso")
    if torso is not None:
        record.torso_type = _attr_str(torso, "type", "HUMAN")

    leg = body.find("leg")
    if leg is not None:
        record.leg_type = _attr_str(leg, "type", "HUMAN")
        record.leg_config = _attr_str(leg, "configuration", "BIPEDAL")
        record.foot_structure = _attr_str(leg, "footStructure", "PLANTIGRADE")

    breasts = body.find("breasts")
    if breasts is not None:
        record.breast_type = _attr_str(breasts, "type", "HUMAN")
        record.breast_size = _attr_int(breasts, "size", 0)
        record.breast_shape = _attr_str(breasts, "shape", "")
        record.breast_rows = _attr_int(breasts, "rows", 1)

    ass = body.find("ass")
    if ass is not None:
        record.ass_type = _attr_str(ass, "type", "HUMAN")
        record.ass_size = _attr_int(ass, "assSize", 2)
        record.hip_size = _attr_int(ass, "hipSize", 2)

    tail = body.find("tail")
    if tail is not None:
        record.tail_type = _attr_str(tail, "type", "NONE")
        record.tail_count = _attr_int(tail, "count", 1)
        record.tail_girth = _attr_int(tail, "girth", 2)
        record.tail_length = _attr_float(tail, "length", 0.0)

    wing = body.find("wing")
    if wing is not None:
        record.wing_type = _attr_str(wing, "type", "NONE")
        record.wing_size = _attr_int(wing, "size", 0)

    tentacle = body.find("tentacle")
    if tentacle is not None:
        record.tentacle_type = _attr_str(tentacle, "type", "NONE")

    penis = body.find("penis")
    if penis is not None:
        penis_type = _attr_str(penis, "type", "NONE")
        has_penis = bool(penis_type) and penis_type.upper() != "NONE"
        record.has_penis = has_penis
        record.penis_type = penis_type if has_penis else "NONE"
        if has_penis:
            record.penis_size_cm = _attr_int(penis, "size", 0)
            record.penis_girth = _attr_int(penis, "girth", 3)
            record.penis_pierced = _attr_bool(penis, "pierced", False)
            record.penis_mods = [
                m.text.strip()
                for m in penis.findall("mod")
                if m.text and m.text.strip()
            ]

    testicles = body.find("testicles")
    if testicles is not None:
        record.testicle_count = _attr_int(testicles, "numberOfTesticles", 0)
        record.testicle_size = _attr_int(testicles, "testicleSize", 0)
        record.testicles_internal = _attr_bool(testicles, "internal", False)

    vagina = body.find("vagina")
    if vagina is not None:
        vagina_type = _attr_str(vagina, "type", "NONE")
        has_vagina = bool(vagina_type) and vagina_type.upper() != "NONE"
        record.has_vagina = has_vagina
        record.vagina_type = vagina_type if has_vagina else "NONE"
        if has_vagina:
            record.labia_size = _attr_int(vagina, "labiaSize", 0)
            record.clit_size_cm = _attr_int(vagina, "clitSize", 0)
            record.vagina_pierced = _attr_bool(vagina, "pierced", False)
            record.vagina_mods = [
                m.text.strip()
                for m in vagina.findall("mod")
                if m.text and m.text.strip()
            ]


def _parse_inventory(inv: ET.Element, record: CharacterRecord) -> None:
    """Populate equipped clothing and weapons (never itemsInInventory)."""
    clothing_items: List[ClothingItem] = []
    equipped_el = inv.find("clothingEquipped")
    if equipped_el is not None:
        for cl in equipped_el.findall("clothing"):
            colours: List[str] = []
            cols_el = cl.find("colours")
            if cols_el is not None:
                # Preserve colour index ordering (i="0", "1", "2")
                col_nodes = sorted(
                    cols_el.findall("colour"),
                    key=lambda c: _attr_int(c, "i", 99),
                )
                colours = [c.text.strip() for c in col_nodes if c.text and c.text.strip()]
            displaced_types: List[str] = []
            disp_el = cl.find("displacedList")
            if disp_el is not None:
                for dt_node in disp_el.findall("displacementType"):
                    dt_val = _attr_str(dt_node, "value", "")
                    if dt_val:
                        displaced_types.append(dt_val.upper())
            clothing_items.append(
                ClothingItem(
                    item_id=_attr_str(cl, "id", ""),
                    name=_attr_str(cl, "name", ""),
                    hidden_name=_attr_str(cl, "hiddenName", ""),
                    slot=_attr_str(cl, "slotEquippedTo", ""),
                    colours=colours,
                    is_dirty=_attr_bool(cl, "isDirty", False),
                    sealed=_attr_bool(cl, "sealed", False),
                    displaced_types=displaced_types,
                )
            )

    clothing_items.sort(key=lambda item: CLOTHING_SLOT_ORDER.get(item.slot.upper(), 99))
    record.equipped_clothing = clothing_items

    # Parse optional <extraBlockedParts> slot concealments (CharacterInventory.saveAsXML)
    extra_concealed: List[str] = []
    extra_bp_el = inv.find("extraBlockedParts")
    if extra_bp_el is not None:
        for cs_el in extra_bp_el.findall(".//concealedSlots"):
            preset_name = _attr_str(cs_el, "values", "").upper()
            if preset_name and preset_name in PRESET_CONCEALMENT_LISTS:
                for slot_name in PRESET_CONCEALMENT_LISTS[preset_name]:
                    if slot_name not in extra_concealed:
                        extra_concealed.append(slot_name)
            for slot_node in cs_el.findall("slot"):
                slot_val = (slot_node.text or "").strip().upper()
                if slot_val and slot_val not in extra_concealed:
                    extra_concealed.append(slot_val)
    record.extra_concealed_slots = extra_concealed

    weapons: List[str] = []
    for tag in ("mainWeapon0", "offhandWeapon0"):
        w_el = inv.find(f"./{tag}/weapon")
        if w_el is not None:
            w_name = _attr_str(w_el, "name", "")
            if w_name:
                weapons.append(w_name)
    record.equipped_weapons = weapons


def _parse_core_date(date_elem: ET.Element, seconds_passed: int = 0) -> Optional[datetime]:
    """Build current in-game datetime from <coreInfo><date .../></coreInfo>."""
    year = _attr_int(date_elem, "year", 0)
    month = _attr_int(date_elem, "month", 0)
    day = _attr_int(date_elem, "dayOfMonth", 0)
    hour = _attr_int(date_elem, "hour", 0)
    minute = _attr_int(date_elem, "minute", 0)
    if year <= 0 or not (1 <= month <= 12) or not (1 <= day <= 31):
        return None
    try:
        base_dt = datetime(year, month, day, max(0, min(23, hour)), max(0, min(59, minute)))
        if seconds_passed > 0:
            return base_dt + timedelta(seconds=seconds_passed)
        return base_dt
    except ValueError:
        return None


def parse_save_file(
    save_path: Path,
    include_player: bool = True,
    age_offset: int = DEFAULT_AGE_OFFSET,
) -> ParsedSave:
    """Parse a Lilith's Throne save XML file using streaming iterparse for speed/low memory."""
    save_path = Path(save_path)
    game_id = ""
    game_version = ""
    seconds_passed = 0
    current_date: Optional[datetime] = None
    in_core_info = False
    characters: List[CharacterRecord] = []

    try:
        context = ET.iterparse(str(save_path), events=("start", "end"))
        for event, elem in context:
            tag = elem.tag
            if event == "start":
                if tag == "coreInfo" and not game_id:
                    in_core_info = True
                    game_id = _attr_str(elem, "id", "")
                    game_version = _attr_str(elem, "version", "")
                    seconds_passed = _attr_int(elem, "secondsPassed", 0)
                continue

            # end event
            if tag == "date" and in_core_info and current_date is None:
                current_date = _parse_core_date(elem, seconds_passed=seconds_passed)
                elem.clear()
            elif tag == "coreInfo" and in_core_info:
                in_core_info = False
                elem.clear()
            elif tag == "playerCharacter":
                if include_player:
                    char_el = elem.find("character")
                    if char_el is not None:
                        rec = parse_character_element(
                            char_el,
                            source_tag="playerCharacter",
                            current_date=current_date,
                            age_offset=age_offset,
                        )
                        if rec is not None:
                            characters.append(rec)
                elem.clear()
            elif tag == "NPC":
                char_el = elem.find("character")
                if char_el is not None:
                    rec = parse_character_element(
                        char_el,
                        source_tag="NPC",
                        current_date=current_date,
                        age_offset=age_offset,
                    )
                    if rec is not None:
                        characters.append(rec)
                elem.clear()
            elif tag == "exportedCharacter":
                # Fallback for fixture/test inspection only.
                char_el = elem.find("character")
                if char_el is not None:
                    rec = parse_character_element(
                        char_el,
                        source_tag="NPC",
                        current_date=current_date,
                        age_offset=age_offset,
                    )
                    if rec is not None:
                        characters.append(rec)
                elem.clear()
            elif tag in {"OffspringSeed", "eventLog", "slaveryEventLog", "savedInventories"}:
                elem.clear()
    except ET.ParseError as exc:
        raise ValueError(f"Failed to parse XML '{save_path.name}': {exc}") from exc

    # Sort player first, then NPCs alphabetically by display name & ID for stable browsing.
    characters.sort(key=lambda c: (0 if c.is_player else 1, c.display_name.lower(), c.char_id.lower()))

    return ParsedSave(
        save_path=save_path,
        game_id=game_id,
        game_version=game_version,
        game_date=current_date.strftime("%Y-%m-%d") if current_date else None,
        seconds_passed=seconds_passed,
        characters=characters,
    )
