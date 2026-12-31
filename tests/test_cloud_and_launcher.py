"""Unit tests for custom style pre-fill, run.bat launcher, and cloud LLM/image backends."""
from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, ConfigStore
from app.image_backends import (
    IMAGE_GENERATORS,
    build_aihorde_image_payload,
    build_novelai_image_payload,
    build_openai_image_payload,
    generate_novelai,
)
from app.llm_client import (
    LLM_REFINE_HANDLERS,
    build_aihorde_text_payload,
    build_anthropic_payload,
    build_gemini_payload,
)


class TestCloudBackendsAndPayloads(unittest.TestCase):
    def test_cloud_providers_registered(self) -> None:
        for key in ("openai", "koboldcpp", "openrouter", "deepseek", "novelai_text", "openai_cloud", "anthropic", "gemini", "aihorde_text"):
            self.assertIn(key, LLM_REFINE_HANDLERS)
        for key in ("comfyui", "a1111", "aihorde", "novelai", "openai_images", "gemini_imagen"):
            self.assertIn(key, IMAGE_GENERATORS)

    def test_cloud_llm_payloads_respect_default_sampling(self) -> None:
        cfg_default = {"use_default_sampling": True, "temperature": 0.4, "top_p": 0.9, "max_tokens": 300, "cloud": {"model": "m1"}}
        anth = build_anthropic_payload(cfg_default, "sys", "usr")
        self.assertNotIn("temperature", anth)
        self.assertNotIn("top_p", anth)
        self.assertEqual(anth["model"], "m1")

        gem = build_gemini_payload(cfg_default, "sys", "usr")
        self.assertNotIn("temperature", gem["generationConfig"])
        self.assertNotIn("topP", gem["generationConfig"])

        horde = build_aihorde_text_payload(cfg_default, "sys", "usr")
        self.assertNotIn("temperature", horde["params"])
        self.assertNotIn("top_p", horde["params"])
        self.assertEqual(horde["models"], ["m1"])

        cfg_custom = dict(cfg_default, use_default_sampling=False)
        self.assertEqual(build_anthropic_payload(cfg_custom, "s", "u")["temperature"], 0.4)
        self.assertEqual(build_gemini_payload(cfg_custom, "s", "u")["generationConfig"]["topP"], 0.9)
        self.assertEqual(build_aihorde_text_payload(cfg_custom, "s", "u")["params"]["temperature"], 0.4)

    def test_anthropic_and_gemini_reasoning_mapping(self) -> None:
        base = {"cloud": {"model": "m1"}, "max_tokens": 1024}

        # Default omits reasoning/thinking
        a_def = build_anthropic_payload(dict(base, reasoning_effort="default"), "s", "u")
        self.assertNotIn("thinking", a_def)
        self.assertNotIn("output_config", a_def)
        g_def = build_gemini_payload(dict(base, reasoning_effort="default"), "s", "u")
        self.assertNotIn("thinkingConfig", g_def["generationConfig"])

        # Off disables thinking
        a_off = build_anthropic_payload(dict(base, reasoning_effort="off"), "s", "u")
        self.assertEqual(a_off["thinking"], {"type": "disabled"})
        g_off = build_gemini_payload(dict(base, reasoning_effort="off"), "s", "u")
        self.assertEqual(g_off["generationConfig"]["thinkingConfig"], {"thinkingBudget": 0})

        # Low / Normal(medium) / High / Xhigh(mapped safely to high/HIGH)
        for level, expected_a, expected_g in (
            ("low", "low", "LOW"),
            ("medium", "medium", "MEDIUM"),
            ("high", "high", "HIGH"),
            ("xhigh", "high", "HIGH"),
        ):
            a_p = build_anthropic_payload(dict(base, reasoning_effort=level), "s", "u")
            self.assertEqual(a_p["output_config"], {"effort": expected_a})
            g_p = build_gemini_payload(dict(base, reasoning_effort=level), "s", "u")
            self.assertEqual(g_p["generationConfig"]["thinkingConfig"], {"thinkingLevel": expected_g})

    def test_cloud_image_payload_builders(self) -> None:
        hp = build_aihorde_image_payload({"width": 512, "height": 768, "model": "SDXL", "nsfw": True}, "1girl", "lowres")
        self.assertIn("### lowres", hp["prompt"])
        self.assertEqual(hp["models"], ["SDXL"])
        self.assertTrue(hp["nsfw"])

        np = build_novelai_image_payload({"model": "nai-diffusion-4-5-curated", "steps": 20, "seed": 99}, "1girl", "bad")
        self.assertEqual(np["parameters"]["uc"], "bad")
        self.assertEqual(np["parameters"]["seed"], 99)

        op = build_openai_image_payload({"model": "gpt-image-1", "size": "1024x1536"}, "portrait")
        self.assertNotIn("response_format", op)
        op_dalle = build_openai_image_payload({"model": "dall-e-3", "size": "1024x1024"}, "portrait")
        self.assertEqual(op_dalle["response_format"], "b64_json")

    @patch("app.image_backends.requests.post")
    def test_novelai_extracts_zip_image_bytes(self, mock_post: MagicMock) -> None:
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("image_0.png", b"FAKE_PNG_BYTES")
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.headers = {"Content-Type": "application/x-zip-compressed"}
        resp.content = buf.getvalue()
        mock_post.return_value = resp

        out = generate_novelai({"api_key": "tok", "base_url": "https://image.novelai.net"}, "1girl", "")
        self.assertEqual(out, b"FAKE_PNG_BYTES")


