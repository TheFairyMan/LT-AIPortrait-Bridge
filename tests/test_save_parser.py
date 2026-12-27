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
        # Born 2012-03-05 -> birthday NOT yet occurred in 2035 -> 22
        age, app_age = calculate_character_age(now, 2012, "MARCH", 5)
        self.assertEqual(age, 22)
        self.assertEqual(app_age, 22)

        # Born 2012-01-10 -> birthday ALREADY occurred in 2035 -> 23
        age2, _ = calculate_character_age(now, 2012, "JANUARY", 10)
        self.assertEqual(age2, 23)

        # Older LT NPC MINIMUM_AGE offset: born 2028 in 2035 save -> raw 7 -> 18 + 7 = 25
        age3, _ = calculate_character_age(now, 2028, "JANUARY", 1)
        self.assertEqual(age3, 25)

        # Apparent age overrides
        age4, app_age4 = calculate_character_age(
            now, 1990, "MAY", 1, age_appearance_absolute=30
        )
        self.assertEqual(age4, 44)
        self.assertEqual(app_age4, 30)

        # Full XML <coreInfo><date .../></coreInfo> parsing check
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
            parsed = parse_save_file(p)
        self.assertEqual(parsed.game_date, "2035-01-21")
        # EnforcerPatrol born 2013-06-25 -> 21 on 2035-01-21
        self.assertEqual(parsed.characters[0].age, 21)
        self.assertEqual(parsed.characters[0].apparent_age, 21)


if __name__ == "__main__":
    unittest.main()
