# Changelog — LT-AIPortrait-Bridge

All notable codebase updates to **LT-AIPortrait-Bridge** are documented here.
*(Timestamps reflect the local Git commit history in `-0300`. Changes limited solely to `README.md` or `.gitignore` are not required to be logged.)*

---

## [v1.11] — 2027-01-01

### Added
- **Modular portrait-existence helpers & `🖼️` character list indicator** (`app/portrait_manager.py`, `app/ui/main_window.py`):
  - Added `has_character_portraits()`, `character_has_portraits()`, and batch `get_characters_with_portraits()` helpers for UI display and future batch generation.
  - Prepends `🖼️ ` before a character's name in the **Characters** list whenever that character already has at least one saved portrait, updating live when portraits are saved, deleted, or refreshed.
- **Modular unique NPC check & `Hide Unique` filter checkbox** (`app/models.py`, `app/ui/main_window.py`):
  - Added `is_unique_npc_id()` and `CharacterRecord.is_unique_npc` detecting pre-made Lilith's Throne unique NPCs (`-1,<Name>`).
  - Added a **`Hide Unique`** checkbox on the right side of the `"Showing X of Y character(s)"` header above the **Characters** list to hide all `-1,<Name>` unique NPCs on demand.

### Fixed / Improved
- **Prevented duplicate `Quality & Art Style` on LLM / variant rewrites** (`app/prompt_builder.py`):
  - Added normalized whole-block edge matching (`has_quality_block_at_edge()`, `_strip_matching_quality_edge()`) tolerant of duplicate commas (e.g. `,,` vs `,`) and spacing.
  - Strips matching leading/trailing `Quality & Art Style` (and `<lora:...>`) before sending reference prompts to the LLM, reminds the LLM not to echo quality tags when provided separately, and guards `apply_quality_placement()` (checking prefix or postfix according to placement) so an already-present whole quality block is never attached a second time (while skipping the check when `Quality & Art Style` is blank).
- **Raised LLM Settings caps** (`app/ui/settings_dialog.py`):
  - Increased **`Max Tokens`** cap from `4096` to **`16384`** (16k) and **`Timeout (s)`** cap from `300` to **`2000`** seconds for heavy reasoning models.
- **Unit tests** (`tests/test_variants_and_naming.py`): Added coverage for prefix/postfix quality deduplication (including `,,` normalization and partial-match edge cases), `16384` / `2000` spinbox caps, portrait-existence helpers, `🖼️` indicator, `is_unique_npc_id`, and `Hide Unique` filtering.

---

## [v1.10] — 2026-12-31

### Fixed / Improved
- **Demon, Imp, Alpha-Imp & Angel skin covering resolution (`DEMON_COMMON`, `ANGEL`, legacy `IMP`)** (`app/prompt_builder.py`):
  - Fixed `_find_skin_covering()` to recognize `MAIN_SKIN` covering keys without `_SKIN` in their name (`DEMON_COMMON`, `ANGEL`, and legacy `IMP` → `DEMON_COMMON`), restoring missing skin colours for Demons, Imps, Alpha-Imps, and Angels in both Character Details and prompts.
  - Added `_format_skin_description()` so skin coverings respect `pattern` (`NONE` uses `c1` only and ignores leftover `c2`; `FRECKLED`/`FRECKLED_FACE` adds `freckles`; two-colour patterns like `SPOTTED`/`STRIPED`/`MARKED` include `c2` cleanly).
- **Elemental / non-FLESH body material colours** (`app/prompt_builder.py`):
  - Resolves `<MATERIAL>_MAIN_SKIN` (e.g., `STONE_MAIN_SKIN`, `FIRE_MAIN_SKIN`, `RUBBER_MAIN_SKIN`) for non-FLESH characters so elementals and artificial bodies include their actual colour (e.g., `grey stone body`).
- **Prevented stray `DEMON_FEATHER` / `HORSE_HAIR` leakage & improved modded coat matching** (`app/prompt_builder.py`):
  - Extended `_find_part_covering()` and `_format_coat_label()` to match modded extended/camelCase coverings such as `charisma_spider_chitinSmooth` (`black smooth spider chitin`) and removed the blind fallback in `_find_morph_coat_coverings()` so unused template coverings like `DEMON_FEATHER` never leak onto half-demons (such as Yui) or demons without feathered wings.
