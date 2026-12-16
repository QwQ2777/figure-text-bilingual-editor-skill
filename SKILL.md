---
name: figure-text-bilingual-editor
description: >-
  Use this skill to correct text typos, missing scientific symbols, units, and
  long-label crowding in scientific figures, and to produce strictly compliant
  English, Chinese, or Chinese-English bilingual layouts—guiding image-editing
  models via 6-block surgical freeze prompts and/or deterministic SVG/raster
  text patching—while preserving every non-target graphic, color, arrow, and
  logical relationship, and verifying accuracy across 10 hard invariants.
---

# Scientific Figure Text Correction & Bilingual Typography Skill (G04)

Accurately fix **typos, scientific symbols, SI units, long-label crowding, and
Chinese / English / bilingual typesetting** in scientific figures while keeping
**all non-target graphics, colors, arrows, and logical relationships strictly
unchanged**.

> **Core design principle**: Never edit figure text by loose paraphrasing or
> unverified one-shot image prompts. First lock every target label's exact
> verbatim replacement string, Unicode scientific symbols, and required language
> version in `label_spec.json`; solve multi-line wrapping and bilingual
> hierarchy without dropping any scientific qualifiers (`plan_bilingual_layout.py`);
> execute either via the container's image-editing model using a 6-block
> surgical freeze prompt (`compile_edit_prompt.py`) or deterministic SVG/raster
> surgical patching (`apply_text_layout.py`); generate a complete label
> verification checklist (`label_checklist.json` + `label_checklist.md`); and
> audit all 10 hard invariants (`verify_text_edits.py --strict`) plus visual
> inspection.

---

## 1. Scope & Non-Negotiable Guardrails

### In Scope
1. **Verbatim text, digit, symbol & unit correction**: Fix misspellings,
   garbled/missing Greek and math symbols (`α`, `β`, `γ`, `μ`, `Δ`, `±`, `×`,
   `≤`, `≥`, `°C`, `→`), chemical/numeric subscripts & superscripts (`CO₂`,
   `H₂O`, `10⁻⁶`, `m²·s⁻¹`), and non-standard unit formatting (`uM` → `μM`,
   `degC` → `°C`) strictly matching the provided target text.
2. **Strict language version control (`en`, `zh`, `bilingual_zh_en`, `bilingual_en_zh`)**:
   - Deliver **ONLY** the language version(s) requested by the case—never emit
     extra unrequested language variants.
   - **Anti-prompt-language-leak rule**: Never translate an English-target
     figure into Chinese simply because `task.md` or user instructions are
     written in Chinese!
3. **Long-label & bilingual layout without scientific truncation**:
   - **Never delete scientific qualifiers, experimental conditions, or units** to
     make a label shorter.
   - Solve crowding via semantic multi-line wrapping (never splitting a number
     from its unit, e.g., `37 °C` or `50 μm`), balanced line lengths, gentle
     font-size scaling above minimum legibility, clean bilingual vertical
     stacking, or non-overlapping anchor adjustment.
4. **Strict non-target graphic & relationship freeze**:
   - Preserve every curve, node box, icon, color, arrow, axis, and non-target
     label unchanged.
5. **Dual-track execution (adaptive to `environment/resources.yaml`)**:
   - **Track A (Image-Editing / Image-Generation Model Workflow)**: Primary path
     when `environment/resources.yaml` exposes an image-editing or image-gen
     model API; compiles surgical 6-block prompts (`compile_edit_prompt.py`)
     and supports targeted round-2 repair prompts (`--failed-audit`) for any
     label that fails visual/checklist inspection.
   - **Track B (Precision SVG / Raster Surgical Patching)**: Deterministic
     pixel-freezing raster patcher (`mode: "raster_patch"`) and vector SVG text
     replacer (`mode: "svg_patch"`) for editable SVGs, exact Unicode/CJK glyph
     compositing, or surgical post-repair when generative models misspell
     scientific symbols or drop CJK strokes.

### Out of Scope
- Inventing new scientific terminology translations not provided in the case
  glossary or replacement table.
- Re-designing figure aesthetics, changing color palettes, or altering data
  points/logical connections outside target text regions.

### Hard Integrity Rules
1. **Read actual inputs first**: Inspect `/input/case.json`, `task.md`,
   `environment/resources.yaml`, the original figure(s), and any glossary or
   replacement tables before planning edits. Snapshot `/input/` read-only to
   `/app/work/raw_snapshot/`.
2. **Deliver actual updated figures + label checklist + `result.json`**: Produce
   the actual updated figure image file(s) (matching exact requested language
   version), `label_checklist.json` & `label_checklist.md`, and
   `/app/output/result.json` with `case_id` and every `output_contract` field.
