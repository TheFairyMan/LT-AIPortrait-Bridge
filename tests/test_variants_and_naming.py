"""Unit tests for LT portrait naming, gallery tabs, variant workflows, stomach/futanari/doll prompts."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtWidgets import QApplication, QDialog

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, ConfigStore, DEFAULT_BASE_PROMPT
from app.models import CharacterRecord, ClothingItem, ParsedSave, StylePreset
from app.png_metadata import GenerationMetadata
from app.portrait_manager import (
    classify_portrait_filename,
    determine_portrait_filename_parts,
    list_character_portraits,
    resolve_character_portrait_dir,
    save_portrait_bytes,
)
from app.prompt_builder import (
    build_direct_prompt,
    build_disambiguation_summary,
    build_llm_messages,
    build_llm_variant_rewrite_messages,
    character_has_body_clothing,
    strip_quality_from_prompt,
)
from app.save_parser import parse_save_file
from app.ui.main_window import MainWindow
from app.ui.prompt_review_dialog import CustomOutfitPromptDialog, PromptReviewDialog


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _style(key: str) -> StylePreset:
    for s in BUILTIN_STYLES:
        if s["key"] == key:
            return StylePreset.from_dict(s)
    raise KeyError(key)


def _tiny_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color=(60, 120, 180)).save(buf, format="PNG")
    return buf.getvalue()


class TestFutanariStomachAndDollPrompts(unittest.TestCase):
    def test_futanari_separated_tags_and_bare_stomach_rule(self) -> None:
        futa = CharacterRecord(
            char_id="68,DominionAlleywayAttacker",
            source_tag="NPC",
            name_feminine="Scarlet",
            surname="Reynolds",
            subspecies="RAT_MORPH",
            gender_identity="F_P_V_B_FUTANARI",
            femininity=85,
            height_cm=118,
            breast_size=2,
            has_penis=True,
            penis_type="HUMAN",
            penis_size_cm=7,
            penis_girth=3,
            testicle_count=2,
            testicles_internal=True,
            has_vagina=True,
            vagina_type="HUMAN",
            torso_type="HUMAN",
            leg_type="HUMAN",
            equipped_clothing=[],
        )
        direct_tags = build_direct_prompt(futa, _style("danbooru_tags"), include_exposed_genitals=True).lower()
        self.assertIn("full-package futanari", direct_tags)
        self.assertIn("penis, small penis", direct_tags)
        self.assertIn("pussy", direct_tags)
        self.assertIn("bare stomach", direct_tags)
        self.assertIn("navel", direct_tags)
        self.assertIn("barefoot", direct_tags)
        self.assertNotIn("exposed penis", direct_tags)
        self.assertNotIn("exposed vagina", direct_tags)

        sys_msg, usr_msg = build_llm_messages(
            futa, DEFAULT_BASE_PROMPT, _style("danbooru_tags"), include_exposed_genitals=True
        )
        self.assertIn("Exposed Torso / Stomach Rule", usr_msg)
        self.assertIn("bare stomach", usr_msg)
        self.assertIn("full-package futanari", usr_msg)
        self.assertIn("small penis (ref: 7 cm)", usr_msg)
        self.assertIn("Do NOT compress genitals", usr_msg)
        self.assertIn("full-package futanari", sys_msg)

    def test_doll_genitalless_smooth_crotch_and_flat_chest(self) -> None:
        doll = CharacterRecord(
            char_id="99,Doll",
            source_tag="NPC",
            name_feminine="Porcelain Doll",
            subspecies="DOLL",
            gender_identity="N_NEUTER",
            femininity=75,
            height_cm=158,
            breast_size=0,
            has_penis=False,
            has_vagina=False,
            equipped_clothing=[],
        )
        direct_tags = build_direct_prompt(doll, _style("danbooru_tags"), include_exposed_genitals=True).lower()
        self.assertIn("smooth crotch", direct_tags)
        self.assertIn("featureless crotch", direct_tags)
        self.assertIn("no genitals", direct_tags)
        self.assertIn("ken doll anatomy", direct_tags)
        self.assertIn("flat smooth chest, no breasts, nippleless", direct_tags)

        _, usr_msg = build_llm_messages(
            doll, DEFAULT_BASE_PROMPT, _style("danbooru_tags"), include_exposed_genitals=True
        )
        self.assertIn("UNCOVERED DOLL/GENITALLESS", usr_msg)
        self.assertIn("ken doll anatomy", usr_msg)

        summary = build_disambiguation_summary(doll)
        self.assertIn("Doll / Genitalless", summary)

        # Doll WITH breasts keeps its breast description while still having smooth crotch
        doll_busty = CharacterRecord(
            char_id="100,DollBusty",
            source_tag="NPC",
            name_feminine="Busty Doll",
            subspecies="DOLL",
            gender_identity="F_B_NEUTER",
            femininity=85,
            breast_size=5,
            has_penis=False,
            has_vagina=False,
            equipped_clothing=[],
        )
        busty_tags = build_direct_prompt(doll_busty, _style("danbooru_tags"), include_exposed_genitals=True).lower()
        self.assertNotIn("nippleless", busty_tags)
        self.assertIn("smooth crotch", busty_tags)

    def test_scarlet_reynolds_from_sample_quicksave_if_present(self) -> None:
        save_path = ROOT / "examples" / "QuickSave_Kotaro.xml"
        if not save_path.exists():
            self.skipTest("examples/QuickSave_Kotaro.xml not present")
        parsed = parse_save_file(save_path)
        scarlet = next((c for c in parsed.characters if c.char_id == "68,DominionAlleywayAttacker"), None)
        self.assertIsNotNone(scarlet)
        direct = build_direct_prompt(scarlet, _style("danbooru_tags"), include_exposed_genitals=True).lower()
        # Even if Scarlet has clothes in the save, making a naked copy yields clean futanari tags
        from app.prompt_builder import make_naked_character_copy

        naked_direct = build_direct_prompt(
            make_naked_character_copy(scarlet), _style("danbooru_tags"), include_exposed_genitals=True
        ).lower()
        self.assertIn("full-package futanari", naked_direct)
        self.assertIn("penis, small penis", naked_direct)
        self.assertIn("pussy", naked_direct)
        self.assertIn("bare stomach", naked_direct)
        self.assertIn("navel", naked_direct)
        self.assertTrue(bool(direct))


class TestLtNamingAndSorting(unittest.TestCase):
    def test_determine_portrait_filename_parts(self) -> None:
        self.assertEqual(
            determine_portrait_filename_parts("1girl, blue dress, standing", has_clothes=True, has_exposed_genitals=False),
            ("clothed", ""),
        )
        self.assertEqual(
            determine_portrait_filename_parts("1girl, naked, bare stomach, pussy", has_clothes=False, has_exposed_genitals=True),
            ("naked", ""),
        )
        self.assertEqual(
            determine_portrait_filename_parts("1girl, nude, pregnant, full body", has_clothes=False, has_exposed_genitals=True),
            ("naked", "#preg"),
        )
        self.assertEqual(
            determine_portrait_filename_parts("1girl, skirt lifted, penis, small penis", has_clothes=True, has_exposed_genitals=True),
            ("partial", ""),
        )
        self.assertEqual(
            determine_portrait_filename_parts("1girl, summer dress, pregnant", has_clothes=True, has_exposed_genitals=False),
            ("clothed", "#preg"),
        )

    def test_sequential_saving_classification_and_natural_numeric_sort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = save_portrait_bytes(_tiny_png_bytes(), root, "101", "7,Test", prefix="clothed")
            p2 = save_portrait_bytes(_tiny_png_bytes(), root, "101", "7,Test", prefix="clothed", tag_suffix="#preg")
            p3 = save_portrait_bytes(_tiny_png_bytes(), root, "101", "7,Test", prefix="partial")
            p4 = save_portrait_bytes(_tiny_png_bytes(), root, "101", "7,Test", prefix="naked")
            p5 = save_portrait_bytes(_tiny_png_bytes(), root, "101", "7,Test", prefix="naked", tag_suffix="#preg")

            self.assertEqual(p1.name, "clothed1.png")
            self.assertEqual(p2.name, "clothed2#preg.png")
            self.assertEqual(p3.name, "partial1.png")
            self.assertEqual(p4.name, "naked1.png")
            self.assertEqual(p5.name, "naked2#preg.png")

            # Add clothed10.png to verify natural numeric sort (clothed1, clothed2, clothed10)
            pdir = resolve_character_portrait_dir(root, "101", "7,Test")
            (pdir / "clothed10.png").write_bytes(_tiny_png_bytes())

            all_names = [p.name for p in list_character_portraits(pdir, category="all")]
            self.assertEqual(
                all_names,
                ["clothed1.png", "clothed2#preg.png", "clothed10.png", "partial1.png", "naked1.png", "naked2#preg.png"],
            )
            self.assertEqual([p.name for p in list_character_portraits(pdir, category="clothed")], ["clothed1.png", "clothed2#preg.png", "clothed10.png"])
            self.assertEqual([p.name for p in list_character_portraits(pdir, category="partial")], ["partial1.png"])
            self.assertEqual([p.name for p in list_character_portraits(pdir, category="naked")], ["naked1.png", "naked2#preg.png"])
            self.assertEqual(classify_portrait_filename("naked3#preg.png"), "naked")
            self.assertEqual(classify_portrait_filename("partial1.png"), "partial")
            self.assertEqual(classify_portrait_filename("portrait_20260101_001.png"), "clothed")


class TestVariantRewriteAndUi(unittest.TestCase):
    def test_strip_quality_and_variant_rewrite_messages(self) -> None:
        cleaned = strip_quality_from_prompt(
            "best quality, 1girl, red dress, standing, <lora:test:1.00>",
            "best quality",
        )
        self.assertEqual(cleaned, "1girl, red dress, standing")

        char = CharacterRecord(
            char_id="12,Hero",
            source_tag="NPC",
            name_feminine="Alice",
            subspecies="CAT_MORPH",
            gender_identity="F_V_B_FEMALE",
            has_vagina=True,
            vagina_type="HUMAN",
            equipped_clothing=[ClothingItem(item_id="d", name="blue dress", slot="TORSO_UNDER")],
        )
        self.assertTrue(character_has_body_clothing(char))

        sys_nude, usr_nude = build_llm_variant_rewrite_messages(
            char=char,
            reference_prompt="best quality, 1girl, cat-morph, blue dress, smiling, park background, <lora:foo:1.00>",
            variant_target="naked",
            base_prompt=DEFAULT_BASE_PROMPT,
            style=_style("danbooru_tags"),
            quality_style="best quality",
        )
        self.assertIn("NAKED / NUDE VARIANT", sys_nude)
        self.assertIn("Reference Positive Prompt", usr_nude)
        self.assertIn("park background", usr_nude)
        self.assertNotIn("<lora:foo:1.00>", usr_nude)
        self.assertIn("nude (no clothes equipped)", usr_nude)

        sys_cloth, usr_cloth = build_llm_variant_rewrite_messages(
            char=char,
            reference_prompt="1girl, cat-morph, naked, bare stomach, pussy, smiling, park background",
            variant_target="clothed",
            base_prompt=DEFAULT_BASE_PROMPT,
            style=_style("danbooru_tags"),
            clothing_mode="custom",
            custom_clothes="red kimono, obi",
        )
        self.assertIn("CLOTHED VARIANT", sys_cloth)
        self.assertIn("red kimono, obi", usr_cloth)

        # Head/neck-only accessories count as NO body clothing
        neck_only = CharacterRecord(
            char_id="13,NeckOnly",
            source_tag="NPC",
            equipped_clothing=[
                ClothingItem(item_id="c", name="gold necklace", slot="NECK"),
                ClothingItem(item_id="h", name="hairpin", slot="HAIR"),
                ClothingItem(item_id="hd", name="hat", slot="HEAD"),
            ],
        )
        self.assertFalse(character_has_body_clothing(neck_only))

    def test_custom_outfit_dialog_send_button_gating(self) -> None:
        _app()
        dlg = CustomOutfitPromptDialog("Alice")
        self.assertFalse(dlg.send_btn.isEnabled())
        dlg.outfit_edit.setText("   ")
        self.assertFalse(dlg.send_btn.isEnabled())
        dlg.outfit_edit.setText("white blouse, pleated skirt")
        self.assertTrue(dlg.send_btn.isEnabled())
        self.assertEqual(dlg.custom_outfit, "white blouse, pleated skirt")
        dlg.close()

    def test_gallery_tabs_dynamic_variant_button_and_direct_flows(self) -> None:
        _app()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ConfigStore(settings_path=root / "settings.json")
            cfg.data["game_folder"] = str(root)
            cfg.data["llm"]["enabled"] = False

            clothed_char = CharacterRecord(
                char_id="55,Alice",
                source_tag="NPC",
                name_feminine="Alice",
                subspecies="HUMAN",
                gender_identity="F_V_B_FEMALE",
                has_vagina=True,
                vagina_type="HUMAN",
                equipped_clothing=[ClothingItem(item_id="d", name="blue dress", slot="TORSO_UNDER")],
            )
            naked_char = CharacterRecord(
                char_id="56,NudeNPC",
                source_tag="NPC",
                name_feminine="Eve",
                subspecies="HUMAN",
                gender_identity="F_V_B_FEMALE",
                has_vagina=True,
                vagina_type="HUMAN",
                equipped_clothing=[ClothingItem(item_id="n", name="silver choker", slot="NECK")],
            )

            # Save clothed1.png, partial1.png, naked1.png with metadata for Alice
            meta_clothed = GenerationMetadata(
                positive_prompt="1girl, blue dress, park background",
                negative_prompt="bad hands",
                seed=777123,
                sampler="Euler a",
                scheduler="Karras",
                steps=28,
                cfg_scale=5.5,
                width=832,
                height=1216,
            )
            meta_naked = GenerationMetadata(
                positive_prompt="1girl, naked, bare stomach, pussy, park background",
                negative_prompt="bad hands",
                seed=888456,
                sampler="Euler a",
                scheduler="Karras",
                steps=28,
                cfg_scale=5.5,
                width=832,
                height=1216,
            )
            save_portrait_bytes(_tiny_png_bytes(), root, "900", "55,Alice", prefix="clothed", metadata=meta_clothed)
            save_portrait_bytes(_tiny_png_bytes(), root, "900", "55,Alice", prefix="partial", metadata=meta_clothed)
            save_portrait_bytes(_tiny_png_bytes(), root, "900", "55,Alice", prefix="naked", metadata=meta_naked)
            save_portrait_bytes(_tiny_png_bytes(), root, "900", "56,NudeNPC", prefix="naked", metadata=meta_naked)

            win = MainWindow(cfg)
            win._parsed_save = ParsedSave(
                save_path=root / "save.xml",
                game_id="900",
                game_version="0.4.11",
                characters=[clothed_char, naked_char],
            )
            win._apply_character_filter()

            # Default tab is All -> 3 portraits, first selected is clothed1.png -> Create Nude Variant
            self.assertEqual(win.gallery_tabs.currentIndex(), 0)
            self.assertEqual(win.gallery_list.count(), 3)
            self.assertEqual(win.variant_btn.text(), "Create Nude Variant")

            # Switch to Naked tab -> 1 portrait (naked1.png) -> button flips to Create Clothed Variant
            win.gallery_tabs.setCurrentIndex(3)
            self.assertEqual(win.gallery_list.count(), 1)
            self.assertEqual(win.variant_btn.text(), "Create Clothed Variant")

            # Switch back to Clothed tab -> button flips back to Create Nude Variant
            win.gallery_tabs.setCurrentIndex(1)
            self.assertEqual(win.gallery_list.count(), 1)
            self.assertEqual(win.variant_btn.text(), "Create Nude Variant")

            # Trigger Direct Mode "Create Nude Variant" on clothed1.png -> copies seed 777123 & produces nude prompt
            captured_review = {}

            def _fake_review(positive_prompt, negative_prompt=None, param_overrides=None, clothing_label_override=None, start_editing=False):
                captured_review["positive"] = positive_prompt
                captured_review["negative"] = negative_prompt
                captured_review["overrides"] = param_overrides
                captured_review["start_editing"] = start_editing

            with patch.object(win, "_show_prompt_review", side_effect=_fake_review):
                win._start_variant_workflow()

            self.assertEqual(captured_review["overrides"]["seed"], 777123)
            self.assertEqual(captured_review["negative"], "bad hands")
            self.assertIn("nude", captured_review["positive"].lower())
            self.assertNotIn("blue dress", captured_review["positive"].lower())

            # Select NudeNPC (only wears NECK choker) on Naked tab -> Direct Mode shows warning & opens edit mode
            win.char_list.setCurrentRow(1)
            win.gallery_tabs.setCurrentIndex(3)
            self.assertEqual(win.variant_btn.text(), "Create Clothed Variant")

            captured_review.clear()
            with patch("app.ui.main_window.QMessageBox.warning") as mock_warn, \
                 patch.object(win, "_show_prompt_review", side_effect=_fake_review):
                win._start_variant_workflow()
            mock_warn.assert_called_once()
            self.assertTrue(captured_review["start_editing"])
            self.assertEqual(captured_review["overrides"]["seed"], 888456)

            # LLM Mode on NudeNPC's naked1.png -> opens CustomOutfitPromptDialog & sends custom outfit rewrite
            win.llm_toggle.setChecked(True)
            captured_llm = {}

            class _FakeWorker:
                def __init__(self, llm_cfg, system_prompt, user_prompt, parent=None):
                    captured_llm["sys"] = system_prompt
                    captured_llm["usr"] = user_prompt
                    self.finished_prompt = type("Sig", (), {"connect": lambda *a: None})()
                    self.failed = type("Sig", (), {"connect": lambda *a: None})()

                def start(self):
                    captured_llm["started"] = True

            class _FakeOutfitDialog:
                DialogCode = QDialog.DialogCode

                def __init__(self, name, parent=None):
                    self.custom_outfit = "emerald evening gown"

                def exec(self):
                    return QDialog.DialogCode.Accepted

            with patch("app.ui.main_window.CustomOutfitPromptDialog", _FakeOutfitDialog), \
                 patch("app.ui.main_window.LlmRefineWorker", _FakeWorker):
                win._start_variant_workflow()

            self.assertTrue(captured_llm.get("started"))
            self.assertIn("CLOTHED VARIANT", captured_llm["sys"])
            self.assertIn("emerald evening gown", captured_llm["usr"])
            self.assertIn("park background", captured_llm["usr"])

            # Verify _start_image_generation passes LT filename prefix/tag cleanly without crashing
            captured_img = {}

            class _FakeImgWorker:
                def __init__(self, **kwargs):
                    captured_img.update(kwargs)
                    self.finished_image = type("Sig", (), {"connect": lambda *a: None})()
                    self.failed = type("Sig", (), {"connect": lambda *a: None})()

                def start(self):
                    captured_img["started"] = True

            win.char_list.setCurrentRow(0)  # Alice (clothed)
            with patch("app.ui.main_window.ImageGenWorker", _FakeImgWorker):
                win._start_image_generation("1girl, blue dress, standing", "lowres")
            self.assertTrue(captured_img.get("started"))
            self.assertEqual(captured_img["filename_prefix"], "clothed")
            self.assertEqual(captured_img["filename_tag_suffix"], "")

            captured_img.clear()
            with patch("app.ui.main_window.ImageGenWorker", _FakeImgWorker):
                win._start_image_generation("1girl, naked, pregnant, bare stomach", "lowres")
            self.assertEqual(captured_img["filename_prefix"], "naked")
            self.assertEqual(captured_img["filename_tag_suffix"], "#preg")

            win.close()


class TestDemonImpAngelAndModdedCoatParsing(unittest.TestCase):
    def test_demon_common_angel_skin_pattern_c2_and_parts(self) -> None:
        from app.models import BodyCovering
        from app.prompt_builder import extract_prompt_sections

        imp = CharacterRecord(
            char_id="307,ImpTest",
            source_tag="NPC",
            subspecies="IMP",
            body_material="FLESH",
            torso_type="DEMON_COMMON",
            face_type="DEMON_COMMON",
            ear_type="DEMON_COMMON",
            arm_type="DEMON_COMMON",
            arm_rows=2,
            leg_type="DEMON_COMMON",
            horn_type="ANTLERS",
            horn_length_cm=22,
            tail_type="DEMON_COMMON",
            tail_length=1.0,
            tail_girth=3,
            wing_type="DEMON_FEATHERED",
            wing_size=3,
            coverings={
                "DEMON_COMMON": BodyCovering("DEMON_COMMON", c1="SKIN_PINK", c2="SKIN_BLUE", modifier="SMOOTH", pattern="NONE"),
                "DEMON_FEATHER": BodyCovering("DEMON_FEATHER", c1="COVERING_BLACK", modifier="SMOOTH", pattern="NONE"),
                "HORSE_HAIR": BodyCovering("HORSE_HAIR", c1="COVERING_WHITE", c2="COVERING_BROWN", modifier="SHORT", pattern="NONE"),
                "ANTLER": BodyCovering("ANTLER", c1="COVERING_WHITE", c2="COVERING_BROWN", modifier="SMOOTH", pattern="NONE"),
            },
        )
        sec = extract_prompt_sections(imp)
        core_txt = ", ".join(sec.core_identity).lower()
        head_txt = ", ".join(sec.head_face).lower()
        body_txt = ", ".join(sec.body_build).lower()

        # Pink skin ONLY (pattern=NONE ignores c2=SKIN_BLUE), and no stray DEMON_FEATHER/HORSE_HAIR coat
        self.assertIn("pink skin", core_txt)
        self.assertNotIn("blue", core_txt)
        self.assertNotIn("feather", core_txt)
        self.assertNotIn("horse", core_txt)

        # Clean demon part labels & colours
        self.assertIn("pointed demon ears", head_txt)
        self.assertNotIn("demon common", head_txt)
        self.assertIn("long white antlers", head_txt)
        self.assertNotIn("antlers horns", head_txt)
        self.assertIn("pink spaded demon tail", body_txt)
        self.assertIn("large black feathered demon wings", body_txt)
        self.assertIn("4 arms", body_txt)

        # When skin pattern IS two-colour (SPOTTED), c2 IS included cleanly
        imp.coverings["DEMON_COMMON"] = BodyCovering(
            "DEMON_COMMON", c1="SKIN_PINK", c2="SKIN_BLUE", modifier="SMOOTH", pattern="SPOTTED"
        )
        sec_spotted = extract_prompt_sections(imp)
        self.assertIn("pink and blue spotted skin", ", ".join(sec_spotted.core_identity).lower())

        # Angel skin & wings
        angel = CharacterRecord(
            char_id="308,AngelTest",
            source_tag="NPC",
            subspecies="ANGEL",
            torso_type="ANGEL",
            face_type="ANGEL",
            ear_type="ANGEL",
            wing_type="ANGEL",
            wing_size=3,
            coverings={
                "ANGEL": BodyCovering("ANGEL", c1="SKIN_PALE", c2="SKIN_GOLD", pattern="NONE"),
                "ANGEL_FEATHER": BodyCovering("ANGEL_FEATHER", c1="COVERING_WHITE", pattern="NONE"),
            },
        )
        sec_a = extract_prompt_sections(angel)
        self.assertIn("pale skin", ", ".join(sec_a.core_identity).lower())
        self.assertNotIn("gold", ", ".join(sec_a.core_identity).lower())
        self.assertIn("pointed angel ears", ", ".join(sec_a.head_face).lower())
        self.assertNotIn("angel face", ", ".join(sec_a.head_face).lower())
        self.assertIn("large white feathered angel wings", ", ".join(sec_a.body_build).lower())

    def test_modded_spider_chitin_no_demon_feather_leak_and_elemental_body(self) -> None:
        from app.models import BodyCovering
        from app.prompt_builder import extract_prompt_sections

        yui = CharacterRecord(
            char_id="-1,Yui",
            source_tag="NPC",
            subspecies="HALF_DEMON",
            body_material="FLESH",
            torso_type="charisma_spider_torso",
            face_type="charisma_spider_face",
            arm_type="charisma_spider_arm",
            arm_rows=3,
            leg_type="charisma_spider_leg",
            wing_type="NONE",
            coverings={
                "CHARISMA_SPIDER_CHITINSMOOTH": BodyCovering(
                    "CHARISMA_SPIDER_CHITINSMOOTH", c1="COVERING_BLACK", c2="COVERING_YELLOW", pattern="NONE"
                ),
                "DEMON_FEATHER": BodyCovering("DEMON_FEATHER", c1="COVERING_BLACK", pattern="NONE"),
            },
        )
        sec = extract_prompt_sections(yui)
        core_txt = ", ".join(sec.core_identity).lower()
        body_txt = ", ".join(sec.body_build).lower()
        self.assertIn("black smooth spider chitin", core_txt)
        self.assertNotIn("demon feather", core_txt)
        self.assertNotIn("yellow", core_txt)
        self.assertIn("6 black spider arms", body_txt)

        # Elemental STONE body uses STONE_MAIN_SKIN colour
        golem = CharacterRecord(
            char_id="-1,Golix",
            source_tag="NPC",
            subspecies="ELEMENTAL_EARTH",
            body_material="STONE",
            torso_type="DEMON_COMMON",
            coverings={
                "STONE_MAIN_SKIN": BodyCovering("STONE_MAIN_SKIN", c1="COVERING_GREY", pattern="NONE"),
            },
        )
        sec_g = extract_prompt_sections(golem)
        self.assertIn("grey stone body", ", ".join(sec_g.core_identity).lower())

    def test_quicksave_demons_imps_and_yui_if_present(self) -> None:
        from app.prompt_builder import extract_prompt_sections

        save_path = ROOT / "examples" / "QuickSave_Kotaro.xml"
        if not save_path.exists():
            self.skipTest("examples/QuickSave_Kotaro.xml not present")
        parsed = parse_save_file(save_path)
        by_id = {c.char_id: c for c in parsed.characters}

        expected_skins = {
            "307,SubmissionAttacker": "pink skin",
            "313,ImpAttacker": "pale skin",
            "-1,Lunexis": "red skin",
            "-1,FortressAlphaLeader": "pale skin",
            "311,ImpAttacker": "dark skin",
        }
        for cid, expected in expected_skins.items():
            if cid in by_id:
                core = ", ".join(extract_prompt_sections(by_id[cid]).core_identity).lower()
                self.assertIn(expected, core, f"{cid} missing '{expected}' in {core}")

        if "-1,Yui" in by_id:
            yui_core = ", ".join(extract_prompt_sections(by_id["-1,Yui"]).core_identity).lower()
            self.assertIn("black smooth spider chitin", yui_core)
            self.assertNotIn("demon feather", yui_core)


class TestQualityDedupeLimitsIndicatorsAndUniqueFilter(unittest.TestCase):
    def test_quality_dedupe_prefix_postfix_double_commas_and_partial_edge_case(self) -> None:
        from app.prompt_builder import (
            apply_quality_placement,
            has_quality_block_at_edge,
            strip_quality_from_prompt,
        )

        qa = "best quality, @samneco,, transparent background, solo"
        llm_echo_pre = "best quality, @samneco, transparent background, solo, 1girl, cat-morph, blue dress"
        llm_clean = "1girl, cat-morph, blue dress"
        llm_echo_post = "1girl, cat-morph, blue dress, best quality, @samneco, transparent background, solo"
        llm_partial = "best quality, 1girl, cat-morph, blue dress"

        # Prefix: detects whole match despite ',,' vs ',' and does NOT duplicate
        self.assertTrue(has_quality_block_at_edge(llm_echo_pre, qa, "prefix"))
        self.assertEqual(apply_quality_placement(llm_echo_pre, qa, "prefix"), llm_echo_pre)
        # Clean LLM output still gets prefix attached
        self.assertEqual(apply_quality_placement(llm_clean, qa, "prefix"), f"{qa}, {llm_clean}")

        # Postfix: detects whole match at end and does NOT duplicate
        self.assertTrue(has_quality_block_at_edge(llm_echo_post, qa, "postfix"))
        self.assertEqual(apply_quality_placement(llm_echo_post, qa, "postfix"), llm_echo_post)
        self.assertEqual(apply_quality_placement(llm_clean, qa, "postfix"), f"{llm_clean}, {qa}")

        # Partial / user-edited quality tags do NOT falsely count as whole match
        self.assertFalse(has_quality_block_at_edge(llm_partial, qa, "prefix"))
        self.assertTrue(apply_quality_placement(llm_partial, qa, "prefix").startswith(qa))

        # Blank quality_style -> no-op
        self.assertEqual(apply_quality_placement(llm_echo_pre, "", "prefix"), llm_echo_pre)

        # strip_quality_from_prompt strips both prefix/postfix (tolerant of ',,') and LoRAs
        self.assertEqual(
            strip_quality_from_prompt(f"{llm_echo_pre}, <lora:test:1.00>", qa),
            "1girl, cat-morph, blue dress",
        )
        self.assertEqual(
            strip_quality_from_prompt(f"{llm_echo_post}, <lora:test:1.00>", qa),
            "1girl, cat-morph, blue dress",
        )

    def test_llm_spinbox_caps_16k_and_2000s(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        _app()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigStore(settings_path=Path(tmp) / "settings.json")
            dlg = SettingsDialog(cfg)
            self.assertEqual(dlg.llm_max_tokens_spin.maximum(), 16384)
            self.assertEqual(dlg.llm_timeout_spin.maximum(), 2000)
            dlg.llm_max_tokens_spin.setValue(16384)
            dlg.llm_timeout_spin.setValue(2000)
            self.assertEqual(dlg.llm_max_tokens_spin.value(), 16384)
            self.assertEqual(dlg.llm_timeout_spin.value(), 2000)
            dlg.close()

    def test_portrait_indicator_helpers_unique_npc_and_hide_unique_ui(self) -> None:
        from app.models import is_unique_npc_id
        from app.portrait_manager import character_has_portraits, get_characters_with_portraits
        from app.ui.main_window import PORTRAIT_INDICATOR_ICON

        # Modular unique NPC ID check
        self.assertTrue(is_unique_npc_id("-1,Roxy"))
        self.assertTrue(is_unique_npc_id("-1,Nyan"))
        self.assertFalse(is_unique_npc_id("42,EnforcerPatrol"))
        self.assertFalse(is_unique_npc_id("PlayerCharacter"))

        _app()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ConfigStore(settings_path=root / "settings.json")
            cfg.data["game_folder"] = str(root)

            player = CharacterRecord(char_id="PlayerCharacter", source_tag="playerCharacter", name_feminine="Nadeko")
            unique_roxy = CharacterRecord(char_id="-1,Roxy", source_tag="NPC", name_feminine="Roxy")
            gen_npc = CharacterRecord(char_id="42,EnforcerPatrol", source_tag="NPC", name_feminine="Alex")
            self.assertTrue(unique_roxy.is_unique_npc)
            self.assertFalse(player.is_unique_npc)
            self.assertFalse(gen_npc.is_unique_npc)

            # Save a portrait ONLY for gen_npc
            save_portrait_bytes(_tiny_png_bytes(), root, "777", "42,EnforcerPatrol", prefix="clothed")
            self.assertTrue(character_has_portraits(root, "777", "42,EnforcerPatrol"))
            self.assertFalse(character_has_portraits(root, "777", "-1,Roxy"))
            self.assertEqual(
                get_characters_with_portraits(root, "777", ["PlayerCharacter", "-1,Roxy", "42,EnforcerPatrol"]),
                {"42,EnforcerPatrol"},
            )

            win = MainWindow(cfg)
            win._parsed_save = ParsedSave(
                save_path=root / "save.xml",
                game_id="777",
                game_version="0.4.11",
                characters=[player, unique_roxy, gen_npc],
            )
            win._apply_character_filter()

            # All 3 shown initially; ONLY gen_npc has the portrait emoji prefix
            self.assertEqual(win.char_list.count(), 3)
            self.assertFalse(win.char_list.item(0).text().startswith(PORTRAIT_INDICATOR_ICON))
            self.assertFalse(win.char_list.item(1).text().startswith(PORTRAIT_INDICATOR_ICON))
            self.assertTrue(win.char_list.item(2).text().startswith(f"{PORTRAIT_INDICATOR_ICON} "))

            # Toggle "Hide Unique" ON -> hides -1,Roxy, keeps PlayerCharacter and 42,EnforcerPatrol
            win.hide_unique_chk.setChecked(True)
            self.assertEqual(win.char_list.count(), 2)
            self.assertEqual([c.char_id for c in win._filtered_chars], ["PlayerCharacter", "42,EnforcerPatrol"])
            self.assertIn("Showing 2 of 3", win.char_count_label.text())

            # Toggle "Hide Unique" OFF -> all 3 back
            win.hide_unique_chk.setChecked(False)
            self.assertEqual(win.char_list.count(), 3)
            win.close()


if __name__ == "__main__":
    unittest.main()