- **Demon / Imp / Angel anatomy & multi-arm parsing** (`app/models.py`, `app/save_parser.py`, `app/prompt_builder.py`):
  - Added `<arm rows="..."/>` (`arm_rows`) parsing so multi-armed characters report accurate arm counts (e.g., `4 arms` on Lunexis, `6 black spider arms` on Yui).
  - Formatted `DEMON_COMMON` and `ANGEL` ears as `pointed demon ears` / `pointed angel ears`, omitted redundant human-looking `demon common face` / `angel face`, resolved `ANTLERS` / `REINDEER_RACK` using `ANTLER` coverings without duplicate `antlers horns`, mapped `DEMON_COMMON`/`DEMON_HAIR_TIP`/`DEMON_TAPERED` tails and `DEMON_FEATHERED`/`DEMON_COMMON`/`ANGEL` wings to their exact LT coverings and descriptions, and recognized animalistic demonic legs (`DEMON_HORSE_HOOFED`, `DEMON_HOOFED`, `DEMON_SNAKE`, `DEMON_SPIDER`, etc.).
- **Unit tests** (`tests/test_variants_and_naming.py`): Added tests covering `DEMON_COMMON`/`ANGEL` skin (including `c2` pattern gating), Demon/Imp anatomy parts, multi-arm parsing, modded `charisma_spider_chitinSmooth` without `DEMON_FEATHER` leakage, elemental material colours, and live QuickSave regression checks.

---

## [v1.09] — 2026-12-31

### Added
- **Lilith's Throne artwork naming convention & `#preg` tag support** (`app/portrait_manager.py`, `app/ui/workers.py`, `app/ui/main_window.py`):
  - Saves portraits into the character's ID-based folder (`data/images/<game_id>/characters/<character_id>/`) using Lilith's Throne's native visibility prefixes with sequential numbering (`clothed1.png`, `clothed2.png`, `partial1.png`, `naked1.png`) so the game applies clothed/naked relationship locks automatically without overwriting existing images.
  - Appends `#preg` after the numeric index (e.g., `clothed1#preg.png`, `naked2#preg.png`) whenever `"pregnant"` appears in the positive prompt.
  - Added `classify_portrait_filename()`, `determine_portrait_filename_parts()`, natural numeric sorting (`1, 2, ..., 10`), and category filtering in `list_character_portraits()`.
- **Gallery filter tabs** (`app/ui/main_window.py`):
  - Added `All`, `Clothed`, `Partial`, and `Naked` filter tabs (with live per-category counts) right above the portrait gallery browser, displaying portraits in natural numeric sequence.
- **Dynamic `Create Nude Variant` / `Create Clothed Variant` workflow** (`app/ui/main_window.py`, `app/ui/prompt_review_dialog.py`, `app/prompt_builder.py`):
  - Added a variant button beside **PNG Info** whose label automatically flips between **`Create Nude Variant`** (no selection, `clothed*`, or `partial*`) and **`Create Clothed Variant`** (when a `naked*` portrait is selected).
  - Reuses the selected portrait's saved metadata (seed, sampler, scheduler, steps, CFG, size, negative prompt) and adds `build_llm_variant_rewrite_messages()` in LLM mode so the LLM rewrites only the clothing/nudity state while preserving pose, framing, lighting, background, and prompt structure.
  - When creating a clothed variant for a character with no body clothing equipped (empty or only `NECK`/`HAIR`/`HEAD` accessories) while in `Equipped Clothes` mode:
    - **LLM Mode**: opens `CustomOutfitPromptDialog` (`Send` button disabled until an outfit is typed) and sends that custom outfit to the LLM rewrite.
    - **Direct Mode**: displays a warning that the character is naked by default and opens **Review Portrait Prompt** directly in edit mode (`start_editing=True`) with the copied metadata.
- **Genitalless / Doll anatomy support** (`app/prompt_builder.py`, `app/config_store.py`, `config/default_settings.json`):
  - Detects genitalless doll/neuter characters (`_is_doll_or_genitalless`) and emits explicit smooth-crotch anatomy (`smooth crotch, featureless crotch, no genitals, ken doll anatomy` in tag mode; smooth featureless crotch guidance in LLM mode) plus `flat smooth chest, no breasts, nippleless` for uncovered flat-chested dolls, and surfaces doll status in the disambiguation panel.

### Fixed / Improved
- **Futanari & genital tagging adherence** (`app/prompt_builder.py`, `app/config_store.py`, `config/default_settings.json`):
  - Removed the weak `"exposed "` prefix from genital descriptions and separated base organ, size, girth, and non-human type cleanly (`penis, small penis`, `<species> penis`, `pussy` in tag mode / `vagina` in prose) so LLMs don't compress sizes away and Danbooru-trained models (such as Anima) adhere reliably.
  - Added `full-package futanari` automatically when a futanari/hermaphrodite character has both penis and vagina uncovered.
