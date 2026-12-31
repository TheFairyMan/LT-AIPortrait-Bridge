"""Unit tests for prompt_builder module."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config_store import BUILTIN_BASE_PROMPTS, BUILTIN_STYLES, DEFAULT_BASE_PROMPT
from app.lt_enums import format_hip_description
from app.models import BodyCovering, CharacterRecord, ClothingItem, StylePreset
from app.prompt_builder import (
    analyze_clothing_visibility,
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
                    pattern="EYE_IRISES_HETEROCHROMATIC",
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
        self.assertIn("Core / Skin:", summary)
        self.assertNotIn("forties", identity_text)
        self.assertNotIn("forties", user_msg.lower())

    def test_human_eye_type_uses_eye_human_not_skin_and_skips_covering_none_makeup(self) -> None:
        nadeko_like = CharacterRecord(
            char_id="PlayerCharacter",
            source_tag="playerCharacter",
            name_feminine="Nadeko",
            subspecies="innoxia_mouse_subspecies_mouse",
            gender_identity="F_V_B_FEMALE",
            femininity=96,
            torso_type="HUMAN",
            eye_type="HUMAN",
            pupil_shape="ROUND",
            hair_type="HUMAN",
            hair_style="HIME_CUT",
            hair_length_cm=95,
            hip_size=3,
            personality_traits=["KIND", "CONFIDENT"],
            coverings={
                "INNOXIA_MOUSE_SKIN": BodyCovering(covering_type="INNOXIA_MOUSE_SKIN", c1="SKIN_PINK_PALE", modifier="SMOOTH", pattern="NONE"),
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_PORCELAIN", c2="SKIN_LIGHT", modifier="SMOOTH", pattern="NONE"),
                "EYE_HUMAN": BodyCovering(covering_type="EYE_HUMAN", c1="Phobos_blue lilac", c2="EYE_BROWN", modifier="EYE", pattern="EYE_IRISES_HETEROCHROMATIC"),
                "HAIR_HUMAN": BodyCovering(covering_type="HAIR_HUMAN", c1="COVERING_JET_BLACK", c2="COVERING_BROWN", modifier="SMOOTH", pattern="NONE"),
                "MAKEUP_LIPSTICK": BodyCovering(covering_type="MAKEUP_LIPSTICK", c1="COVERING_NONE", modifier="GLOSSY", pattern="NONE"),
            },
        )
        sec = extract_prompt_sections(nadeko_like)
        core_text = ", ".join(sec.core_identity).lower()
        head_text = ", ".join(sec.head_face).lower()

        # Torso is HUMAN -> porcelain skin (not mouse-tail pale pink skin!)
        self.assertIn("porcelain skin", core_text)
        self.assertNotIn("pale pink skin", core_text)
        # Eye type HUMAN -> EYE_HUMAN (not HUMAN skin porcelain and light!)
        self.assertIn("blue lilac and brown eyes", head_text)
        self.assertNotIn("porcelain and light eyes", head_text)
        # COVERING_NONE lipstick must be omitted completely
        self.assertNotIn("none lipstick", head_text)
        self.assertNotIn("lipstick", head_text)

        # Disambiguation summary displays skin/core & personality traits
        summary = build_disambiguation_summary(nadeko_like)
        self.assertIn("Core / Skin:", summary)
        self.assertIn("porcelain skin", summary)
        self.assertIn("blue lilac and brown eyes", summary)
        self.assertIn("Personality / Vibe: kind, confident", summary)

        # Demon eye type DEMON_COMMON -> EYE_DEMON_COMMON (not EYE_HUMAN)
        demon_eyes = CharacterRecord(
            char_id="134,DominionAlleywayAttacker",
            source_tag="NPC",
            subspecies="HALF_DEMON",
            eye_type="DEMON_COMMON",
            pupil_shape="VERTICAL",
            coverings={
                "EYE_HUMAN": BodyCovering(covering_type="EYE_HUMAN", c1="EYE_BLUE", modifier="EYE", pattern="EYE_IRISES"),
                "EYE_DEMON_COMMON": BodyCovering(covering_type="EYE_DEMON_COMMON", c1="EYE_ORANGE", c2="EYE_BLACK", modifier="EYE", pattern="EYE_IRISES_HETEROCHROMATIC"),
            },
        )
        demon_head = ", ".join(extract_prompt_sections(demon_eyes).head_face).lower()
        self.assertIn("orange and black eyes (heterochromia) with vertical pupils", demon_head)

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

    def test_gendered_hip_descriptors_are_ref_only_while_wide_narrow_pass_through(self) -> None:
        # Direct helper checks for girly, womanly, manly vs narrow/wide
        self.assertEqual(format_hip_description(3, include_ref=False), "softly curved hips")
        self.assertEqual(format_hip_description(3, include_ref=True), "softly curved hips (ref: girly hips)")
        self.assertEqual(format_hip_description(4, include_ref=False), "curvy hips")
        self.assertEqual(format_hip_description(4, include_ref=True), "curvy hips (ref: womanly hips)")
        self.assertEqual(format_hip_description("manly hips", include_ref=False), "straight hips")
        self.assertEqual(format_hip_description("manly hips", include_ref=True), "straight hips (ref: manly hips)")

        # Width descriptors with narrow/wide pass through verbatim (no ref wrapper)
        for hip_val, expected in (
            (1, "very narrow hips"),
            (2, "narrow hips"),
            (5, "very wide hips"),
            (6, "extremely wide hips"),
            (7, "absurdly wide hips"),
        ):
            self.assertEqual(format_hip_description(hip_val, include_ref=False), expected)
            self.assertEqual(format_hip_description(hip_val, include_ref=True), expected)
        self.assertEqual(format_hip_description("wide hips", include_ref=True), "wide hips")

        # Trap character with hip_size=3 (girly) must NOT get 'girly hips' in direct prompt
        trap_char = CharacterRecord(
            char_id="101,Trap",
            source_tag="NPC",
            subspecies="RABBIT_MORPH",
            gender_identity="F_P_TRAP",
            femininity=90,
            hip_size=3,
        )
        direct = build_direct_prompt(trap_char, _style("danbooru_tags")).lower()
        self.assertNotIn("girly hips", direct)
        self.assertIn("softly curved hips", direct)

        _, usr_msg = build_llm_messages(trap_char, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("softly curved hips (ref: girly hips)", usr_msg)
        self.assertIn("do NOT include raw cm numbers, cup sizes, or the phrases 'girly hips', 'womanly hips', or 'manly hips'", usr_msg)

        summary = build_disambiguation_summary(trap_char)
        self.assertIn("ref: girly hips", summary)

        # Character with hip_size=5 (very wide) sends 'very wide hips' as-is in both modes
        trap_char.hip_size = 5
        self.assertIn("very wide hips", build_direct_prompt(trap_char, _style("danbooru_tags")).lower())
        _, usr_wide = build_llm_messages(trap_char, DEFAULT_BASE_PROMPT, _style("natural_english"))
        self.assertIn("very wide hips", usr_wide)
        self.assertNotIn("ref: very wide", usr_wide)

    def test_all_three_builtin_base_prompts_include_concealment_and_hip_rules(self) -> None:
        self.assertEqual(len(BUILTIN_BASE_PROMPTS), 3)
        default_json = json.loads((ROOT / "config" / "default_settings.json").read_text(encoding="utf-8"))
        self.assertEqual(default_json["prompt"]["base_prompt"], DEFAULT_BASE_PROMPT)

        for preset in BUILTIN_BASE_PROMPTS:
            txt = preset["text"].lower()
            # Concealed/covered clothing rules
            self.assertIn("covered/concealed", txt)
            self.assertIn("displaced", txt)
            # Gendered hip rules + wide/narrow allowance
            self.assertIn("girly", txt)
            self.assertIn("womanly", txt)
            self.assertIn("manly", txt)
            self.assertIn("narrow", txt)
            self.assertIn("wide", txt)
            # Existing core rules preserved
            self.assertIn("otoko no ko", txt)
            self.assertIn("feminine female", txt)
            self.assertIn("ass", txt)
            self.assertIn("rear", txt)
            self.assertIn("sizeable", txt)
            self.assertIn("quality", txt)

    def test_hair_pattern_plain_vs_multicolored_and_heterochromia_and_direct_fixes(self) -> None:
        # 1. Plain hair (pattern="NONE") ignores leftover c2 (Harley Price bug)
        harley = CharacterRecord(
            char_id="554,SubmissionAttacker",
            source_tag="NPC",
            name_feminine="Harley",
            surname="Price",
            subspecies="RAT_MORPH",
            gender_identity="F_V_B_FEMALE",
            femininity=49,
            hair_type="RAT_MORPH",
            hair_style="PIXIE",
            hair_length_cm=19,
            eye_type="RAT_MORPH",
            coverings={
                "HUMAN": BodyCovering(covering_type="HUMAN", c1="SKIN_PORCELAIN", pattern="NONE"),
                "HAIR_RAT_FUR": BodyCovering(
                    covering_type="HAIR_RAT_FUR",
                    c1="COVERING_GINGER",
                    c2="COVERING_BLONDE",
                    modifier="FURRY",
                    pattern="NONE",
                ),
                "EYE_RAT": BodyCovering(
                    covering_type="EYE_RAT",
                    c1="EYE_BROWN",
                    c2="EYE_BLUE",
                    modifier="EYE",
                    pattern="EYE_IRISES_HETEROCHROMATIC",
                ),
            },
            equipped_clothing=[
                ClothingItem(
                    item_id="shoes",
                    name="low-top skater shoes",
                    slot="FOOT",
                    colours=["CLOTHING_GREEN", "CLOTHING_WHITE", "CLOTHING_STEEL"],
                ),
                ClothingItem(
                    item_id="skirt",
                    name="pleated skirt",
                    slot="LEG",
                    colours=["CLOTHING_BLACK"],
                    displaced_types=["PULLS_UP"],
                ),
            ],
        )
        direct_tags = build_direct_prompt(harley, _style("danbooru_tags")).lower()
        # Plain hair: ginger only, NO blonde, NO multicolored hair
        self.assertIn("shoulder-length hair, pixie cut, ginger hair", direct_tags)
        self.assertNotIn("blonde", direct_tags)
        self.assertNotIn("multicolored hair", direct_tags)
        # Heterochromia inserted BEFORE eye colours in Direct Mode
        self.assertIn("heterochromia, brown and blue eyes", direct_tags)
        # Multi-colour footwear has NO internal commas splitting colours from the garment
        self.assertIn("green white and steel low-top skater shoes", direct_tags)
        self.assertNotIn("green, white, and steel low-top skater shoes", direct_tags)
        # Displaced/lifted skirt is NOT erased by "no pants/bottoms covering groin"
        self.assertNotIn("no pants/bottoms covering groin", direct_tags)
        self.assertNotIn("bottomless", direct_tags)
        self.assertNotIn("no pants", direct_tags)

        # Mixed mode also keeps comma-free multi-colour shoes and omits verbose missing slot text
        direct_mixed = build_direct_prompt(harley, _style("mixed")).lower()
        self.assertIn("green white and steel low-top skater shoes", direct_mixed)
        self.assertNotIn("no pants/bottoms covering groin", direct_mixed)

        # LLM message mentions heterochromia, omits blonde, and omits multicolored hair note
        _, usr_plain = build_llm_messages(harley, DEFAULT_BASE_PROMPT, _style("danbooru_tags"))
        self.assertNotIn("blonde", usr_plain.lower())
        self.assertIn("(heterochromia)", usr_plain.lower())
        self.assertIn("Heterochromia:", usr_plain)
        self.assertNotIn("Multicolored Hair:", usr_plain)

        # 2. All active multi-colour hair patterns render modularly in exact tag order
        expected_patterns = {
            "HIGHLIGHTS": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, blonde highlights",
            "STRIPED": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, blonde striped hair",
            "MOTTLED": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, blonde patchy hair, dappled blonde hair",
            "SPOTTED": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, blonde spotted hair",
            "MARKED": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, two-tone hair, blonde colored inner hair",
            "OMBRE": "shoulder-length hair, pixie cut, multicolored hair, ginger hair, two-tone hair, gradient hair, blonde colored tips",
        }
        for pat_code, expected_chunk in expected_patterns.items():
            harley.coverings["HAIR_RAT_FUR"].pattern = pat_code
            tags_out = build_direct_prompt(harley, _style("danbooru_tags")).lower()
            self.assertIn(expected_chunk, tags_out, msg=f"Pattern {pat_code} mismatch in: {tags_out}")

            summary = build_disambiguation_summary(harley).lower()
            self.assertIn("(pattern:", summary)

            _, usr_multi = build_llm_messages(harley, DEFAULT_BASE_PROMPT, _style("danbooru_tags"))
            self.assertIn("Multicolored Hair:", usr_multi)
            self.assertIn("multicolored hair", usr_multi.lower())

        # 3. Danbooru & Mixed style instructions explicitly instruct adapting/splitting compound phrases
        for style_key in ("danbooru_tags", "mixed"):
            instr = _style(style_key).llm_instruction.lower()
            self.assertIn("adapt", instr)
            self.assertIn("multicolored hair", instr)
            self.assertIn("heterochromia", instr)


if __name__ == "__main__":
    unittest.main()
