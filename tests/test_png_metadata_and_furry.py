"""Unit tests for eye c2 fix, furry/anthro/part colours, PNG metadata, PNG Info, and Seed Override UI."""
from __future__ import annotations

from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image, PngImagePlugin

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, ConfigStore, DEFAULT_BASE_PROMPT
from app.image_backends import generate_image_with_metadata, get_provider_capabilities, inject_comfyui_workflow
from app.models import BodyCovering, CharacterRecord, StylePreset
from app.png_metadata import (
    GenerationMetadata,
    format_a1111_parameters,
    parse_a1111_parameters,
    read_image_metadata,
)
from app.portrait_manager import save_portrait_bytes
from app.prompt_builder import build_direct_prompt, build_llm_messages, extract_prompt_sections


def _style(key: str) -> StylePreset:
    for raw in BUILTIN_STYLES:
        if raw["key"] == key:
            return StylePreset.from_dict(raw)
    raise KeyError(key)


def _make_png_bytes(text_chunks: dict[str, str] | None = None, size=(32, 32)) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", size, (40, 80, 120))
    pnginfo = PngImagePlugin.PngInfo()
    for k, v in (text_chunks or {}).items():
        pnginfo.add_text(k, v)
    img.save(buf, format="PNG", pnginfo=pnginfo)
    return buf.getvalue()


