"""Unit tests for portrait_manager and ComfyUI/A1111 helpers."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.image_backends import apply_loras_to_prompt, inject_comfyui_workflow
from app.models import LoraEntry
from app.portrait_manager import (
    delete_single_portrait,
    list_character_portraits,
    resolve_character_portrait_dir,
    save_portrait_bytes,
)


def _tiny_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(120, 40, 80)).save(buf, format="PNG")
    return buf.getvalue()


class TestPortraitManager(unittest.TestCase):
    def test_auto_create_unique_names_and_safe_single_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = save_portrait_bytes(_tiny_png_bytes(), root, "555", "42,EnforcerPatrol")
            p2 = save_portrait_bytes(_tiny_png_bytes(), root, "555", "42,EnforcerPatrol")

            expected_dir = resolve_character_portrait_dir(root, "555", "42,EnforcerPatrol")
            self.assertTrue(expected_dir.is_dir())
            self.assertNotEqual(p1, p2)
            self.assertEqual(len(list_character_portraits(expected_dir)), 2)

            # Safe delete removes ONLY p1; p2 and folder stay intact.
            delete_single_portrait(p1, expected_dir=expected_dir)
            self.assertFalse(p1.exists())
            self.assertTrue(p2.exists())
            self.assertTrue(expected_dir.is_dir())

            # Refuses to delete a directory.
            with self.assertRaises(ValueError):
                delete_single_portrait(expected_dir, expected_dir=expected_dir.parent)

            # Refuses to delete outside expected_dir.
            stray = root / "stray.png"
            stray.write_bytes(_tiny_png_bytes())
            with self.assertRaises(PermissionError):
                delete_single_portrait(stray, expected_dir=expected_dir)
            self.assertTrue(stray.exists())

    def test_comfyui_workflow_injection(self) -> None:
        wf = {
            "1": {"class_type": "KSampler", "inputs": {"seed": 0, "steps": 10, "cfg": 7.0, "positive": ["2", 0], "negative": ["3", 0]}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{POSITIVE_PROMPT}}"}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{NEGATIVE_PROMPT}}"}},
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512}},
        }
        out = inject_comfyui_workflow(
            wf,
            "1girl, cat-morph",
            "lowres",
            {"steps": 28, "cfg": 5.5, "width": 832, "height": 1216, "seed": 42},
        )
        self.assertEqual(out["2"]["inputs"]["text"], "1girl, cat-morph")
        self.assertEqual(out["3"]["inputs"]["text"], "lowres")
        self.assertEqual(out["1"]["inputs"]["steps"], 28)
        self.assertEqual(out["1"]["inputs"]["seed"], 42)
        self.assertEqual(out["4"]["inputs"]["width"], 832)

    def test_lora_prompt_injection(self) -> None:
        loras = [
            LoraEntry(name="my_style", weight=0.75, enabled=True),
            LoraEntry(name="second_lora", weight=1.0, enabled=True),
            LoraEntry(name="disabled_one", weight=1.0, enabled=False),
        ]
        result = apply_loras_to_prompt("1girl, portrait", loras)
        self.assertEqual(
            result,
            "1girl, portrait, <lora:my_style:0.75>, <lora:second_lora:1.00>",
        )
        self.assertNotIn("disabled_one", result)


if __name__ == "__main__":
    unittest.main()