- **Exposed stomach / midriff adherence** (`app/prompt_builder.py`):
  - Added `_is_stomach_exposed()` to emit `bare stomach, navel` in Direct Mode and a dedicated per-character `Exposed Torso / Stomach Rule` in LLM Mode whenever the character is naked or wearing stomach-exposing attire.
- **GenitalVisibility `any_exposed` property & helper deduplication** (`app/prompt_builder.py`): Added `GenitalVisibility.any_exposed` property (fixing `AttributeError` when accepting a prompt in `_start_image_generation`) and consolidated duplicate `character_has_body_clothing` / `make_naked_character_copy` / `strip_quality_from_prompt` helpers.
- **Updated all 3 built-in default LLM base prompts** (`app/config_store.py`, `config/default_settings.json`) to enforce separated genital sizing/types, `full-package futanari`, and smooth doll anatomy.
- **Unit tests** (`tests/test_variants_and_naming.py`, `tests/test_genitals_and_visibility.py`, `tests/test_png_metadata_and_furry.py`): Added full test coverage for futanari/stomach/doll prompts, LT naming & `#preg` detection, natural numeric sorting, variant rewrite messages, `CustomOutfitPromptDialog`, gallery tabs, dynamic variant button flipping, and Direct/LLM variant flows.

---

## [v1.08] — 2026-12-31

### Added
- **Editable `Steps` & `CFG` in Review Portrait Prompt** (`app/ui/prompt_review_dialog.py`, `app/image_backends.py`, `app/ui/main_window.py`):
  - Added editable `Steps` and `CFG` controls alongside Seed, Sampler, Scheduler, and Width × Height (shown for backends that support them, and populated automatically when retrying from **PNG Info**).
- **Tail length & girth descriptors with trailing `(ref: ...)`** (`app/lt_enums.py`, `app/prompt_builder.py`):
  - Added `tail_girth_descriptor()`, `tail_length_descriptor()`, and `format_tail_description()` aligned with `Tail.java` (`lengthAsPercentageOfHeight × height_cm`) and `PenetrationGirth.java`, outputting natural length/thickness wording in Direct Mode and trailing `(ref: length ~X cm / Y% height, girth: Z)` in LLM Mode and Appearance Summary.

### Fixed / Improved
- **Reuse-Seed button icon clipping** (`app/ui/main_window.py`): Added compact `padding: 0px; font-size: 16px;` styling and `30×28` sizing to the `↻` button so global `QPushButton` padding no longer clips the symbol down to a dot.
- **Comma-separated multi-LoRA injection** (`app/image_backends.py`): Changed `apply_loras_to_prompt()` to join multiple `<lora:name:weight>` entries with `", "` (comma after each LoRA except the last).
- **Trailing `(ref: ... cm)` placement on genitals** (`app/prompt_builder.py`): Moved `(ref: ... cm)` to the end of penis and clitoris descriptions (e.g., `exposed average-sized girthy ferret sheathed tapered penis (ref: 18 cm)` and `and big clitoris (ref: 2 cm)`) instead of injecting it mid-phrase.
- **Barefoot & exposed human body-part guidance** (`app/prompt_builder.py`, `app/config_store.py`, `config/default_settings.json`):
  - Explicitly includes `barefoot` for non-morphed (human-legged) characters when nude or wearing neither footwear nor socks, and adds conditional barefoot guidance for Custom Clothes when footwear/socks/full outfits aren't mentioned (excluded when legs are morphed).
  - Updated all 3 built-in default LLM base prompts to instruct mentioning uncovered human body parts clearly (such as bare stomach/midriff, bare arms/legs, and barefoot human feet).
- **Unit tests** (`tests/test_portrait_manager.py`, `tests/test_png_metadata_and_furry.py`): Added coverage for comma-separated multi-LoRAs, `Steps`/`CFG` review controls, `↻` button styling, trailing genital `(ref: ... cm)`, tail length/girth descriptors, and barefoot rules across nude, equipped, custom, socks-only, and morphed-leg characters.

---

## [v1.07] — 2026-12-31

### Added
- **PNG / EXIF generation metadata preservation & parser** (`app/png_metadata.py`, `app/portrait_manager.py`, `app/image_backends.py`, `app/ui/workers.py`):
  - Fixed Pillow portrait saving so ALL native PNG text chunks (`parameters` from A1111/Forge, `prompt` + `workflow` from ComfyUI, `Comment`/`Description` from NovelAI) are preserved instead of stripped.
  - Added `generate_image_with_metadata()` and fallback A1111-compatible `parameters` PNG chunk embedding so every backend retains prompt, negative prompt, resolved seed, sampler, scheduler, steps, CFG, size, and checkpoint/model metadata.
  - Added `read_image_metadata()` supporting PNG text chunks (A1111/Forge, ComfyUI, NovelAI) and JPEG/WebP EXIF `UserComment` / `ImageDescription`.
