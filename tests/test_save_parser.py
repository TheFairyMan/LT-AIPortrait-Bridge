"""Unit tests for save_parser module."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.save_parser import (
    classify_save_filename,
    infer_game_folder_from_save,
    parse_save_file,
    scan_save_files,
)


class TestSaveParser(unittest.TestCase):
    def test_classify_save_filenames(self) -> None:
        self.assertEqual(classify_save_filename("AutoSave_Hero.xml"), "AutoSave")
        self.assertEqual(classify_save_filename("QuickSave_Hero.xml"), "QuickSave")
        self.assertEqual(classify_save_filename("MyManualSave.xml"), "Manual")

    def test_scan_picks_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            saves_dir = Path(tmp) / "data" / "saves"
            saves_dir.mkdir(parents=True)
            older = saves_dir / "AutoSave_A.xml"
            newer = saves_dir / "QuickSave_B.xml"
            older.write_text("<game/>", encoding="utf-8")
            newer.write_text("<game/>", encoding="utf-8")
            now = time.time()
            os.utime(older, (now - 100, now - 100))
            os.utime(newer, (now, now))

            found = scan_save_files(Path(tmp))
            self.assertEqual([f.name for f in found], ["QuickSave_B.xml", "AutoSave_A.xml"])
            self.assertEqual(found[0].save_kind, "QuickSave")
            self.assertEqual(found[1].save_kind, "AutoSave")

    def test_infer_game_folder(self) -> None:
        p = Path("G:/Games/LilithsThrone-Custom/data/saves/AutoSave_Test.xml")
        inferred = infer_game_folder_from_save(p)
        self.assertIsNotNone(inferred)
        self.assertEqual(inferred.name, "LilithsThrone-Custom")

    def test_parse_sample_npc_wrapped_in_game(self) -> None:
        sample_npc = (ROOT / "examples" / "sample_npc.xml").read_text(encoding="utf-8")
        full_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<game>\n'
            '  <coreInfo id="987654" version="0.4.11.9"/>\n'
            f'{sample_npc}\n'
            '</game>\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            save_path = Path(tmp) / "AutoSave_Test.xml"
            save_path.write_text(full_xml, encoding="utf-8")
            parsed = parse_save_file(save_path, include_player=True)

        self.assertEqual(parsed.game_id, "987654")
        self.assertEqual(parsed.game_version, "0.4.11.9")
        self.assertEqual(len(parsed.characters), 1)
        npc = parsed.characters[0]
        self.assertEqual(npc.char_id, "42,EnforcerPatrol")
        self.assertEqual(npc.subspecies, "FOX_MORPH")
        self.assertEqual(npc.generic_name, "Constable Vandenberg")
        self.assertEqual(npc.preferred_first_name, "Christopher")
        self.assertGreater(len(npc.equipped_clothing), 5)

    def test_parse_rose_fixture(self) -> None:
        rose_path = ROOT / "examples" / "Rose_export_day9.xml"
        parsed = parse_save_file(rose_path)
        self.assertEqual(len(parsed.characters), 1)
        rose = parsed.characters[0]
        self.assertEqual(rose.char_id, "-1,Rose")
        self.assertEqual(rose.subspecies, "CAT_MORPH")
        self.assertEqual(rose.femininity, 90)
        self.assertIn("HAIR_FELINE_FUR", rose.coverings)

    def test_parse_game_date_and_character_age_before_and_after_birthday(self) -> None:
        from datetime import datetime
        from app.save_parser import calculate_character_age

        # Save date 2035-01-21
        now = datetime(2035, 1, 21, 0, 0)

        # Player: born 2012-03-05 -> birthday NOT yet occurred in 2035 -> max(18, 22) = 22
        age_p, app_p = calculate_character_age(now, 2012, "MARCH", 5, is_player=True, age_offset=18)
        self.assertEqual(age_p, 22)
        self.assertEqual(app_p, 22)

        # Player: born 2012-01-10 -> birthday ALREADY occurred in 2035 -> max(18, 23) = 23
        age_p2, _ = calculate_character_age(now, 2012, "JANUARY", 10, is_player=True, age_offset=18)
        self.assertEqual(age_p2, 23)

        # Vanilla LT NPC (age_offset=18): born 2028-01-01 in 2035 -> 18 + 7 = 25
        age_v, app_v = calculate_character_age(now, 2028, "JANUARY", 1, is_player=False, age_offset=18)
        self.assertEqual(age_v, 25)
        self.assertEqual(app_v, 25)

        # Fork NPC (age_offset=3): year 2023, born 2000 -> 3 + 23 = 26, diff=+2 -> apparent 28
        fork_now = datetime(2023, 6, 1, 0, 0)
        age_f, app_f = calculate_character_age(
            fork_now, 2000, "JANUARY", 1, is_player=False, age_appearance_difference=2, age_offset=3
        )
        self.assertEqual(age_f, 26)
        self.assertEqual(app_f, 28)

        # Apparent age absolute override & lower clamping to age_offset
        age4, app_age4 = calculate_character_age(
            now, 1990, "MAY", 1, is_player=True, age_appearance_absolute=30, age_offset=18
        )
        self.assertEqual(age4, 44)
        self.assertEqual(app_age4, 30)

        _, app_clamped = calculate_character_age(
            now, 2028, "JANUARY", 1, is_player=False, age_appearance_absolute=1, age_offset=18
        )
        self.assertEqual(app_clamped, 18)

        # Full XML <coreInfo><date .../></coreInfo> parsing check with default (18) and fork (3) offsets
        sample_npc = (ROOT / "examples" / "sample_npc.xml").read_text(encoding="utf-8")
        full_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<game>\n'
            '  <coreInfo id="101" version="0.4.11.9">\n'
            '    <date dayOfMonth="21" hour="0" minute="0" month="1" year="2035"/>\n'
            '  </coreInfo>\n'
            f'{sample_npc}\n'
            '</game>\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "AutoSave_Date.xml"
            p.write_text(full_xml, encoding="utf-8")
            parsed_default = parse_save_file(p)
            parsed_fork = parse_save_file(p, age_offset=3)
            parsed_zero = parse_save_file(p, age_offset=0)
        self.assertEqual(parsed_default.game_date, "2035-01-21")
        # EnforcerPatrol born 2013-06-25 -> raw 21 on 2035-01-21
        self.assertEqual(parsed_default.characters[0].age, 39)  # 18 + 21
        self.assertEqual(parsed_default.characters[0].apparent_age, 39)
        self.assertEqual(parsed_fork.characters[0].age, 24)  # 3 + 21
        self.assertEqual(parsed_fork.characters[0].apparent_age, 24)
        self.assertEqual(parsed_zero.characters[0].age, 21)  # 0 + 21

    def test_read_min_age_from_properties_xml(self) -> None:
        from app.save_parser import read_min_age_from_properties

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Missing properties.xml
            res_missing = read_min_age_from_properties(root)
            self.assertEqual(res_missing.status, "missing_file")
            self.assertIsNone(res_missing.min_age)

            data_dir = root / "data"
            data_dir.mkdir()
            prop = data_dir / "properties.xml"

            # 2. properties.xml exists without <minAge>
            prop.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<properties><settings><fontSize value="18"/></settings></properties>\n',
                encoding="utf-8",
            )
            res_no_tag = read_min_age_from_properties(root)
            self.assertEqual(res_no_tag.status, "missing_tag")
            self.assertIsNone(res_no_tag.min_age)

            # 3. properties.xml with <minAge value="3"/>
            prop.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<properties><settings><fontSize value="18"/><minAge value="3"/></settings></properties>\n',
                encoding="utf-8",
            )
            res_found = read_min_age_from_properties(root)
            self.assertEqual(res_found.status, "found")
            self.assertEqual(res_found.min_age, 3)

            # 4. Malformed XML
            prop.write_text("<properties><settings><minAge value='abc'/></settings></properties>", encoding="utf-8")
            res_err = read_min_age_from_properties(root)
            self.assertEqual(res_err.status, "parse_error")


if __name__ == "__main__":
    unittest.main()
