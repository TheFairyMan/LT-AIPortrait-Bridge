"""Unit tests for penis/vagina parsing and clothing coverage/displacement visibility gating."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, DEFAULT_BASE_PROMPT
from app.models import CharacterRecord, ClothingItem, StylePreset
from app.prompt_builder import (
    build_direct_prompt,
    build_disambiguation_summary,
    build_llm_messages,
    check_genital_visibility,
)
from app.save_parser import parse_save_file


def _style(key: str) -> StylePreset:
    for raw in BUILTIN_STYLES:
        if raw["key"] == key:
            return StylePreset.from_dict(raw)
    raise KeyError(key)


class TestGenitalsAndDisplacement(unittest.TestCase):
    def test_sample_npc_penis_only_and_covered(self) -> None:
        sample_npc = (ROOT / "examples" / "sample_npc.xml").read_text(encoding="utf-8")
        full_xml = f'<game><coreInfo id="1" version="0.4.11.9"/>{sample_npc}</game>'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "save.xml"
            p.write_text(full_xml, encoding="utf-8")
            npc = parse_save_file(p).characters[0]

        self.assertTrue(npc.has_penis)
        self.assertFalse(npc.has_vagina)
        self.assertEqual(npc.penis_type, "HUMAN")
        self.assertEqual(npc.penis_size_cm, 14)
        self.assertEqual(npc.testicle_count, 2)
        self.assertFalse(npc.testicles_internal)

        # Equipped briefs & slacks -> covered!
        vis = check_genital_visibility(npc)
        self.assertFalse(vis.penis_exposed)
        self.assertGreaterEqual(len(vis.penis_blockers), 1)

        # Even with toggle ON, covered penis MUST NOT appear in direct or LLM prompts.
        direct = build_direct_prompt(npc, _style("danbooru_tags"), include_exposed_genitals=True)
        self.assertNotIn("penis", direct.lower())
        _, usr = build_llm_messages(npc, DEFAULT_BASE_PROMPT, _style("natural_english"), include_exposed_genitals=True)
        self.assertNotIn("penis", usr.lower())
        self.assertIn("covered / not exposed", usr.lower())

    def test_rose_vagina_only_and_covered(self) -> None:
        rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]
        self.assertFalse(rose.has_penis)
        self.assertTrue(rose.has_vagina)
        self.assertEqual(rose.vagina_type, "CAT_MORPH")

        vis = check_genital_visibility(rose)
        self.assertFalse(vis.vagina_exposed)
        direct = build_direct_prompt(rose, _style("natural_english"), include_exposed_genitals=True)
        self.assertNotIn("vagina", direct.lower())

    def test_xml_displacement_list_parsing(self) -> None:
        xml = """
        <game>
          <coreInfo id="2" version="0.4.11.9"/>
          <NPC>
            <character>
              <core><id value="7,TestHerm"/><name nameFeminine="Alex" nameMasculine="Alex" nameAndrogynous="Alex"/><genderIdentity value="F_P_V_B_HERMAPHRODITE"/></core>
              <body>
                <bodyCore subspecies="WOLF_MORPH" femininity="70" height="170" bodySize="45" muscle="40"/>
                <penis type="WOLF_MORPH" size="22" girth="5" pierced="true">
                  <mod>KNOTTED</mod>
                </penis>
                <testicles numberOfTesticles="2" testicleSize="3" internal="false"/>
                <vagina type="WOLF_MORPH" labiaSize="3" clitSize="6" pierced="false"/>
              </body>
              <characterInventory>
                <clothingEquipped>
                  <clothing id="pants" name="jeans" slotEquippedTo="LEG" sealed="false" isDirty="false">
                    <displacedList><displacementType value="PULLS_DOWN"/></displacedList>
                  </clothing>
                  <clothing id="panties" name="lace panties" slotEquippedTo="GROIN" sealed="false" isDirty="false">
                    <displacedList><displacementType value="SHIFTS_ASIDE"/></displacedList>
                  </clothing>
                </clothingEquipped>
              </characterInventory>
            </character>
          </NPC>
        </game>
        """
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "herm.xml"
            p.write_text(xml, encoding="utf-8")
            herm = parse_save_file(p).characters[0]

        self.assertTrue(herm.has_penis and herm.has_vagina)
        self.assertEqual(herm.penis_mods, ["KNOTTED"])
        self.assertTrue(herm.penis_pierced)
        self.assertEqual(herm.equipped_clothing[0].displaced_types, ["PULLS_DOWN"])
        self.assertEqual(herm.equipped_clothing[1].displaced_types, ["SHIFTS_ASIDE"])

        # Both covering layers displaced -> BOTH penis & vagina exposed!
        vis = check_genital_visibility(herm)
        self.assertTrue(vis.penis_exposed)
        self.assertTrue(vis.vagina_exposed)

        # Toggle OFF -> still omitted!
        direct_off = build_direct_prompt(herm, _style("danbooru_tags"), include_exposed_genitals=False)
        self.assertNotIn("penis", direct_off.lower())
        self.assertNotIn("vagina", direct_off.lower())

        # Toggle ON -> direct prompt omits raw cm, LLM message includes (ref: ... cm)!
        direct_on = build_direct_prompt(herm, _style("danbooru_tags"), include_exposed_genitals=True)
        self.assertIn("exposed large thick wolf knotted penis (pierced)", direct_on.lower())
        self.assertIn("large testicles", direct_on.lower())
        self.assertIn("exposed wolf vagina with large labia and large clitoris", direct_on.lower())
        self.assertNotIn("cm", direct_on.lower())

        sys_msg, usr_msg = build_llm_messages(herm, DEFAULT_BASE_PROMPT, _style("natural_english"), include_exposed_genitals=True)
        self.assertIn("ref: 22 cm", usr_msg)
        self.assertIn("ref: 6 cm", usr_msg)
        self.assertIn("shifted aside", usr_msg.lower())
        self.assertIn("pulled down", usr_msg.lower())
        self.assertIn("only if explicitly listed", sys_msg.lower())

        summary = build_disambiguation_summary(herm)
        self.assertIn("Penis: exposed", summary)
        self.assertIn("Vagina: exposed", summary)

    def test_partial_displacement_and_single_organ_slot(self) -> None:
        char = CharacterRecord(
            char_id="10,Dual",
            source_tag="NPC",
            has_penis=True,
            penis_type="HUMAN",
            penis_size_cm=15,
            penis_girth=3,
            testicle_count=2,
            testicle_size=2,
            testicles_internal=True,  # internal -> hidden!
            has_vagina=True,
            vagina_type="HUMAN",
            equipped_clothing=[
                ClothingItem(item_id="jeans", name="jeans", slot="LEG", displaced_types=["PULLS_DOWN"]),
                ClothingItem(item_id="briefs", name="briefs", slot="GROIN"),  # NOT displaced
            ],
        )
        # Underwear still blocks BOTH even though jeans are pulled down.
        vis = check_genital_visibility(char)
        self.assertFalse(vis.penis_exposed)
        self.assertFalse(vis.vagina_exposed)

        # Replace with dedicated PENIS slot sleeve only -> penis covered, vagina exposed!
        char.equipped_clothing = [
            ClothingItem(item_id="sleeve", name="chastity cage", slot="PENIS"),
        ]
        vis2 = check_genital_visibility(char)
        self.assertFalse(vis2.penis_exposed)
        self.assertTrue(vis2.vagina_exposed)

        # Completely nude -> internal testicles omitted
        char.equipped_clothing = []
        direct = build_direct_prompt(char, _style("danbooru_tags"), include_exposed_genitals=True)
        self.assertIn("exposed average-sized penis", direct.lower())
        self.assertIn("exposed vagina", direct.lower())
        self.assertNotIn("testicle", direct.lower())

    def test_custom_clothes_visibility_gating(self) -> None:
        char = CharacterRecord(
            char_id="11,Custom",
            source_tag="NPC",
            has_penis=True,
            penis_type="HUMAN",
            penis_size_cm=16,
            penis_girth=3,
        )
        clothed_vis = check_genital_visibility(char, clothing_mode="custom", custom_clothes="red evening dress")
        self.assertFalse(clothed_vis.penis_exposed)

        nude_vis = check_genital_visibility(char, clothing_mode="custom", custom_clothes="nude portrait")
        self.assertTrue(nude_vis.penis_exposed)


if __name__ == "__main__":
    unittest.main()