- **PNG Info viewer dialog & Retry Generation** (`app/ui/png_info_dialog.py`, `app/ui/main_window.py`):
  - Added a **PNG Info** button right beside **Refresh** in the portrait gallery showing saved prompt, negative prompt, seed, sampler, scheduler, steps/CFG, size, checkpoint/model, and raw metadata (or a clear error if the file has no metadata).
  - Added a **Retry Generation** button inside PNG Info that reopens **Review Portrait Prompt** pre-filled with the image's prompt, negative prompt, seed, sampler, scheduler, and size ready to edit.
- **Editable Generation Parameters in Review Portrait Prompt** (`app/ui/prompt_review_dialog.py`, `app/image_backends.py`):
  - Added an editable **Generation Parameters** panel (Seed, Sampler, Scheduler, Width × Height) dynamically adapted to the active backend's capabilities via `get_provider_capabilities()`.
- **Main-window Seed Override & Reuse Seed controls** (`app/ui/main_window.py`):
  - Added a numeric-only **seed override** box (grey placeholder `"seed override"`, priority tooltip, empty by default) on the top-right of **Character Portrait Gallery** that overrides the backend seed whenever non-empty.
  - Added a **`↻`** icon button beside it (`"Reuse Seed from selected picture."`) that extracts and populates the selected portrait's seed or plays the system error beep if no seed metadata exists.