class TestEyeC2AndFurryParsing(unittest.TestCase):
    def test_plain_eye_irises_ignores_c2_no_false_heterochromia(self) -> None:
        kotaro = CharacterRecord(
            char_id="PlayerCharacter",
            source_tag="playerCharacter",
            name_masculine="Kotaro",
            subspecies="HUMAN",
            gender_identity="M_P_MALE",
            femininity=25,
            eye_type="HUMAN",
            coverings={
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_DARK", c2="SKIN_PALE", pattern="NONE"),
                "EYE_HUMAN": BodyCovering(
                    covering_type="EYE_HUMAN",
                    c1="Phobos_the black",
                    c2="EYE_BROWN",
                    modifier="EYE",
                    pattern="EYE_IRISES",
                ),
            },
        )
        direct = build_direct_prompt(kotaro, _style("danbooru_tags")).lower()
        self.assertIn("black eyes", direct)
        self.assertNotIn("the black", direct)
        self.assertNotIn("brown", direct)
        self.assertNotIn("heterochromia", direct)

        _, usr = build_llm_messages(kotaro, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertNotIn("heterochromia", usr.lower())

    def test_furry_anthro_and_kemonomimi_ear_tail_colours(self) -> None:
        # Full furry wolf-morph (transformed torso, face, arms, digitigrade legs)
        furry_wolf = CharacterRecord(
            char_id="300,Wolf",
            source_tag="NPC",
            subspecies="WOLF_MORPH",
            gender_identity="M_P_MALE",
            femininity=20,
            torso_type="WOLF_MORPH",
            face_type="WOLF_MORPH",
            arm_type="WOLF_MORPH",
            leg_type="WOLF_MORPH",
            foot_structure="DIGITIGRADE",
            ear_type="WOLF_MORPH",
            tail_type="WOLF_MORPH",
            coverings={
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_LIGHT", pattern="NONE"),
                "LYCAN_FUR": BodyCovering(
                    covering_type="LYCAN_FUR",
                    c1="COVERING_GREY",
                    c2="COVERING_WHITE",
                    pattern="NONE",
                ),
            },
        )
        sec = extract_prompt_sections(furry_wolf)
        core = ", ".join(sec.core_identity).lower()
        head = ", ".join(sec.head_face).lower()
        body = ", ".join(sec.body_build).lower()

        self.assertIn("anthro", core)
        self.assertIn("furry", core)
        self.assertIn("grey lycan fur", core)
        self.assertNotIn("light skin", core)  # furred torso must not emit leftover human skin
        self.assertIn("anthropomorphic wolf-morph face/muzzle", head)
        self.assertIn("grey wolf ears", head)
        self.assertIn("grey wolf arms", body)
        self.assertIn("digitigrade grey wolf legs", body)
        self.assertIn("grey wolf tail", body)

        # Kemonomimi rat-girl (human body/limbs/face + white rat ears & pale pink rat tail)
        harley = CharacterRecord(
            char_id="554,Rat",
            source_tag="NPC",
            subspecies="RAT_MORPH",
            torso_type="HUMAN",
            face_type="HUMAN",
            arm_type="HUMAN",
            leg_type="HUMAN",
            ear_type="RAT_MORPH",
            tail_type="RAT_MORPH",
            coverings={
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_PORCELAIN", pattern="NONE"),
                "RAT_FUR": BodyCovering(covering_type="RAT_FUR", c1="COVERING_WHITE", c2="COVERING_BROWN", pattern="NONE"),
                "RAT_SKIN": BodyCovering(covering_type="RAT_SKIN", c1="SKIN_PINK_PALE", pattern="NONE"),
            },
        )
        sec_h = extract_prompt_sections(harley)
        self.assertIn("porcelain skin", ", ".join(sec_h.core_identity).lower())
        self.assertNotIn("furry", ", ".join(sec_h.core_identity).lower())
        self.assertIn("white rat ears", ", ".join(sec_h.head_face).lower())
        self.assertIn("pale pink rat tail", ", ".join(sec_h.body_build).lower())

    def test_tail_length_girth_trailing_genital_refs_and_barefoot_rules(self) -> None:
        from app.models import ClothingItem

        # 1. Genital (ref: ... cm) appears at the END of penis & clitoris descriptions, never in the middle
        ferret = CharacterRecord(
            char_id="400,Ferret",
            source_tag="NPC",
            subspecies="dsg_ferret_subspecies_ferret",
            height_cm=132,
            torso_type="HUMAN",
            leg_type="HUMAN",
            tail_type="RAT_MORPH",
            tail_length=1.0,
            tail_girth=2,
            has_penis=True,
            penis_type="dsg_ferret_penis",
            penis_size_cm=18,
            penis_girth=4,
            penis_mods=["SHEATHED", "TAPERED"],
            has_vagina=True,
            vagina_type="HUMAN",
            labia_size=0,
            clit_size_cm=2,
            coverings={
                "RAT_SKIN": BodyCovering(covering_type="RAT_SKIN", c1="SKIN_PINK_PALE", pattern="NONE"),
            },
            equipped_clothing=[],  # nude!
        )
        _, usr_nude = build_llm_messages(
            ferret, DEFAULT_BASE_PROMPT, _style("natural_english"), include_exposed_genitals=True
        )
        # Penis ref is at the END (not right after 'average-sized'), and no weak 'exposed ' prefix
        self.assertIn("average-sized girthy ferret sheathed tapered penis (ref: 18 cm)", usr_nude)
        self.assertNotIn("average-sized (ref: 18 cm)", usr_nude)
        # Clitoris ref is AFTER 'clitoris' (not right after 'big')
        self.assertIn("and big clitoris (ref: 2 cm)", usr_nude)
        self.assertNotIn("big (ref: 2 cm) clitoris", usr_nude)

        # 2. Tail length & girth descriptors + trailing (ref: ...)
        self.assertIn("very long slender pale pink rat tail (ref: length ~132 cm / 100% height, girth: narrow)", usr_nude)
        direct_nude = build_direct_prompt(ferret, _style("danbooru_tags")).lower()
        self.assertIn("very long slender pale pink rat tail", direct_nude)
        self.assertNotIn("ref:", direct_nude)

        # 3. Barefoot rule for nude / unshod human-legged NPCs (and NOT when wearing socks or morphed legs)
        self.assertIn("barefoot", direct_nude)
        self.assertIn("Human Feet / Barefoot Rule", usr_nude)

        # Wearing socks only -> NOT barefoot
        ferret.equipped_clothing = [ClothingItem(item_id="s", name="white socks", slot="SOCK")]
        direct_socks = build_direct_prompt(ferret, _style("danbooru_tags")).lower()
        self.assertNotIn("barefoot", direct_socks)

        # Custom clothing without footwear -> barefoot in direct mode & conditional LLM barefoot rule
        direct_custom = build_direct_prompt(
            ferret, _style("danbooru_tags"), clothing_mode="custom", custom_clothes="summer sundress"
        ).lower()
        self.assertIn("barefoot", direct_custom)
        _, usr_custom = build_llm_messages(
            ferret, DEFAULT_BASE_PROMPT, _style("natural_english"), clothing_mode="custom", custom_clothes="summer sundress"
        )
        self.assertIn("Human Feet / Barefoot Rule", usr_custom)
        self.assertIn("if no footwear, shoes, or socks", usr_custom.lower())

        # Custom clothing WITH boots -> NOT barefoot
        direct_boots = build_direct_prompt(
            ferret, _style("danbooru_tags"), clothing_mode="custom", custom_clothes="summer sundress, brown boots"
        ).lower()
        self.assertNotIn("barefoot", direct_boots)

        # Morphed animal legs -> NO barefoot rule
        ferret.leg_type = "WOLF_MORPH"
        ferret.equipped_clothing = []
        self.assertNotIn("barefoot", build_direct_prompt(ferret, _style("danbooru_tags")).lower())
        _, usr_morph = build_llm_messages(
            ferret, DEFAULT_BASE_PROMPT, _style("natural_english"), clothing_mode="custom", custom_clothes="summer sundress"
        )
        self.assertNotIn("Human Feet / Barefoot Rule", usr_morph)


class TestPngMetadataAndBackends(unittest.TestCase):
    def test_save_portrait_preserves_native_a1111_and_comfyui_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Native A1111 parameters chunk preserved intact
            a1111_text = (
                "1girl, cat-morph, red hair\n"
                "Negative prompt: lowres, blurry\n"
                "Steps: 28, Sampler: DPM++ 2M, Schedule type: Karras, CFG scale: 6.5, "
                "Seed: 9876543210, Size: 832x1216, Model: anime_v1"
            )
            raw_a1111 = _make_png_bytes({"parameters": a1111_text})
            saved_a1111 = save_portrait_bytes(raw_a1111, root, "gid", "1,NPC")
            meta = read_image_metadata(saved_a1111)
            self.assertIsNotNone(meta)
            self.assertEqual(meta.positive_prompt, "1girl, cat-morph, red hair")
            self.assertEqual(meta.negative_prompt, "lowres, blurry")
            self.assertEqual(meta.seed, 9876543210)
            self.assertEqual(meta.sampler, "DPM++ 2M")
            self.assertEqual(meta.scheduler, "Karras")
            self.assertEqual(meta.steps, 28)
            self.assertAlmostEqual(meta.cfg_scale, 6.5)
            self.assertEqual((meta.width, meta.height), (832, 1216))
            self.assertEqual(meta.model, "anime_v1")

            # 2. ComfyUI prompt chunk preserved AND fallback parameters embedded
            comfy_wf = {
                "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sdxl.safetensors"}},
                "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "1boy, elf"}},
                "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "bad hands"}},
                "4": {
                    "class_type": "KSampler",
                    "inputs": {
                        "seed": 424242,
                        "steps": 24,
                        "cfg": 5.5,
                        "sampler_name": "euler",
                        "scheduler": "normal",
                        "positive": ["2", 0],
                        "negative": ["3", 0],
                    },
                },
                "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 1152}},
            }
            raw_comfy = _make_png_bytes({"prompt": json.dumps(comfy_wf)})
            saved_comfy = save_portrait_bytes(raw_comfy, root, "gid", "2,Comfy")
            meta_c = read_image_metadata(saved_comfy)
            self.assertIsNotNone(meta_c)
            self.assertEqual(meta_c.positive_prompt, "1boy, elf")
            self.assertEqual(meta_c.negative_prompt, "bad hands")
            self.assertEqual(meta_c.seed, 424242)
            self.assertEqual(meta_c.sampler, "euler")
            self.assertEqual(meta_c.scheduler, "normal")
            self.assertEqual(meta_c.model, "sdxl.safetensors")

            # 3. Raw PNG without chunks embeds fallback metadata cleanly
            raw_plain = _make_png_bytes({})
            fallback = GenerationMetadata(
                positive_prompt="1girl, fox-morph",
                negative_prompt="worst quality",
                seed=112233,
                sampler="Euler a",
                scheduler="Automatic",
                steps=25,
                cfg_scale=7.0,
                width=832,
                height=1216,
                model="test_ckpt",
                provider="a1111",
            )
            saved_fb = save_portrait_bytes(raw_plain, root, "gid", "3,Fallback", metadata=fallback)
            meta_fb = read_image_metadata(saved_fb)
            self.assertIsNotNone(meta_fb)
            self.assertEqual(meta_fb.seed, 112233)
            self.assertEqual(meta_fb.positive_prompt, "1girl, fox-morph")
            self.assertEqual(meta_fb.sampler, "Euler a")

            # 4. Plain JPEG with no metadata returns None
            jpg_path = root / "no_meta.jpg"
            Image.new("RGB", (32, 32), (10, 20, 30)).save(jpg_path, format="JPEG")
            self.assertIsNone(read_image_metadata(jpg_path))

            # 5. NovelAI Comment chunk parses cleanly
            nai_bytes = _make_png_bytes({
                "Comment": json.dumps({"prompt": "1girl, slime", "uc": "lowres", "seed": 777, "steps": 28, "scale": 5.0, "sampler": "k_euler"}),
                "Source": "NovelAI Diffusion V4.5",
            })
            nai_path = root / "nai.png"
            nai_path.write_bytes(nai_bytes)
            meta_nai = read_image_metadata(nai_path)
            self.assertIsNotNone(meta_nai)
            self.assertEqual(meta_nai.seed, 777)
            self.assertEqual(meta_nai.positive_prompt, "1girl, slime")

    def test_comfyui_workflow_injects_optional_sampler_and_scheduler(self) -> None:
        wf = {
            "1": {"class_type": "CLIPTextEncode", "_meta": {"title": "Positive"}, "inputs": {"text": ""}},
            "2": {"class_type": "CLIPTextEncode", "_meta": {"title": "Negative"}, "inputs": {"text": ""}},
            "3": {
                "class_type": "KSampler",
                "inputs": {"seed": 0, "steps": 20, "cfg": 7.0, "sampler_name": "euler", "scheduler": "normal"},
            },
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512}},
        }
        injected = inject_comfyui_workflow(
            wf,
            "1girl",
            "lowres",
            {"seed": 555, "steps": 30, "cfg": 6.0, "width": 832, "height": 1216, "sampler_name": "dpmpp_2m", "scheduler": "karras"},
        )
        self.assertEqual(injected["3"]["inputs"]["seed"], 555)
        self.assertEqual(injected["3"]["inputs"]["sampler_name"], "dpmpp_2m")
        self.assertEqual(injected["3"]["inputs"]["scheduler"], "karras")
        self.assertEqual(injected["4"]["inputs"]["width"], 832)

    @patch("app.image_backends.requests.post")
    def test_generate_image_with_metadata_a1111_reads_info_json(self, mock_post: MagicMock) -> None:
        import base64
        png_b64 = base64.b64encode(_make_png_bytes({})).decode("ascii")
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "images": [png_b64],
            "info": json.dumps({
                "seed": 314159,
                "sd_model_name": "forge_model_v2",
                "infotexts": [
                    "1girl, portrait\nNegative prompt: bad\nSteps: 24, Sampler: Euler a, Schedule type: Karras, CFG scale: 6.5, Seed: 314159, Size: 832x1216, Model: forge_model_v2"
                ],
            }),
        }
        mock_post.return_value = resp
        raw, meta = generate_image_with_metadata(
            "a1111",
            {"base_url": "http://127.0.0.1:7860", "seed": -1, "sampler_name": "Euler a", "scheduler": "Karras"},
            "1girl, portrait",
            "bad",
        )
        self.assertTrue(len(raw) > 0)
        self.assertEqual(meta.seed, 314159)
        self.assertEqual(meta.model, "forge_model_v2")
        self.assertEqual(meta.scheduler, "Karras")


class TestPngInfoAndSeedOverrideUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_prompt_review_params_and_gallery_seed_override_and_png_info_ui(self) -> None:
        from app.ui.main_window import MainWindow
        from app.ui.png_info_dialog import PngInfoDialog
        from app.ui.prompt_review_dialog import PromptReviewDialog

        # 1. PromptReviewDialog exposes editable seed, sampler, scheduler, width, height
        dlg = PromptReviewDialog(
            character_label="Rose (-1,Rose)",
            positive_prompt="1girl",
            negative_prompt="lowres",
            source_label="Direct",
            style_label="Danbooru Tags",
            clothing_label="Equipped Clothes",
            quality_note="",
            provider_label="A1111 / Forge-neo",
            provider_capabilities=get_provider_capabilities("a1111"),
            gen_params={
                "seed": 12345,
                "sampler": "DPM++ 2M",
                "scheduler": "Karras",
                "steps": 28,
                "cfg": 5.5,
                "width": 832,
                "height": 1216,
            },
        )
        self.assertEqual(dlg.seed_edit.text(), "12345")
        self.assertEqual(dlg.sampler_combo.currentText(), "DPM++ 2M")
        self.assertEqual(dlg.scheduler_combo.currentText(), "Karras")
        self.assertEqual(dlg.steps_spin.value(), 28)
        self.assertAlmostEqual(dlg.cfg_spin.value(), 5.5)
        dlg.seed_edit.setText("999999999999")
        dlg.steps_spin.setValue(32)
        dlg.cfg_spin.setValue(7.0)
        dlg.width_spin.setValue(768)
        dlg.height_spin.setValue(1024)
        ov = dlg.generation_overrides
        self.assertEqual(ov["seed"], 999999999999)
        self.assertEqual(ov["steps"], 32)
        self.assertAlmostEqual(ov["cfg"], 7.0)
        self.assertEqual((ov["width"], ov["height"]), (768, 1024))
        dlg.close()

        # 2. PngInfoDialog displays metadata & Retry Generation sets ACTION_RETRY_GENERATION
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            img_with_meta = tmp_path / "with_meta.png"
            img_with_meta.write_bytes(
                _make_png_bytes({
                    "parameters": "1girl, cat\nNegative prompt: bad\nSteps: 20, Sampler: Euler a, Schedule type: Karras, CFG scale: 6, Seed: 42424242, Size: 832x1216"
                })
            )
            img_no_meta = tmp_path / "no_meta.png"
            img_no_meta.write_bytes(_make_png_bytes({}))

            parsed_meta = read_image_metadata(img_with_meta)
            info_dlg = PngInfoDialog(img_with_meta, parsed_meta)
            self.assertEqual(info_dlg.pos_view.toPlainText(), "1girl, cat")
            info_dlg._on_retry_generation()
            self.assertEqual(info_dlg.result_action, PngInfoDialog.ACTION_RETRY_GENERATION)
            info_dlg.close()

            # 3. MainWindow gallery controls: PNG Info button, seed override field + tooltip, reuse seed button
            store = ConfigStore(settings_path=tmp_path / "settings.json")
            win = MainWindow(store)
            self.assertEqual(win.png_info_btn.text(), "PNG Info")
            self.assertEqual(win.seed_override_edit.placeholderText(), "seed override")
            self.assertEqual(win.seed_override_edit.text(), "")
            self.assertIn("priority", win.seed_override_edit.toolTip().lower())
            self.assertEqual(win.reuse_seed_btn.toolTip(), "Reuse Seed from selected picture.")
            self.assertEqual(win.reuse_seed_btn.text(), "↻")
            self.assertIn("padding: 0px", win.reuse_seed_btn.styleSheet())

            # Populate gallery with metadata image & plain image
            win._gallery_files = [img_with_meta, img_no_meta]
            win.gallery_list.addItems(["with_meta.png", "no_meta.png"])
            win.gallery_list.setCurrentRow(0)

            # Reuse seed from metadata image populates seed_override_edit & takes priority in params
            win.reuse_seed_btn.click()
            self.assertEqual(win.seed_override_edit.text(), "42424242")
            _, _, params = win._current_generation_params()
            self.assertEqual(params["seed"], 42424242)

            # Reuse seed from image WITHOUT metadata triggers QApplication.beep()
            win.gallery_list.setCurrentRow(1)
            with patch("app.ui.main_window.QApplication.beep") as mock_beep:
                win.reuse_seed_btn.click()
                mock_beep.assert_called_once()

            win.close()


if __name__ == "__main__":
    unittest.main()
