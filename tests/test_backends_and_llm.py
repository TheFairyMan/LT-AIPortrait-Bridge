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
    build_kobold_payload,
    build_openai_chat_payload,
    refine_prompt_with_llm,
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
            self.assertAlmostEqual(llm_cfg.temperature, 0.7)
            self.assertEqual(a1111_cfg.sampler_name, "Euler a")
            self.assertEqual(a1111_cfg.scheduler, "Automatic")

    def test_dataclass_round_trip(self) -> None:
        llm = LlmConfig(use_default_sampling=True, temperature=0.8, top_p=0.95, timeout_seconds=120)
        self.assertEqual(LlmConfig.from_dict(llm.to_dict()), llm)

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

            self.assertEqual(
                dlg.llm_use_default_sampling_chk.text(),
                "Use Backend / Model Default Sampling Settings",
            )
            self.assertTrue(dlg.a_scheduler_combo.isEditable())
            self.assertEqual(dlg.a_scheduler_combo.currentText(), "Automatic")

            # Toggle ON: temperature & top_p disabled, timeout STILL editable.
            dlg.llm_use_default_sampling_chk.setChecked(True)
            self.assertFalse(dlg.llm_temp_spin.isEnabled())
            self.assertFalse(dlg.llm_top_p_spin.isEnabled())
            self.assertTrue(dlg.llm_timeout_spin.isEnabled())
            self.assertTrue(dlg.llm_max_tokens_spin.isEnabled())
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
            dlg.a_sampler_combo.setCurrentText("DPM++ 2M")
            dlg.a_scheduler_combo.setCurrentText("Karras")
            dlg._on_save()

            reloaded = ConfigStore(settings_path=Path(tmp) / "settings.json")
            self.assertTrue(reloaded.get_llm_config().use_default_sampling)
            self.assertEqual(reloaded.get_llm_config().timeout_seconds, 125)
            self.assertEqual(reloaded.get_a1111_config().sampler_name, "DPM++ 2M")
            self.assertEqual(reloaded.get_a1111_config().scheduler, "Karras")

            # Toggle OFF: temperature & top_p re-enabled.
            dlg2 = SettingsDialog(reloaded)
            self.assertTrue(dlg2.llm_use_default_sampling_chk.isChecked())
            self.assertFalse(dlg2.llm_temp_spin.isEnabled())
            dlg2.llm_use_default_sampling_chk.setChecked(False)
            self.assertTrue(dlg2.llm_temp_spin.isEnabled())
            self.assertTrue(dlg2.llm_top_p_spin.isEnabled())
            dlg.close()
            dlg2.close()


if __name__ == "__main__":
    unittest.main()