### Fixed / Improved
- **Eye `c2` / false heterochromia fix** (`app/prompt_builder.py`, `app/lt_enums.py`):
  - Respected `covering_uses_second_colour()` for eye coverings so plain `EYE_IRISES` ignores leftover `c2` (fixing Kotaro's black eyes falsely showing `the black and brown eyes (heterochromia)`), while true `EYE_IRISES_HETEROCHROMATIC` characters (like Harley Price) retain both colours and `heterochromia`.
  - Stripped stray leading `"the "` article on modded colours such as `"Phobos_the black"` → `"black"`.
- **Furry / anthro body, limb, and ear/tail/wing colour parsing** (`app/prompt_builder.py`):
  - Added `_find_part_covering()` so kemonomimi and morph ears, tails, and wings include their actual colours (e.g., `white rat ears`, `pale pink rat tail`) without turning human-bodied kemonomimi into furries.
  - Added `anthro` / `furry` signalling, full morph coat resolution (including `HORSE_HAIR`, `_WOOL`, `_FUR`, `_SCALES`, `_FEATHERS`, `_FEATHER`, `_CHITIN`), omission of leftover `HUMAN` skin on furred/scaled torsos, `anthropomorphic <race> face/muzzle`, and transformed limb/foot descriptions (`digitigrade`, `hooved`) for true furry/anthro morphs.
- **Unit tests** (`tests/test_png_metadata_and_furry.py`, `tests/test_prompt_builder.py`, `tests/test_cloud_and_launcher.py`): Added full test coverage for `EYE_IRISES` vs `EYE_IRISES_HETEROCHROMATIC`, furry/anthro & kemonomimi part colours, PNG/EXIF metadata round-tripping, PNG Info dialog, Prompt Review parameter overrides, and gallery seed override / reuse-seed controls.

---

## [v1.06] — 2026-12-31

### Added
- **Modular hair/covering pattern mappings** (`app/lt_enums.py`):
  - Added modular `HAIR_PATTERN_TAG_TEMPLATES`, `HAIR_PATTERN_NATURAL_TEMPLATES`, `HAIR_PATTERN_DISPLAY_NAMES`, `HAIR_STYLE_TAG_OVERRIDES`, and `covering_uses_second_colour()` aligned with Lilith's Throne's `CoveringPattern.java` for future Prompt Builder Editor customization.
  - Supports `HIGHLIGHTS` (`<color> highlights`), `STRIPED` (`<color> striped hair`), `MOTTLED` (`<color> patchy hair, dappled <color> hair`), `SPOTTED` (`<color> spotted hair`), `MARKED` (`two-tone hair, <color> colored inner hair`), and `OMBRE` (`two-tone hair, gradient hair, <color> colored tips`).
- **Retry button on Image Generation Error dialog** (`app/ui/main_window.py`):
  - Preserves the last submitted positive & negative prompts and adds a **Retry** button to the error dialog that reopens **Review Portrait Prompt** with the prompt intact so users can retry or copy/save it.

### Fixed / Improved
- **Hair pattern & single-colour `NONE` parsing** (`app/prompt_builder.py`, `app/lt_enums.py`):
  - Ignored leftover secondary colour `c2` when hair/coat/covering `pattern` is `NONE` / plain (fixing single-colour hair like Harley Price's ginger hair incorrectly reporting `ginger and blonde`).
  - Displayed active non-`NONE` hair patterns in **Character Disambiguation Details** and prompts.
- **Direct Mode prompt formatting** (`app/prompt_builder.py`):
  - Removed internal commas from multi-colour garments in Direct `Danbooru Tags` and `Mixed` modes (e.g., `green white and steel low-top skater shoes`) so colours remain attached to their garment.
  - Fixed `analyze_missing_clothing_slots()` so displaced garments (such as a pulled-up/lifted skirt) are not falsely reported as missing bottoms, and switched Direct `Danbooru Tags` / `Mixed` missing-slot cues to concise tags (`barefoot`, `topless`/`shirtless`, `no pants`/`bottomless`) instead of emitting `"no pants/bottoms covering groin"`.
  - Inserted `heterochromia` before multi-coloured eyes and structured multi-coloured hair tags as `<length> hair, <style>, multicolored hair, <c1> hair, <pattern_tags>`.
- **LLM-assisted prompt adaptation & hints** (`app/config_store.py`, `config/default_settings.json`, `app/prompt_builder.py`):
  - Updated built-in `Danbooru Tags` & `Mixed` style instructions and base prompts to explicitly instruct LLMs to adapt and split compound traits into clean separate tags instead of copying phrases verbatim.
  - Added conditional `(Heterochromia: ...)` and `(Multicolored Hair: ...)` guidance lines in LLM user messages when a character has two-coloured eyes or multi-coloured hair.
- **Preserved active character selection during search filtering** (`app/ui/main_window.py`):
  - Typing or deleting text in the character search bar now keeps the currently selected character active as long as they still match the filter, resetting to row 0 only when they no longer match.
- **Unit tests** (`tests/test_prompt_builder.py`, `tests/test_cloud_and_launcher.py`): Added tests covering plain vs. all 6 multi-colour hair patterns, heterochromia, comma-free multi-colour shoes, displaced skirts, LLM instructions/hints, search-selection preservation, and image-failure Retry reopening.

---

## [v1.05] — 2026-12-31

### Added
- **Game Settings tab & configurable Age Offset (`minAge`)** (`app/ui/settings_dialog.py`, `app/config_store.py`, `config/default_settings.json`, `app/save_parser.py`, `app/ui/workers.py`, `app/ui/main_window.py`):
  - Added a new scrollable **Game Settings** tab in Settings with an **Age Offset (minAge)** field (default `18`), explanatory info text, and a **Fetch from properties.xml** button.
  - Added streaming `read_min_age_from_properties()` in `app/save_parser.py` to read `<properties><settings><minAge value="..."/>` from `<Game Root>/data/properties.xml` without loading the entire file into memory.
  - Displays green confirmation text when `<minAge>` is fetched (updating the field automatically), and distinct red error messages when `<minAge>` is absent vs. when `data/properties.xml` cannot be found—both instructing the user how to determine the offset manually in-game from birth year vs. actual age.
  - Automatically checks `data/properties.xml` once when a Game Root Folder is selected for the first time (defaulting to `18` if absent), without resetting or refetching on subsequent startups so manual overrides are preserved.
  - Automatically re-parses the currently loaded save when Age Offset (or `include_player`) is changed in Settings.

### Fixed / Changed
- **Fixed `Fetch from properties.xml` button signal bug** (`app/ui/settings_dialog.py`): Prevented Qt's `QPushButton.clicked(bool)` signal argument (`False`) from overwriting `game_folder_override` in `_fetch_min_age_from_properties()`, and added fallback to `settings.json`'s `game_folder` / `save_folder`.
- **Vanilla & fork-compatible age calculation** (`app/save_parser.py`):
  - Restructured `calculate_character_age()` to mirror Lilith's Throne's `GameCharacter.getAgeValue()` / `getAppearsAsAgeValue()` using the configurable `age_offset` instead of a hardcoded `18` (NPC `actual_age = age_offset + raw_years`, player `actual_age = max(age_offset, raw_years)`, and `apparent_age` clamped to at least `age_offset`), fixing both vanilla (`18`) and fork (e.g., `<minAge value="3"/>`) age discrepancies.
- **Unit tests** (`tests/test_save_parser.py`, `tests/test_backends_and_llm.py`): Added coverage for player/NPC age calculations across default (`18`), fork (`3`), and `0` offsets, `read_min_age_from_properties()` states, one-time auto-initialization, and the **Game Settings** UI controls/messages.

---

## [v1.04] — 2026-12-28

### Fixed / Improved
- **Eye & skin covering resolution** (`app/prompt_builder.py`):
  - Fixed `_find_eye_covering()` to look up `EYE_<eye_type>` (e.g., `EYE_HUMAN`, `EYE_DEMON_COMMON`, `EYE_FOX_MORPH`) before raw `<eye_type>`, guarded exact matches so `<eye type="HUMAN"/>` never resolves to `HUMAN` skin (fixing `"porcelain and light eyes"` / `"light eyes"`), and ignored unused elemental coverings (`SLIME_*`, `FIRE_*`, `STONE_*`, `RUBBER_*`, etc.) on `FLESH` bodies.
  - Fixed `_find_skin_covering()` to respect `<torso type="..."/>`: characters with `torso="HUMAN"` (such as a mouse-girl with human torso skin and a pale-pink mouse tail) now resolve `HUMAN` skin (`porcelain skin`) instead of tail-only `innoxia_mouse_skin`, while non-human torsos (`WarWar_alraune_torso`, `GURETO_nomu_torso`, `DEMON_COMMON`) still prioritize their racial `*_SKIN` covering.
- **Makeup `"COVERING_NONE"` filtering** (`app/lt_enums.py`): Fixed `humanize_colour()` to check for `"none"` / `"null"` *after* stripping prefixes (`COVERING_`, `SKIN_`, etc.) so `MAKEUP_LIPSTICK` with `c1="COVERING_NONE"` no longer emits `"none lipstick"`.
- **Distinct hip wording for `girly` & `womanly`** (`app/lt_enums.py`): Updated `format_hip_description()` fallback labels to **`softly curved hips`** (`girly`) and **`curvy hips`** (`womanly`), preserving `straight hips` for `manly` and keeping all `wide`/`narrow` tiers untouched.
- **Character Disambiguation Details panel** (`app/prompt_builder.py`): Added **`Core / Skin`** (subject tag, age/race, skin/slime/coat colour, and body material) and **`Personality / Vibe`** traits to `build_disambiguation_summary()`.
- **Unit tests** (`tests/test_save_parser.py`, `tests/test_prompt_builder.py`, `tests/test_slime_and_race_prompts.py`): Removed obsolete `MINIMUM_AGE=18` offset assertion from `test_parse_game_date_and_character_age_before_and_after_birthday`, added coverage for `EYE_HUMAN` / `EYE_DEMON_COMMON`, `HUMAN` torso vs. tail `innoxia_mouse_skin`, `COVERING_NONE` makeup filtering, `Core / Skin` + `Personality / Vibe` UI summary, and updated hip wording assertions.

---

## [v1.03] — 2026-12-28

### Added
- **Concealed / covered clothing visibility tracking** (`app/prompt_builder.py`, `app/lt_enums.py`, `app/save_parser.py`, `app/models.py`):
  - Modeled outer-layer concealment and displacement/opening rules on Lilith's Throne's `PresetConcealmentLists.java`, `BlockedParts.java`, `DisplacementType.java`, and `CharacterInventory.getInventorySlotsConcealed()` (including parsing optional `<extraBlockedParts>` slot concealments from save XMLs).
  - Direct (no-LLM) prompts now omit covered/concealed underlayers (such as bras, panties/briefs, and trouser-covered socks) unless exposed via displacement/opening (e.g., unbuttoned, unzipped, pulled down/up, shifted aside) or sheer/transparent outer garments.
  - LLM user messages keep covered garments in a dedicated `Covered / Concealed Underlayers (reference only ...)` line so reference context is preserved while instructing the LLM not to include them unless displaced/open/visible; exposed underlayers are annotated with `visible under <displaced garment>`.
  - Appearance / Disambiguation Summary continues showing all equipped items, tagged with `[covered by ...]` or `[visible under ...]`.
- **Reference-only handling for gendered hip descriptors** (`app/lt_enums.py`, `app/prompt_builder.py`):
  - Added `format_hip_description()` so `girly hips`, `womanly hips`, and `manly hips` are never echoed verbatim in Direct Mode (mapped to neutral proportions: `average hips`, `wide hips`, `straight hips`) and are sent as `(ref: girly/womanly/manly hips)` in LLM Mode and Appearance Summary.
  - Standard width descriptors containing `wide` or `narrow` (e.g., `very narrow hips`, `narrow hips`, `wide hips`, `very wide hips`, `extremely wide hips`, `absurdly wide hips`) continue to pass through verbatim.

### Changed
- **Updated all 3 built-in default LLM base prompts** (`app/config_store.py`, `config/default_settings.json`):
  - Updated `Default (Priority Order)`, `Concise Tag-Focused (SDXL / Pony / Illustrious)`, and `Descriptive Portrait Prose (Flux / SD3 / Natural)` to prohibit outputting covered/concealed underlayers unless displaced/open/visible and prohibit echoing `girly hips`, `womanly hips`, or `manly hips` verbatim while allowing `narrow`/`wide` hip terms directly.
- **Unit tests** (`tests/test_prompt_builder.py`, `tests/test_genitals_and_visibility.py`): Added coverage for concealed clothing detection, displacement/opening/transparency/crop-top/`<extraBlockedParts>` visibility, gendered vs. width hip rules, and all 3 built-in base prompts.

---

## [v1.02] — 2026-12-28

### Added
- **Reasoning effort control & tooltip** (`app/ui/settings_dialog.py`, `app/llm_client.py`, `app/models.py`, `app/config_store.py`, `config/default_settings.json`):
  - Added a `Reasoning` dropdown under **Sampling Parameters** with options `Default`, `Off`, `Low`, `Normal` (`medium`), `High`, and `Xhigh`, plus an `ⓘ` info icon with a tooltip explaining each level and warning that reasoning tokens consume `Max Tokens`.
  - Kept the `Reasoning` dropdown enabled even when **Use Backend / Model Default Sampling Settings** is checked.
  - Mapped selections per backend: `Default` omits reasoning parameters; `Off` disables where supported (`{"enabled": false}` on OpenRouter, `thinking: {"type": "disabled"}` on Anthropic, `thinkingBudget: 0` on Gemini, omitted on generic OpenAI-compatible endpoints to avoid HTTP 400); `Low`/`Normal`/`High`/`Xhigh` map to `reasoning_effort`, OpenRouter `reasoning.effort`, Anthropic `output_config.effort` (`xhigh` → `high`), and Gemini `thinkingConfig.thinkingLevel` (`xhigh` → `HIGH`).
- **Max context window reporting in connection test** (`app/llm_client.py`):
  - Added `fetch_openai_models_info()` and `_probe_kobold_max_context()` (via `/api/extra/true_max_context_length`), reporting `| Max context: <N> tokens` in `Test LLM Connection` when exposed by OpenAI-compatible, KoboldCpp, or Gemini endpoints (and `| Max context: not reported by endpoint` otherwise).
- **Debug crash-hold launcher** (`run_debug.bat`):
  - Runs `python -u main.py` streaming live output to `logs/debug_<timestamp>.log` and pauses on non-zero exit codes so crash tracebacks stay visible.

### Changed
- **Rebranded UI & metadata to `LT-AIPortrait-Bridge`** (`main.py`, `app/__init__.py`, `app/config_store.py`, `app/models.py`, `app/prompt_builder.py`, `app/ui/main_window.py`, `app/ui/settings_dialog.py`, `app/ui/styles.py`, `app/ui/__init__.py`, `config/comfyui_workflow_example.json`).
- **Default `max_tokens` raised to `1024`** (`config/default_settings.json`, `app/config_store.py`, `app/models.py`, `app/ui/settings_dialog.py`) to provide headroom for reasoning models.
- **Detachable `run.bat` launcher** (`run.bat`): Launches `pythonw main.py` detached (or `start "" python main.py` fallback without `/b`) and prints a clear notice that the terminal window can safely be closed.
- **Unit tests** (`tests/test_backends_and_llm.py`, `tests/test_cloud_and_launcher.py`): Added coverage for `max_tokens` default, `Reasoning` dropdown/tooltip/persistence, provider reasoning payloads, max context reporting/fallback, `LT-AIPortrait-Bridge` window titles, and `run.bat`/`run_debug.bat`.

---

## [v1.01] — 2026-12-28 02:56:52 -0300
**Commit:** `204fd07` — *Added better modded race skin color compatibility.*

### Fixed / Improved
- **Modded racial skin priority** (`app/prompt_builder.py`): Updated `_find_skin_covering()` to prioritize race/mod-specific `*_SKIN` coverings (such as `WarWar_alraune_skin` and `GURETO_nomu_skin`) over leftover `HUMAN` template coverings in character `bodyCore` data.
- **Tests** (`tests/test_slime_and_race_prompts.py`): Added coverage for `GURETO_nomu_subspecies_nomu`, `WarWar_alraune_subspecies_alraune`, and modded `*_SKIN` covering priority.

---

## [v1.00] — 2026-12-27 15:34:23 -0300
**Commit:** `29e2d63` — *Initial release of AIPortrait-Bridge*
*(Note: `.gitignore` was created at `2026-12-27 14:35:19 -0300` prior to pushing to GitHub. `LICENSE` using The Unlicense was added in commit `2ec009c` on `2026-12-28 02:42:36 -0300`, alongside removal of sample XML files from Git.)*

### Added
- **Standalone PySide6 Desktop App** (`main.py`, `run.bat`, `requirements.txt`, `app/ui/`):
  - Windows `run.bat` launcher checking Python and `requirements.txt` dependencies.
  - Scrollable, resizable tabbed **Settings** dialog (`Prompt & Styles`, `Race Prompts`, `LLM Providers`, `Image Backends`, `Paths`) with screen-aware initial sizing.
  - Mandatory **Prompt Review Dialog** before image generation (**Accept**, **Edit**, **Retry**, **Cancel**).
  - Non-blocking `QThread` workers for save parsing, LLM refinement, and image generation.
- **Save Scanner & XML Parser** (`app/save_parser.py`, `app/models.py`, `app/lt_enums.py`):
  - Scans `AutoSave_*.xml`, `QuickSave_*.xml`, and manual saves, auto-selecting the newest modified save.
  - Streaming `iterparse` parser for `<coreInfo>` (`id`, `version`, `secondsPassed`, `<date .../>`), `<playerCharacter>`, and `<NPC>`.
  - Character search/filtering and rich disambiguation panel (ID, display/known/generic names, race/subspecies, gender/femininity, age, height, bust with ref-only cup label, appearance summary, clothing slots/displacement, genital visibility, and weapons).
  - Modded race/subspecies/covering/colour support including `SLIME` / `SLIME_MAIN_*` (`bodyMaterial="SLIME"`), official `innoxia_*` / `dsg_*` / `norin_*`, and third-party mods (`GURETO`, `WarWar`, `Phobos_*`).
  - Penis and vagina parsing (including dual-genital characters) with `<displacedList>` clothing-coverage visibility gating.
- **Prompt Builder & Presets** (`app/prompt_builder.py`, `app/config_store.py`, `config/default_settings.json`):
  - Direct (no-LLM) and LLM-assisted prompt builders enforcing strict priority ordering.
  - Built-in styles (*Natural English*, *Danbooru Tags*, *Mixed*) plus user-editable custom styles pre-filled with mode-default formatting instructions.
  - Multiple editable **Base Prompt** presets with dropdown selector, **Equipped Clothes** vs. **Custom Clothes**, **Prefix/Postfix** Quality & Art Style (with empty fallback instruction), ref-only `(ref: ...)` heights/cup sizes/genital lengths, `otoko no ko` / `1boy` handling for `F_P_TRAP`/`N_P_TRAP`, and `ass` terminology.
  - Dedicated **Race Prompts** tab with independent **`Send to LLM (as extra guide)`** and **`Include in Direct Mode (no-LLM prompt)`** toggles.
  - Side-by-side **`Include Exposed Genitals in Prompts`** and **`Include Equipped Weapons`** toggles (both default OFF).
- **LLM & Image Backends** (`app/llm_client.py`, `app/image_backends.py`, `config/comfyui_workflow_example.json`):
  - Local LLM: OpenAI-Compatible API and KoboldCpp with **Use Backend / Model Default Sampling Settings** toggle (omits `temperature`/`top_p` while keeping `Timeout (s)` editable) and connection tests.
  - Local Image: ComfyUI / ComfyUI Desktop (API workflow JSON injection) and A1111 / Forge-neo (checkpoint, sampler, **Schedule Type / scheduler** via `/sdapi/v1/schedulers` with fallback, and LoRA weights defaulting to `1.0`).
  - Modular external/cloud backends (implemented from API docs, not live end-to-end tested) with NSFW / content-policy disclaimers: OpenRouter, DeepSeek, NovelAI Text & Image, OpenAI API & Images, Anthropic Claude, Google Gemini & Imagen, and AI Horde / Kobold Horde Text & Image.
- **Portrait Gallery & File Manager** (`app/portrait_manager.py`):
  - Saves unique filenames into `<Game Root>/data/images/<game_id>/characters/<character_id>/`, auto-creating missing directories.
  - Gallery preview and safe single-file **Delete Image** action.
- **Unit Test Suite** (`tests/`): Tests covering save parsing, prompt building, slime/race/weapon handling, genitals/displacement gating, portrait manager, A1111 scheduler, LLM default sampling, cloud payloads, launcher, and UI controls.