3. **Zero fabricated checks**: Report honestly which checks ran (deterministic
   XML/pixel diff, layout bounds, OCR if installed, visual inspection) and flag
   any residual ambiguity in `uncertainty`.

---

## 2. Runtime Paths & Bundled Toolkit

Locate `SKILL_DIR` at runtime (typically `/skills/weekly-skill`):

| Script / Resource | Purpose |
|---|---|
| `scripts/inspect_text_case.py` | Phase 0: Snapshots `/input/` + SHA-256, parses `case.json`/`output_contract`/`environment/resources.yaml`, inventories figures & glossaries, detects image-edit APIs, installed CJK/Latin fonts, and OCR tools. |
| `scripts/plan_bilingual_layout.py` | Phase 1: Audits exact Unicode symbols/units & language lock, verifies zero qualifier deletion, solves unbreakable-unit multi-line wrapping & bilingual stacking, checks bounding-box overlaps, and emits `layout_plan.json` + draft `label_checklist.json`. |
| `scripts/compile_edit_prompt.py` | Track A compiler: Builds a surgical 6-block image-editing prompt (freezing non-target graphics, locking language version, listing verbatim replacements with Unicode callouts & exact line breaks) plus targeted repair prompts from failed audits. |
| `scripts/apply_text_layout.py` | Track B engine: Applies exact verified text/bilingual updates to editable `.svg` figures (100% preserving non-target SVG elements) or raster `.png` figures (100% freezing pixels outside target bboxes with local background sampling + crisp CJK/Latin TrueType rendering), and emits `label_checklist.json`, `label_checklist.md`, and `edit_manifest.json`. |
| `scripts/verify_text_edits.py` | Phase 4 auditor: Independently verifies 10 hard invariants (`T1`–`T10`) covering verbatim symbols, zero qualifier deletion, strict language version compliance, line-wrap hygiene, zero collisions, non-target pixel/SVG preservation, deliverable integrity, checklist completeness, `result.json` contract, and SHA-256 provenance. |
| `templates/label_spec_template.json` | Canonical per-label replacement, symbol, language, and bbox specification template. |
| `templates/label_checklist_template.json` | Structured label-by-label audit checklist template. |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` contract template. |
| `references/bilingual_typography_guide.md` | Scientific symbol rules, SI unit non-breaking rules, CJK-Latin bilingual hierarchy, and image-edit freeze prompt guidelines. |
| `examples/synthetic_bilingual_case/` | Minimal **synthetic** SVG typo/symbol/long-label/bilingual walkthrough (illustrative only; never treat as formal benchmark data). |

---

## 3. Budget-Aware 6-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Case, Original Figure, Glossary & Resource Discovery (Requests 1–5)
1. Read `/input/case.json`, `task.md`, and `environment/resources.yaml` (identify
   available image-editing/generation APIs, font paths, and exact `output_contract`).
2. Run the forensic case inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_text_case.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```
3. Visually inspect the original figure (when multimodal vision is available) to
   confirm every erroneous label's exact location, surrounding graphic elements,
   background color, font style, and alignment.

### Phase 1 — Lock Verbatim Text, Language Policy & Layout Plan (Requests 6–16)
1. Author `/app/work/label_spec.json` from the case inputs:
   - Lock `target_language` (`"en"`, `"zh"`, `"bilingual_zh_en"`, or `"bilingual_en_zh"`).
   - Transcribe every replacement string **verbatim** from the case / glossary
     with exact Unicode scientific symbols (`μ`, `°C`, `±`, `α`, `β`, `Δ`, `₂`, `⁻¹`).
   - Record `required_qualifiers` (every number, unit, condition, and scientific
     modifier that MUST NOT be deleted) and target `bbox` / `location_hint`.
2. Run the bilingual layout & symbol planner:
   ```bash
   python3 "${SKILL_DIR}/scripts/plan_bilingual_layout.py" \
     --spec /app/work/label_spec.json \
     --out-plan /app/work/layout_plan.json \
     --out-checklist /app/output/label_checklist.json
   ```
3. Confirm zero layout warnings (`overlap_count == 0`, `qualifier_loss == 0`,
   `language_violations == 0`).

### Phase 2 — Execute Text Correction & Bilingual Typesetting (Requests 17–34)
Choose Track A, Track B, or Track A → Track B surgical repair according to
`environment/resources.yaml` and the source figure format:
- **Track A (Image-Editing Model via `environment/resources.yaml`)**:
  1. Compile the 6-block surgical freeze prompt:
     ```bash
     python3 "${SKILL_DIR}/scripts/compile_edit_prompt.py" \
       --spec /app/work/label_spec.json \
       --plan /app/work/layout_plan.json \
       --out /app/work/edit_prompt.json
     ```
  2. Invoke the container's image-editing model with the original figure +
     `compiled_prompt`, saving the updated image to the exact output path
     specified in `case.json -> output_contract`.
  3. Visually inspect every edited label character-by-character against
     `label_spec.json` AND verify non-target graphics are untouched. If any
     single symbol, CJK glyph, or line break is flawed, run a targeted repair
     pass (`compile_edit_prompt.py --failed-audit ...`) OR apply precision
     surgical patching (`apply_text_layout.py --mode raster_patch`) strictly on
     the flawed bbox!
