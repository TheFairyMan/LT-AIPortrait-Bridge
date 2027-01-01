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
    analyze_clothing_visibility,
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

        # Toggle ON -> direct prompt separates organ/size/species without 'exposed ' prefix and omits raw cm;
        # LLM message includes trailing (ref: ... cm)!
        direct_on = build_direct_prompt(herm, _style("danbooru_tags"), include_exposed_genitals=True)
        self.assertIn("full-package futanari", direct_on.lower())
        self.assertIn("penis, large penis, thick penis, wolf penis, knotted penis, pierced penis", direct_on.lower())
        self.assertIn("large testicles", direct_on.lower())
        self.assertIn("pussy, wolf pussy, large labia, large clitoris", direct_on.lower())
        self.assertNotIn("exposed penis", direct_on.lower())
        self.assertNotIn("exposed vagina", direct_on.lower())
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

        # Completely nude -> internal testicles omitted, clean separated tags + bare stomach/navel
        char.equipped_clothing = []
        direct = build_direct_prompt(char, _style("danbooru_tags"), include_exposed_genitals=True)
        self.assertIn("penis, average-sized penis", direct.lower())
        self.assertIn("pussy", direct.lower())
        self.assertIn("bare stomach, navel", direct.lower())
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

    def test_concealed_clothing_excluded_from_direct_and_marked_reference_in_llm(self) -> None:
        # Rose: Maid's dress covers fullcup bra & v-string panties; stockings/heels/collar stay visible
        rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]
        vis = analyze_clothing_visibility(rose)
        visible_names = {item.display_name.lower() for item in vis.visible_items}
        covered_names = {item.display_name.lower() for item, _ in vis.covered_items}

        self.assertIn("maid's dress", visible_names)
        self.assertIn("maid's stockings", visible_names)
        self.assertIn("bell collar", visible_names)
        self.assertIn("fullcup bra", covered_names)
        self.assertIn("v-string panties", covered_names)

        direct = build_direct_prompt(rose, _style("danbooru_tags")).lower()
        self.assertIn("maid's dress", direct)
        self.assertIn("maid's stockings", direct)
        self.assertNotIn("fullcup bra", direct)
        self.assertNotIn("v-string panties", direct)

        _, usr = build_llm_messages(rose, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("Covered / Concealed Underlayers (reference only", usr)
        self.assertIn("[CHEST] black fullcup bra (covered by [TORSO_UNDER] Maid's dress)", usr)
        self.assertIn("[GROIN] black v-string panties (covered by [TORSO_UNDER] Maid's dress)", usr)
        # Main clothing line itself should not list the covered bra/panties as visible
        cloth_line = next(line for line in usr.splitlines() if line.startswith("4. Clothing"))
        self.assertNotIn("fullcup bra", cloth_line.lower())
        self.assertNotIn("v-string panties", cloth_line.lower())

        summary = build_disambiguation_summary(rose)
        self.assertIn("fullcup bra", summary)
        self.assertIn("covered by [TORSO_UNDER] Maid's dress", summary)

        # Constable Vandenberg: slacks cover briefs & socks, shirt remains visible under stabproof vest
        sample_npc = (ROOT / "examples" / "sample_npc.xml").read_text(encoding="utf-8")
        full_xml = f'<game><coreInfo id="1" version="0.4.11.9"/>{sample_npc}</game>'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "save.xml"
            p.write_text(full_xml, encoding="utf-8")
            npc = parse_save_file(p).characters[0]

        npc_vis = analyze_clothing_visibility(npc)
        npc_visible = {item.display_name.lower() for item in npc_vis.visible_items}
        npc_covered = {item.display_name.lower() for item, _ in npc_vis.covered_items}
        self.assertIn("enforcer's long-sleeved shirt", npc_visible)
        self.assertIn("stabproof vest", npc_visible)
        self.assertIn("enforcer's slacks", npc_visible)
        self.assertIn("briefs", npc_covered)
        self.assertIn("socks", npc_covered)

    def test_displacement_and_transparency_expose_inner_layers_and_extra_blocked_parts(self) -> None:
        # Unbuttoned shirt reveals bra; unzipped trousers reveal briefs while keeping socks covered
        char = CharacterRecord(
            char_id="12,Layers",
            source_tag="NPC",
            equipped_clothing=[
                ClothingItem(item_id="shirt", name="button-up shirt", slot="TORSO_UNDER", displaced_types=["UNBUTTONS"]),
                ClothingItem(item_id="bra", name="lace bra", slot="CHEST", colours=["CLOTHING_RED"]),
                ClothingItem(item_id="pants", name="dress trousers", slot="LEG", displaced_types=["UNZIPS"]),
                ClothingItem(item_id="briefs", name="silk briefs", slot="GROIN", colours=["CLOTHING_BLACK"]),
                ClothingItem(item_id="socks", name="dress socks", slot="SOCK", colours=["CLOTHING_BLACK"]),
            ],
        )
        vis = analyze_clothing_visibility(char)
        visible_names = {item.display_name.lower() for item in vis.visible_items}
        covered_names = {item.display_name.lower() for item, _ in vis.covered_items}

        self.assertIn("lace bra", visible_names)
        self.assertIn("silk briefs", visible_names)
        self.assertIn("dress socks", covered_names)

        direct = build_direct_prompt(char, _style("danbooru_tags")).lower()
        self.assertIn("red lace bra", direct)
        self.assertIn("black silk briefs", direct)
        self.assertNotIn("dress socks", direct)

        _, usr = build_llm_messages(char, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("visible under unbuttoned button-up shirt", usr.lower())
        self.assertIn("visible under unzipped dress trousers", usr.lower())

        # Sheer/transparent top does not conceal bra; crop top leaves stomach corset visible
        sheer_char = CharacterRecord(
            char_id="13,Sheer",
            source_tag="NPC",
            equipped_clothing=[
                ClothingItem(item_id="top", name="sheer blouse", slot="TORSO_UNDER"),
                ClothingItem(item_id="bra", name="satin bra", slot="CHEST"),
            ],
        )
        self.assertEqual(len(analyze_clothing_visibility(sheer_char).covered_items), 0)

        crop_char = CharacterRecord(
            char_id="14,Crop",
            source_tag="NPC",
            equipped_clothing=[
                ClothingItem(item_id="top", name="cropped t-shirt", slot="TORSO_UNDER"),
                ClothingItem(item_id="bra", name="sports bra", slot="CHEST"),
                ClothingItem(item_id="corset", name="underbust corset", slot="STOMACH"),
            ],
        )
        crop_vis = analyze_clothing_visibility(crop_char)
        self.assertIn("underbust corset", {i.display_name.lower() for i in crop_vis.visible_items})
        self.assertIn("sports bra", {i.display_name.lower() for i, _ in crop_vis.covered_items})

        # XML <extraBlockedParts> conceals listed slots
        xml = """
        <game>
          <coreInfo id="3" version="0.4.11.9"/>
          <NPC>
            <character>
              <core><id value="15,Extra"/><name nameFeminine="Eva" nameMasculine="Eva" nameAndrogynous="Eva"/></core>
              <body><bodyCore subspecies="HUMAN" femininity="80" height="165"/></body>
              <characterInventory>
                <extraBlockedParts>
                  <blockedParts>
                    <concealedSlots values="CONCEALED_GROIN"/>
                  </blockedParts>
                </extraBlockedParts>
                <clothingEquipped>
                  <clothing id="panties" name="lace panties" slotEquippedTo="GROIN" sealed="false" isDirty="false"/>
                </clothingEquipped>
              </characterInventory>
            </character>
          </NPC>
        </game>
        """
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "extra.xml"
            p.write_text(xml, encoding="utf-8")
            extra_npc = parse_save_file(p).characters[0]

        self.assertIn("GROIN", extra_npc.extra_concealed_slots)
        self.assertEqual(len(analyze_clothing_visibility(extra_npc).covered_items), 1)


if __name__ == "__main__":
    unittest.main()
