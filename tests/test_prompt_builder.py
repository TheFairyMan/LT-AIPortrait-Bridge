"""Unit tests for prompt_builder module."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_STYLES, DEFAULT_BASE_PROMPT
from app.models import BodyCovering, CharacterRecord, ClothingItem, StylePreset
from app.prompt_builder import (
    build_direct_prompt,
    build_disambiguation_summary,
    build_llm_messages,
    extract_prompt_sections,
)
from app.save_parser import parse_save_file


def _style(key: str) -> StylePreset:
    for raw in BUILTIN_STYLES:
        if raw["key"] == key:
            return StylePreset.from_dict(raw)
    raise KeyError(key)


class TestPromptBuilder(unittest.TestCase):
    def setUp(self) -> None:
        self.rose = parse_save_file(ROOT / "examples" / "Rose_export_day9.xml").characters[0]

    def test_priority_order_and_prefix_postfix(self) -> None:
        p_pre = build_direct_prompt(
            self.rose,
            _style("danbooru_tags"),
            clothing_mode="equipped",
            quality_style="masterpiece, best quality",
            quality_placement="prefix",
        )
        self.assertTrue(p_pre.startswith("masterpiece, best quality,"))
        self.assertLess(p_pre.index("cat-morph"), p_pre.index("bob cut"))
        self.assertLess(p_pre.index("bob cut"), p_pre.index("maid's dress"))

        p_post = build_direct_prompt(
            self.rose,
            _style("natural_english"),
            clothing_mode="equipped",
            quality_style="anime cel shading",
            quality_placement="postfix",
        )
        self.assertTrue(p_post.endswith("anime cel shading"))

    def test_custom_clothes_omits_equipped_items(self) -> None:
        prompt = build_direct_prompt(
            self.rose,
            _style("mixed"),
            clothing_mode="custom",
            custom_clothes="emerald evening gown",
            quality_style="",
        )
        self.assertIn("emerald evening gown", prompt)
        self.assertNotIn("maid's dress", prompt.lower())
        self.assertNotIn("bell collar", prompt.lower())

    def test_empty_quality_adds_llm_fallback_instruction(self) -> None:
        sys_empty, user_msg = build_llm_messages(
            self.rose,
            DEFAULT_BASE_PROMPT,
            _style("natural_english"),
            clothing_mode="custom",
            custom_clothes="simple white sweater",
            quality_style="",
        )
        self.assertIn("[Fallback Instruction]", sys_empty)
        self.assertIn("simple white sweater", user_msg)
        self.assertNotIn("Maid's dress", user_msg)

        sys_filled, _ = build_llm_messages(
            self.rose,
            DEFAULT_BASE_PROMPT,
            _style("natural_english"),
            quality_style="best quality, oil painting",
        )
        self.assertNotIn("[Fallback Instruction]", sys_filled)
        self.assertIn("without quality or art-style tags", sys_filled)

    def test_prefixed_raptor_eye_colour_and_no_cm_no_cup_no_rear(self) -> None:
        hart = CharacterRecord(
            char_id="88,EnforcerPatrol",
            source_tag="NPC",
            name_feminine="Hart",
            subspecies="innoxia_raptor_subspecies_falcon",
            gender_identity="M_P_MALE",
            femininity=25,
            height_cm=115,
            age=42,
            apparent_age=42,
            eye_type="innoxia_raptor_eye",
            ass_size=2,
            breast_size=10,
            coverings={
                "INNOXIA_RAPTOR_EYE": BodyCovering(
                    covering_type="INNOXIA_RAPTOR_EYE",
                    c1="EYE_GREEN",
                    c2="EYE_PINK",
                    modifier="EYE",
                    pattern="EYE_IRISES",
                ),
            },
            equipped_clothing=[
                ClothingItem(
                    item_id="vest",
                    name="stabproof vest",
                    slot="TORSO_OVER",
                    colours=["CLOTHING_BLACK", "CLOTHING_GREY", "CLOTHING_BLACK"],
                )
            ],
            equipped_weapons=["pepperball pistol"],
        )
        sec = extract_prompt_sections(hart)
        head_text = ", ".join(sec.head_face).lower()
        body_text = ", ".join(sec.body_build).lower()
        identity_text = ", ".join(sec.core_identity).lower()

        self.assertIn("green and pink eyes", head_text)
        self.assertIn("42 years old", identity_text)
        # Direct prompt sections omit raw cm and cup letters
        self.assertIn("very short, petite stature", body_text)
        self.assertNotIn("cm", body_text)
        self.assertNotIn("rear", body_text)
        self.assertIn("small ass", body_text)
        self.assertNotIn("cup", body_text)
        self.assertNotIn("sizeable", body_text)

        # LLM message includes ref-only cm & cup size + explicit do-not-output instruction
        sys_msg, user_msg = build_llm_messages(hart, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("ref: 115 cm", user_msg)
        self.assertIn("ref: E-cup", user_msg)
        self.assertIn("Reference only:", user_msg)
        self.assertIn("do NOT output raw cm values or cup sizes", sys_msg)

        # Clothing slot labels, deduplicated colours, missing slots, and NO weapons
        self.assertIn("[TORSO_OVER] black and grey stabproof vest", user_msg)
        self.assertIn("no pants/bottoms covering groin", user_msg)
        self.assertNotIn("pepperball pistol", user_msg.lower())

        # Disambiguation panel keeps raw cm and cup size for user visibility
        summary = build_disambiguation_summary(hart)
        self.assertIn("115 cm", summary)
        self.assertIn("ref: E-cup", summary)
        self.assertNotIn("forties", identity_text)
        self.assertNotIn("forties", user_msg.lower())

    def test_trap_gender_uses_1boy_otoko_no_ko_and_keeps_breast_data(self) -> None:
        frances = CharacterRecord(
            char_id="99,Citizen",
            source_tag="NPC",
            name_feminine="Frances",
            surname="Kaur",
            subspecies="RABBIT_MORPH_LOP",
            gender_identity="F_P_TRAP",
            femininity=95,
            height_cm=120,
            breast_size=0,
            age=19,
            apparent_age=19,
        )
        prompt = build_direct_prompt(frances, _style("danbooru_tags"))
        self.assertIn("1boy", prompt)
        self.assertIn("otoko no ko", prompt)
        self.assertNotIn("1girl", prompt)
        self.assertIn("flat male chest", prompt)

        # If a trap character actually has breasts, do NOT drop them
        frances.breast_size = 6
        prompt_with_bust = build_direct_prompt(frances, _style("danbooru_tags"))
        self.assertIn("small breasts", prompt_with_bust)
        self.assertNotIn("b-cup", prompt_with_bust)


if __name__ == "__main__":
    unittest.main()
