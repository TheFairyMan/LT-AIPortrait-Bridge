"""Unit tests for slime/material handling, non-verbatim gender phrasing, Race Prompts tab, and weapons toggle."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, ConfigStore, DEFAULT_BASE_PROMPT
from app.models import RacePromptEntry, StylePreset
from app.prompt_builder import (
    build_direct_prompt,
    build_llm_messages,
    extract_prompt_sections,
    find_matching_race_prompts,
)
from app.save_parser import parse_save_file


def _style(key: str) -> StylePreset:
    for raw in BUILTIN_STYLES:
        if raw["key"] == key:
            return StylePreset.from_dict(raw)
    raise KeyError(key)


class TestSlimeGenderRaceAndWeapons(unittest.TestCase):
    def test_no_redundant_gender_phrases_in_direct_or_core_identity(self) -> None:
        rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]
        sec = extract_prompt_sections(rose)
        core_text = ", ".join(sec.core_identity).lower()
        self.assertNotIn("feminine female", core_text)
        self.assertNotIn("masculine female", core_text)
        self.assertNotIn("feminine male", core_text)

        direct = build_direct_prompt(rose, _style("natural_english"))
        self.assertNotIn("feminine female", direct.lower())

        sys_msg, usr_msg = build_llm_messages(rose, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("Gender/Presentation Context", usr_msg)
        self.assertIn("do not output", sys_msg.lower())

    def test_laura_kelly_slime_colour_and_no_conflicting_skin_or_fur(self) -> None:
        nadeko_path = ROOT / "examples" / "AutoSave_Nadeko.xml"
        if not nadeko_path.exists():
            self.skipTest("examples/AutoSave_Nadeko.xml not present")
        parsed = parse_save_file(nadeko_path, include_player=False)
        laura = next((c for c in parsed.characters if c.char_id == "241,SlaveForSale"), None)
        self.assertIsNotNone(laura)
        self.assertEqual(laura.body_material, "SLIME")
        self.assertEqual(laura.subspecies, "SLIME")

        direct = build_direct_prompt(laura, _style("danbooru_tags")).lower()
        self.assertIn("pink gooey slime body", direct)
        self.assertIn("pink gooey slime", direct)
        self.assertIn("pink slime eyes", direct)
        # Conflicting base skin/fur/hair/eye template colours MUST NOT override slime.
        self.assertNotIn("dark skin", direct)
        self.assertNotIn("rabbit fur", direct)
        self.assertNotIn("dark brown and black", direct)
        self.assertNotIn("brown eyes", direct)

    def test_race_prompts_flexible_matching_and_toggle(self) -> None:
        entries = [
            # Default entry: LLM-only
            RacePromptEntry(race_key="slime", prompt_snippet="slime llm guide", enabled=True),
            # Separate Direct-only entry for the same race
            RacePromptEntry(
                race_key="SLIME",
                prompt_snippet="translucent glossy slime",
                enabled=True,
                include_in_llm=False,
                include_in_direct=True,
            ),
            # Cat-morph: LLM-only by default
            RacePromptEntry(race_key="cat-morph", prompt_snippet="feline whiskers guide", enabled=True),
            # Cat-morph: Direct-only
            RacePromptEntry(
                race_key="CAT_MORPH",
                prompt_snippet="cat whiskers direct",
                enabled=True,
                include_in_llm=False,
                include_in_direct=True,
            ),
            RacePromptEntry(race_key="FOX_MORPH", prompt_snippet="disabled snippet", enabled=False),
        ]
        self.assertEqual([e.prompt_snippet for e in find_matching_race_prompts("SLIME", entries, "llm")], ["slime llm guide"])
        self.assertEqual([e.prompt_snippet for e in find_matching_race_prompts("SLIME", entries, "direct")], ["translucent glossy slime"])
        self.assertEqual(len(find_matching_race_prompts("FOX_MORPH", entries)), 0)

        rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]
        direct_on = build_direct_prompt(
            rose, _style("danbooru_tags"), race_prompts=entries, race_prompts_enabled=True
        )
        self.assertIn("cat whiskers direct", direct_on)
        self.assertNotIn("feline whiskers guide", direct_on)

        direct_off = build_direct_prompt(
            rose, _style("danbooru_tags"), race_prompts=entries, race_prompts_enabled=False
        )
        self.assertNotIn("cat whiskers direct", direct_off)

        _, usr_on = build_llm_messages(
            rose, DEFAULT_BASE_PROMPT, _style("natural_english"), race_prompts=entries, race_prompts_enabled=True
        )
        self.assertIn("Race Prompt Guide(s)", usr_on)
        self.assertIn("feline whiskers guide", usr_on)
        self.assertNotIn("cat whiskers direct", usr_on)

    def test_equipped_weapons_toggle(self) -> None:
        rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]
        self.assertIn("feather duster", rose.equipped_weapons)

        direct_off = build_direct_prompt(rose, _style("danbooru_tags"), include_equipped_weapons=False)
        self.assertNotIn("feather duster", direct_off.lower())

        direct_on = build_direct_prompt(rose, _style("danbooru_tags"), include_equipped_weapons=True)
        self.assertIn("holding feather duster", direct_on.lower())

        _, usr_off = build_llm_messages(rose, DEFAULT_BASE_PROMPT, _style("natural_english"), include_equipped_weapons=False)
        self.assertNotIn("feather duster", usr_off.lower())

        _, usr_on = build_llm_messages(rose, DEFAULT_BASE_PROMPT, _style("natural_english"), include_equipped_weapons=True)
        self.assertIn("Equipped Weapons", usr_on)
        self.assertIn("feather duster", usr_on.lower())

    def test_modded_subspecies_and_body_part_formatting(self) -> None:
        from app.lt_enums import format_subspecies
        from app.models import BodyCovering, CharacterRecord

        self.assertEqual(format_subspecies("WarWar_alraune_subspecies_alraune"), "alraune")
        self.assertEqual(format_subspecies("GURETO_nomu_subspecies_nomu"), "nomu")
        self.assertEqual(format_subspecies("dsg_bear_subspecies_bear"), "bear")
        self.assertEqual(format_subspecies("innoxia_wolf_subspecies_arctic"), "arctic wolf")
        self.assertEqual(format_subspecies("innoxia_raptor_subspecies_falcon"), "falcon raptor")
        self.assertEqual(format_subspecies("WarWar_alraune_ear"), "alraune")
        self.assertEqual(format_subspecies("dsg_dragon_tail"), "dragon")

        # Modded racial *_SKIN covering (e.g. WarWar alraune green skin) beats leftover HUMAN skin
        alraune = CharacterRecord(
            char_id="120,Alraune",
            source_tag="NPC",
            subspecies="WarWar_alraune_subspecies_alraune",
            torso_type="WarWar_alraune_torso",
            eye_type="WarWar_alraune_eye",
            hair_type="WarWar_alraune_hair",
            hair_length_cm=25,
            coverings={
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_LIGHT"),
                "WARWAR_ALRAUNE_SKIN": BodyCovering(covering_type="WARWAR_ALRAUNE_SKIN", c1="COVERING_GREEN"),
                "WARWAR_ALRAUNE_HAIR": BodyCovering(covering_type="WARWAR_ALRAUNE_HAIR", c1="COVERING_GREEN_DARK"),
                "WARWAR_ALRAUNE_EYE": BodyCovering(covering_type="WARWAR_ALRAUNE_EYE", c1="EYE_AMBER", modifier="EYE", pattern="EYE_IRISES"),
            },
        )
        prompt = build_direct_prompt(alraune, _style("danbooru_tags")).lower()
        self.assertIn("green skin", prompt)
        self.assertNotIn("light skin", prompt)
        self.assertIn("dark green", prompt)
        self.assertIn("amber eyes", prompt)

    def test_race_prompts_tab_and_weapon_checkbox_ui(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.ui.main_window import MainWindow
        from app.ui.settings_dialog import SettingsDialog

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(settings_path=Path(tmp) / "settings.json")
            dlg = SettingsDialog(store)
            tab_names = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
            self.assertIn("Race Prompts", tab_names)
            self.assertIn("Prompt & Styles", tab_names)

            dlg._add_race_prompt()
            self.assertTrue(dlg.race_llm_chk.isChecked())
            self.assertFalse(dlg.race_direct_chk.isChecked())
            dlg.race_key_edit.setText("SLIME")
            dlg.race_label_edit.setText("Slime Girl")
            dlg.race_snippet_edit.setPlainText("translucent glossy slime skin")
            dlg.race_direct_chk.setChecked(True)
            dlg._on_save()

            reloaded = ConfigStore(settings_path=Path(tmp) / "settings.json")
            saved = reloaded.get_race_prompts()
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].race_key, "SLIME")
            self.assertEqual(saved[0].prompt_snippet, "translucent glossy slime skin")
            self.assertTrue(saved[0].include_in_llm)
            self.assertTrue(saved[0].include_in_direct)

            win = MainWindow(reloaded)
            self.assertEqual(win.include_genitals_chk.text(), "Include Exposed Genitals in Prompts")
            self.assertEqual(win.include_weapons_chk.text(), "Include Equipped Weapons")
            self.assertFalse(win.include_weapons_chk.isChecked())
            dlg.close()
            win.close()


if __name__ == "__main__":
    unittest.main()
