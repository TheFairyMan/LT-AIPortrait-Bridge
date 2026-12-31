"""Unit tests for A1111 scheduler support, LLM default sampling toggle, and SettingsDialog."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import ConfigStore
from app.image_backends import (
    DEFAULT_A1111_SCHEDULERS,
    build_a1111_txt2img_payload,
    fetch_a1111_schedulers,
)
from app.llm_client import (
    REASONING_EFFORT_OPTIONS,
    build_kobold_payload,
    build_openai_chat_payload,
    normalize_reasoning_effort,
    refine_prompt_with_llm,
    test_llm_connection,
)
from app.models import A1111Config, LlmConfig, LoraEntry


class TestConfigAndModels(unittest.TestCase):
    def test_defaults_and_migration_for_old_settings_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            # Simulate an older config lacking use_default_sampling and scheduler.
            settings_path.write_text(
                json.dumps(
                    {
                        "llm": {"provider": "koboldcpp", "temperature": 0.7},
                        "image_backend": {"a1111": {"sampler_name": "Euler a"}},
                    }
                ),
                encoding="utf-8",
            )
            store = ConfigStore(settings_path=settings_path)
            llm_cfg = store.get_llm_config()
            a1111_cfg = store.get_a1111_config()

            self.assertFalse(llm_cfg.use_default_sampling)
            self.assertEqual(llm_cfg.provider, "koboldcpp")
            self.assertEqual(llm_cfg.max_tokens, 1024)
            self.assertEqual(llm_cfg.reasoning_effort, "default")
            self.assertAlmostEqual(llm_cfg.temperature, 0.7)
            self.assertEqual(a1111_cfg.sampler_name, "Euler a")
            self.assertEqual(a1111_cfg.scheduler, "Automatic")

    def test_dataclass_round_trip(self) -> None:
        llm = LlmConfig(
            use_default_sampling=True,
            reasoning_effort="high",
            temperature=0.8,
            top_p=0.95,
            timeout_seconds=120,
        )
        self.assertEqual(LlmConfig.from_dict(llm.to_dict()), llm)
        self.assertEqual(LlmConfig().max_tokens, 1024)
        self.assertEqual(LlmConfig().reasoning_effort, "default")

        a1111 = A1111Config(
            sampler_name="DPM++ 2M",
            scheduler="Karras",
            loras=[LoraEntry(name="style_a", weight=0.6, enabled=True)],
        )
        self.assertEqual(A1111Config.from_dict(a1111.to_dict()), a1111)


class TestA1111SchedulerSupport(unittest.TestCase):
    def test_txt2img_payload_includes_scheduler_with_sampler(self) -> None:
        cfg = {
            "sampler_name": "DPM++ 2M",
            "scheduler": "Karras",
            "width": 832,
            "height": 1216,
            "steps": 28,
            "cfg_scale": 5.5,
            "seed": 123,
            "checkpoint": "anime_v1.safetensors",
        }
        payload = build_a1111_txt2img_payload(cfg, "1girl, portrait", "lowres")
        self.assertEqual(payload["sampler_name"], "DPM++ 2M")
        self.assertEqual(payload["scheduler"], "Karras")
        self.assertEqual(payload["seed"], 123)
        self.assertEqual(payload["override_settings"]["sd_model_checkpoint"], "anime_v1.safetensors")

    def test_txt2img_payload_omits_scheduler_only_when_blank(self) -> None:
        payload = build_a1111_txt2img_payload({"sampler_name": "Euler a", "scheduler": "   "}, "p", "n")
        self.assertEqual(payload["sampler_name"], "Euler a")
        self.assertNotIn("scheduler", payload)

    @patch("app.image_backends.requests.get")
    def test_fetch_schedulers_parses_objects_and_strings(self, mock_get: MagicMock) -> None:
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = [
            {"name": "automatic", "label": "Automatic"},
            {"name": "karras", "label": "Karras"},
            {"name": "karras", "label": "karras"},  # duplicate (case-insensitive)
            "SGM Uniform",
        ]
        mock_get.return_value = resp
        self.assertEqual(
            fetch_a1111_schedulers({"base_url": "http://127.0.0.1:7860"}),
            ["Automatic", "Karras", "SGM Uniform"],
        )

    @patch("app.image_backends.requests.get")
    def test_fetch_schedulers_returns_empty_on_error(self, mock_get: MagicMock) -> None:
        mock_get.side_effect = requests.ConnectionError("endpoint unavailable")
        self.assertEqual(fetch_a1111_schedulers({"base_url": "http://127.0.0.1:7860"}), [])
        self.assertIn("Automatic", DEFAULT_A1111_SCHEDULERS)


class TestLlmDefaultSamplingPayloads(unittest.TestCase):
    def test_openai_payload_omits_or_includes_sampling(self) -> None:
        cfg_default = {
            "provider": "openai",
            "openai_model": "my-model",
            "use_default_sampling": True,
            "temperature": 0.3,
            "top_p": 0.85,
            "max_tokens": 400,
        }
        p_default = build_openai_chat_payload(cfg_default, "sys", "usr")
        self.assertNotIn("temperature", p_default)
        self.assertNotIn("top_p", p_default)
        self.assertEqual(p_default["max_tokens"], 400)

        cfg_custom = dict(cfg_default, use_default_sampling=False)
        p_custom = build_openai_chat_payload(cfg_custom, "sys", "usr")
        self.assertEqual(p_custom["temperature"], 0.3)
        self.assertEqual(p_custom["top_p"], 0.85)

    def test_kobold_payload_omits_or_includes_sampling(self) -> None:
        cfg_default = {
            "provider": "koboldcpp",
            "use_default_sampling": True,
            "temperature": 0.55,
            "top_p": 0.92,
            "max_tokens": 250,
        }
        p_default = build_kobold_payload(cfg_default, "sys", "usr")
        self.assertNotIn("temperature", p_default)
        self.assertNotIn("top_p", p_default)
        self.assertEqual(p_default["max_length"], 250)

        cfg_custom = dict(cfg_default, use_default_sampling=False)
        p_custom = build_kobold_payload(cfg_custom, "sys", "usr")
        self.assertEqual(p_custom["temperature"], 0.55)
        self.assertEqual(p_custom["top_p"], 0.92)

    @patch("app.llm_client.requests.post")
    def test_refine_keeps_timeout_when_default_sampling_on(self, mock_post: MagicMock) -> None:
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"choices": [{"message": {"content": "1girl, test"}}]}
        mock_post.return_value = resp

        out = refine_prompt_with_llm(
            {
                "provider": "openai",
                "openai_base_url": "http://127.0.0.1:1234/v1",
                "use_default_sampling": True,
                "timeout_seconds": 95,
            },
            "sys",
            "usr",
        )
        self.assertEqual(out, "1girl, test")
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["timeout"], 95)
        self.assertNotIn("temperature", kwargs["json"])
        self.assertNotIn("top_p", kwargs["json"])

    def test_reasoning_effort_openai_and_openrouter_payloads(self) -> None:
        self.assertEqual(normalize_reasoning_effort("Normal"), "medium")
        self.assertEqual(
            [label for label, _ in REASONING_EFFORT_OPTIONS],
            ["Default", "Off", "Low", "Normal", "High", "Xhigh"],
        )

        # Generic OpenAI-compatible: omit on default/off; set reasoning_effort otherwise.
        p_def = build_openai_chat_payload({"provider": "openai", "reasoning_effort": "default"}, "s", "u")
        self.assertNotIn("reasoning_effort", p_def)
        self.assertNotIn("reasoning", p_def)
        p_off = build_openai_chat_payload({"provider": "openai", "reasoning_effort": "off"}, "s", "u")
        self.assertNotIn("reasoning_effort", p_off)
        for level in ("low", "medium", "high", "xhigh"):
            p = build_openai_chat_payload({"provider": "openai", "reasoning_effort": level}, "s", "u")
            self.assertEqual(p["reasoning_effort"], level)

        # OpenRouter uses unified reasoning object.
        pr_def = build_openai_chat_payload({"provider": "openrouter", "reasoning_effort": "default"}, "s", "u")
        self.assertNotIn("reasoning", pr_def)
        pr_off = build_openai_chat_payload({"provider": "openrouter", "reasoning_effort": "off"}, "s", "u")
        self.assertEqual(pr_off["reasoning"], {"enabled": False})
        for level in ("low", "medium", "high", "xhigh"):
            pr = build_openai_chat_payload(
                {"provider": "openai", "reasoning_effort": level},
                "s",
                "u",
                provider_override="openrouter",
            )
            self.assertEqual(pr["reasoning"], {"effort": level})

    @patch("app.llm_client.requests.get")
    def test_connection_reports_max_context_and_fallback(self, mock_get: MagicMock) -> None:
        # OpenAI-compatible with context_length reported on preferred model
        models_resp = MagicMock()
        models_resp.raise_for_status.return_value = None
        models_resp.json.return_value = {
            "data": [
                {"id": "other-model", "context_length": 4096},
                {"id": "target-model", "context_length": 32768},
            ]
        }
        mock_get.return_value = models_resp
        ok, msg = test_llm_connection(
            {"provider": "openai", "openai_base_url": "http://127.0.0.1:1234/v1", "openai_model": "target-model"}
        )
        self.assertTrue(ok)
        self.assertIn("32,768 tokens", msg)

        # OpenAI-compatible without context metadata and failed Kobold probe -> fallback note
        no_ctx_resp = MagicMock()
        no_ctx_resp.raise_for_status.return_value = None
        no_ctx_resp.json.return_value = {"data": [{"id": "m1"}]}
        mock_get.side_effect = [no_ctx_resp, requests.ConnectionError("not kobold")]
        ok, msg = test_llm_connection(
            {"provider": "openai", "openai_base_url": "http://127.0.0.1:1234/v1"}
        )
        self.assertTrue(ok)
        self.assertIn("not reported by endpoint", msg.lower())

        # KoboldCpp with /api/extra/true_max_context_length
        kb_model = MagicMock()
        kb_model.raise_for_status.return_value = None
        kb_model.json.return_value = {"result": "koboldcpp/test-model"}
        kb_ctx = MagicMock()
        kb_ctx.raise_for_status.return_value = None
        kb_ctx.json.return_value = {"value": 16384}
        mock_get.side_effect = [kb_model, kb_ctx]
        ok, msg = test_llm_connection({"provider": "koboldcpp", "kobold_base_url": "http://127.0.0.1:5001"})
        self.assertTrue(ok)
        self.assertIn("16,384 tokens", msg)

        # Gemini inputTokenLimit preferring selected model
        gem_resp = MagicMock()
        gem_resp.raise_for_status.return_value = None
        gem_resp.json.return_value = {
            "models": [
                {"name": "models/gemini-2.5-flash", "inputTokenLimit": 1048576},
                {"name": "models/other", "inputTokenLimit": 8192},
            ]
        }
        mock_get.side_effect = None
        mock_get.return_value = gem_resp
        ok, msg = test_llm_connection(
            {"provider": "gemini", "cloud": {"api_key": "k", "model": "gemini-2.5-flash"}}
        )
        self.assertTrue(ok)
        self.assertIn("1,048,576 tokens", msg)


class TestSettingsDialogUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_settings_dialog_controls_and_persistence(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(settings_path=Path(tmp) / "settings.json")
            dlg = SettingsDialog(store)

            self.assertEqual(dlg.windowTitle(), "LT-AIPortrait-Bridge — Settings")
            self.assertEqual(
                dlg.llm_use_default_sampling_chk.text(),
                "Use Backend / Model Default Sampling Settings",
            )
            self.assertEqual(dlg.llm_max_tokens_spin.value(), 1024)
            self.assertEqual(dlg.llm_reasoning_combo.count(), 6)
            self.assertEqual(
                [dlg.llm_reasoning_combo.itemText(i) for i in range(6)],
                ["Default", "Off", "Low", "Normal", "High", "Xhigh"],
            )
            self.assertEqual(dlg.llm_reasoning_info_label.text(), "ⓘ")
            self.assertIn("max tokens", dlg.llm_reasoning_info_label.toolTip().lower())
            self.assertTrue(dlg.a_scheduler_combo.isEditable())
            self.assertEqual(dlg.a_scheduler_combo.currentText(), "Automatic")

            # Toggle ON: temperature & top_p disabled, timeout/max_tokens/reasoning STILL editable.
            dlg.llm_use_default_sampling_chk.setChecked(True)
            self.assertFalse(dlg.llm_temp_spin.isEnabled())
            self.assertFalse(dlg.llm_top_p_spin.isEnabled())
            self.assertTrue(dlg.llm_timeout_spin.isEnabled())
            self.assertTrue(dlg.llm_max_tokens_spin.isEnabled())
            self.assertTrue(dlg.llm_reasoning_combo.isEnabled())
            self.assertIn("defaults active", dlg.llm_sampling_hint.text().lower())

            # Default LoRA weight is 1.0
            self.assertEqual(LoraEntry(name="test").weight, 1.0)
            dlg._add_lora_row(True, "new_lora", 1.0)
            self.assertEqual(dlg.lora_table.item(0, 2).text(), "1.00")

            # Multiple editable base prompt selector preserves drafts when switching
            self.assertGreaterEqual(dlg.base_prompt_combo.count(), 3)
            dlg.base_prompt_edit.setPlainText("Custom draft for default")
            dlg.base_prompt_combo.setCurrentIndex(1)
            self.assertNotEqual(dlg.base_prompt_edit.toPlainText(), "Custom draft for default")
            dlg.base_prompt_combo.setCurrentIndex(0)
            self.assertEqual(dlg.base_prompt_edit.toPlainText(), "Custom draft for default")

            dlg.llm_timeout_spin.setValue(125)
            dlg.llm_reasoning_combo.setCurrentIndex(dlg.llm_reasoning_combo.findData("xhigh"))
            dlg.a_sampler_combo.setCurrentText("DPM++ 2M")
            dlg.a_scheduler_combo.setCurrentText("Karras")
            dlg._on_save()

            reloaded = ConfigStore(settings_path=Path(tmp) / "settings.json")
            self.assertTrue(reloaded.get_llm_config().use_default_sampling)
            self.assertEqual(reloaded.get_llm_config().timeout_seconds, 125)
            self.assertEqual(reloaded.get_llm_config().reasoning_effort, "xhigh")
            self.assertEqual(reloaded.get_a1111_config().sampler_name, "DPM++ 2M")
            self.assertEqual(reloaded.get_a1111_config().scheduler, "Karras")

            # Toggle OFF: temperature & top_p re-enabled; saved reasoning restored.
            dlg2 = SettingsDialog(reloaded)
            self.assertTrue(dlg2.llm_use_default_sampling_chk.isChecked())
            self.assertFalse(dlg2.llm_temp_spin.isEnabled())
            self.assertEqual(dlg2.llm_reasoning_combo.currentData(), "xhigh")
            dlg2.llm_use_default_sampling_chk.setChecked(False)
            self.assertTrue(dlg2.llm_temp_spin.isEnabled())
            self.assertTrue(dlg2.llm_top_p_spin.isEnabled())
            dlg.close()
            dlg2.close()

    def test_game_settings_tab_age_offset_fetch_and_one_time_init(self) -> None:
        from app.ui.settings_dialog import SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            game_root = tmp_path / "LT_Fork"
            data_dir = game_root / "data"
            data_dir.mkdir(parents=True)

            settings_path = tmp_path / "settings.json"
            store = ConfigStore(settings_path=settings_path)
            self.assertEqual(store.get_age_offset(), 18)
            self.assertFalse(store.is_age_offset_initialized())

            dlg = SettingsDialog(store)
            tab_names = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
            self.assertIn("Game Settings", tab_names)
            self.assertEqual(dlg.game_age_offset_spin.value(), 18)
            self.assertIn("properties.xml", dlg.age_offset_info_label.text())

            # Case 1: properties.xml missing -> red message with manual instructions
            # Trigger via actual QPushButton.click() so Qt's clicked(bool) signal is exercised!
            dlg.game_dir_edit.setText(str(game_root))
            dlg.fetch_min_age_btn.click()
            self.assertIn("#f87171", dlg.age_offset_status_label.styleSheet())
            self.assertIn("Could not find data/properties.xml", dlg.age_offset_status_label.text())
            self.assertIn("birth year", dlg.age_offset_status_label.text().lower())

            # Case 2: properties.xml exists without <minAge> -> distinct red message
            prop_path = data_dir / "properties.xml"
            prop_path.write_text("<properties><settings><other value='1'/></settings></properties>", encoding="utf-8")
            dlg.fetch_min_age_btn.click()
            self.assertIn("#f87171", dlg.age_offset_status_label.styleSheet())
            self.assertIn("<minAge> was not found", dlg.age_offset_status_label.text())
            self.assertIn("birth year", dlg.age_offset_status_label.text().lower())

            # Case 3: properties.xml has <minAge value="3"/> -> green message & spinbox updated
            prop_path.write_text("<properties><settings><minAge value='3'/></settings></properties>", encoding="utf-8")
            dlg.fetch_min_age_btn.click()
            self.assertIn("#4ade80", dlg.age_offset_status_label.styleSheet())
            self.assertEqual(dlg.game_age_offset_spin.value(), 3)
            self.assertIn("3", dlg.age_offset_status_label.text())

            # Manual override persists and is NOT reset by initialize_age_offset_from_game_folder
            dlg.game_age_offset_spin.setValue(5)
            dlg._on_save()
            dlg.close()

            reloaded = ConfigStore(settings_path=settings_path)
            self.assertEqual(reloaded.get_age_offset(), 5)
            self.assertTrue(reloaded.is_age_offset_initialized())
            # Calling first-time auto-init again must do nothing (never reset manual value)
            self.assertIsNone(reloaded.initialize_age_offset_from_game_folder(game_root))
            self.assertEqual(reloaded.get_age_offset(), 5)

            # Fresh config auto-fetches <minAge value="3"/> once on first game folder load
            fresh = ConfigStore(settings_path=tmp_path / "fresh_settings.json")
            res = fresh.initialize_age_offset_from_game_folder(game_root)
            self.assertIsNotNone(res)
            self.assertEqual(res.status, "found")
            self.assertEqual(fresh.get_age_offset(), 3)
            self.assertTrue(fresh.is_age_offset_initialized())

            # Fresh config without properties.xml defaults to 18 and marks initialized
            empty_root = tmp_path / "LT_Vanilla"
            empty_root.mkdir()
            fresh2 = ConfigStore(settings_path=tmp_path / "fresh2_settings.json")
            res2 = fresh2.initialize_age_offset_from_game_folder(empty_root)
            self.assertIsNotNone(res2)
            self.assertEqual(res2.status, "missing_file")
            self.assertEqual(fresh2.get_age_offset(), 18)
            self.assertTrue(fresh2.is_age_offset_initialized())


if __name__ == "__main__":
    unittest.main()