class TestCustomStylePrefillAndLauncher(unittest.TestCase):
    def test_run_bat_exists_and_checks_requirements(self) -> None:
        bat = ROOT / "run.bat"
        self.assertTrue(bat.exists())
        text = bat.read_text(encoding="utf-8")
        self.assertIn("requirements.txt", text)
        self.assertIn("main.py", text)
        self.assertIn("LT-AIPortrait-Bridge", text)
        self.assertIn("pythonw main.py", text)
        self.assertNotIn("start \"\" /b python main.py", text)
        self.assertIn("safely close this terminal window", text.lower())

        dbg = ROOT / "run_debug.bat"
        self.assertTrue(dbg.exists())
        dbg_text = dbg.read_text(encoding="utf-8")
        self.assertIn("python -u main.py", dbg_text)
        self.assertIn("logs", dbg_text.lower())
        self.assertIn("pause", dbg_text.lower())

    def test_main_window_title_rebranded(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.models import CharacterRecord, ParsedSave
        from app.ui.main_window import MainWindow

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(settings_path=Path(tmp) / "settings.json")
            win = MainWindow(store)
            self.assertIn("LT-AIPortrait-Bridge", win.windowTitle())

            # Search filter preserves active selection while character still matches
            c1 = CharacterRecord(char_id="1,Alice", source_tag="NPC", name_feminine="Alice")
            c2 = CharacterRecord(char_id="2,Bob", source_tag="NPC", name_masculine="Bob", femininity=20)
            c3 = CharacterRecord(char_id="3,Bobby", source_tag="NPC", name_masculine="Bobby", femininity=20)
            win._parsed_save = ParsedSave(
                save_path=Path(tmp) / "save.xml",
                game_id="1",
                game_version="0.4.11.9",
                characters=[c1, c2, c3],
            )
            win._apply_character_filter()
            # Select Bobby (row 2)
            win.char_list.setCurrentRow(2)
            win._on_character_selected(2)
            self.assertEqual(win._selected_char.char_id, "3,Bobby")

            # Typing 'bob' keeps Bobby selected (does NOT jump to Bob at row 0)
            win.search_edit.setText("bob")
            self.assertEqual(win._selected_char.char_id, "3,Bobby")

            # Clearing search STILL keeps Bobby selected
            win.search_edit.setText("")
            self.assertEqual(win._selected_char.char_id, "3,Bobby")

            # Searching for 'alice' drops Bobby from list -> falls back cleanly to Alice
            win.search_edit.setText("alice")
            self.assertEqual(win._selected_char.char_id, "1,Alice")

            # Image generation failure dialog Retry button reopens PromptReviewDialog with exact prompt
            win._last_gen_positive = "refined portrait prompt"
            win._last_gen_negative = "bad anatomy"
            with patch("app.ui.main_window.QMessageBox") as mock_mb_cls, patch.object(
                win, "_show_prompt_review"
            ) as mock_review:
                retry_sentinel = object()
                mock_box = MagicMock()
                mock_box.addButton.side_effect = [retry_sentinel, MagicMock()]
                mock_box.clickedButton.return_value = retry_sentinel
                mock_mb_cls.return_value = mock_box
                mock_mb_cls.Icon.Critical = 3
                mock_mb_cls.ButtonRole.AcceptRole = 0
                mock_mb_cls.StandardButton.Close = 0x00200000

                win._on_image_failed("Connection refused")
                mock_review.assert_called_once_with(
                    "refined portrait prompt",
                    negative_prompt="bad anatomy",
                    param_overrides={},
                )

            win.close()

    def test_add_custom_style_prefills_default_instruction_and_disclaimer(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.ui.settings_dialog import SettingsDialog

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(settings_path=Path(tmp) / "settings.json")
            dlg = SettingsDialog(store)
            dlg._add_custom_style()
            expected = BUILTIN_STYLES[0]["llm_instruction"].strip()
            self.assertEqual(dlg.style_instr_edit.toPlainText().strip(), expected)
            self.assertIn("NSFW", dlg.cloud_nsfw_disclaimer.text())
            self.assertIn("DISCLAIMER", dlg.cloud_nsfw_disclaimer.text())
            # Ensure dialog stays resizable and compact enough for smaller displays.
            self.assertTrue(dlg.isSizeGripEnabled())
            dlg.resize(680, 480)
            self.assertLessEqual(dlg.minimumSizeHint().height(), 600)
            self.assertEqual(dlg.height(), 480)
            dlg.close()


if __name__ == "__main__":
    unittest.main()
