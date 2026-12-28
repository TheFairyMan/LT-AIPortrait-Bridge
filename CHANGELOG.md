# Changelog — LT-AIPortrait-Bridge

All notable codebase updates to **LT-AIPortrait-Bridge** are documented here.
*(Timestamps reflect the local Git commit history in `-0300`. Changes limited solely to `README.md` or `.gitignore` are not required to be logged.)*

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