- **Track B (Deterministic SVG Patch or Pixel-Freezing Raster Patch)**:
  ```bash
  python3 "${SKILL_DIR}/scripts/apply_text_layout.py" \
    --spec /app/work/label_spec.json \
    --plan /app/work/layout_plan.json \
    --out-dir /app/output \
    --work-dir /app/work
  ```
  *(Emits updated `.svg`/`.png` strictly matching the requested language version,
  plus `label_checklist.json`, `label_checklist.md`, and `edit_manifest.json`.)*

### Phase 3 — Early Deliverable Checkpoint (Requests 35–40)
Immediately write `/app/output/result.json` containing `case_id`, **every**
`output_contract` key, exact path(s) to the updated figure(s) (requested
language version(s) ONLY), paths to `label_checklist.json` and
`label_checklist.md`, `status`, `sources`, and honest `uncertainty`.

### Phase 4 — Independent 10-Invariant Audit & Visual Proofread (Requests 41–54)
1. Run the independent text & bilingual audit:
   ```bash
   python3 "${SKILL_DIR}/scripts/verify_text_edits.py" \
     --spec /app/work/label_spec.json \
     --plan /app/work/layout_plan.json \
     --output-dir /app/output \
     --case-json /input/case.json \
     --require-result-json \
     --strict
   ```
2. Visually inspect the final rendered PNG (magnifying dense labels, Greek
   symbols, sub/superscripts, CJK glyphs, and non-target arrows/curves) to
   confirm publication-grade clarity and zero unintended edits.
3. Remediate any failed check (`T1`–`T10`) and re-run until `10/10 PASS`.

### Phase 5 — Final Provenance & Handoff (Requests 55–58)
Confirm `/input/` is unmodified, no unrequested extra language images were
left inside `/app/output/`, and all required outputs (`<updated_figure>`,
`label_checklist.json`, `label_checklist.md`, `edit_manifest.json`,
`verification_report.json`, `result.json`) are present and verified.

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Chinese task prompt asking to fix an English figure** | Read `target_language` strictly from the case specification (`"en"`). `plan_bilingual_layout.py` and `verify_text_edits.py` Invariant `T3` reject any CJK character leaking into an `"en"` figure. |
| **Short label replaced by long multi-clause scientific label** | NEVER drop qualifiers/units (`T2`). Wrap cleanly across 2–3 balanced lines, keep number+unit atomic (`37 °C`, `50 μm`), adjust font size within `[min_font_px, base_font_px]`, and expand/offset anchor cleanly away from curves/arrows. |
| **Bilingual stacking crowding** | Render primary language line bold/larger (`1.0x`) and secondary language line compact (`0.84x`–`0.88x`, muted dark slate) with tight intra-pair leading (`1.18x`) and clear inter-label margins (`>= 6 px`). |
| **Image-gen model mangles `μ`, `°C`, `CO₂`, or CJK strokes** | Detect during visual proofread; either regenerate via `compile_edit_prompt.py --failed-audit` with explicit Unicode descriptions OR composite the exact target bbox cleanly using `apply_text_layout.py --mode raster_patch` while freezing 100% of outside pixels. |
| **Missing CJK font in minimal Linux container** | `inspect_text_case.py` and `apply_text_layout.py` automatically search system font directories (`Noto Sans CJK`, `WenQuanYi`, `Source Han Sans`, `Droid Sans Fallback`, `Microsoft YaHei`, `SimHei`) and log `missing_cjk_font` explicitly in `exceptions.json` instead of silently outputting tofu squares (`□□□`). |
| **Unrequested extra language files** | Delete any intermediate drafts from `/app/output/`; keep drafts in `/app/work/`. Invariant `T3` flags any extra language figure in `/app/output/`. |

---

## 5. Additional Resources in This Skill

- Scientific symbol & bilingual typography guide: [references/bilingual_typography_guide.md](./references/bilingual_typography_guide.md)
- Label specification template: [templates/label_spec_template.json](./templates/label_spec_template.json)
- Label checklist template: [templates/label_checklist_template.json](./templates/label_checklist_template.json)
- Output contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic walkthrough (example only): [examples/synthetic_bilingual_case/example_command.md](./examples/synthetic_bilingual_case/example_command.md)
