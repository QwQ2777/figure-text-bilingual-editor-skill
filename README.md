# Figure Text Correction & Bilingual Typography Skill (`figure-text-bilingual-editor`)

A reusable Agentic Science Skill (G04) for **correcting text typos, missing scientific symbols, SI units, long-label crowding, and English / Chinese / bilingual typesetting in scientific figures**—supporting both 6-block surgical image-editing prompts (Track A) and deterministic SVG / pixel-freezing raster surgical patching (Track B)—while strictly preserving all non-target graphics, colors, arrows, and logical relationships.

## Key Capabilities

- **Scientific Symbol, Unit & Qualifier Lock (`scripts/plan_bilingual_layout.py`)**: Enforces exact Unicode symbols (`μ`, `°C`, `±`, `α`, `β`, `Δ`, `CO₂`, `10⁻⁶`), forbids deleting scientific qualifiers/units to shorten labels, keeps number+unit pairs and opening brackets atomic during balanced multi-line wrapping, and audits pairwise / obstacle bounding-box collisions before rendering.
- **Strict Language Version Control**: Supports `en`, `zh`, `bilingual_zh_en`, and `bilingual_en_zh`, enforces the anti-prompt-language-leak rule (never translating an English-target figure into Chinese simply because the prompt is in Chinese), and delivers ONLY the requested language version(s).
- **Dual-Track Execution**:
  - **Track A (`scripts/compile_edit_prompt.py`)**: Compiles deterministic 6-block surgical freeze prompts (`EDIT_SCOPE_AND_FREEZE_LOCK`, `LANGUAGE_VERSION_LOCK`, `VERBATIM_LABEL_REPLACEMENT_TABLE` with explicit Unicode codepoint callouts, `TYPOGRAPHY_AND_COLLISION_RULES`, `NEGATIVE_CONSTRAINTS`, plus `--failed-audit` targeted `ITERATIVE_REPAIR_PATCH_MODE`) for image-editing models.
  - **Track B (`scripts/apply_text_layout.py`)**: Precision `svg_patch` (100% byte-identical non-target SVG elements) and pixel-freezing `raster_patch` (100.0% unchanged pixels outside target label bboxes, local border-median background sampling, seamless CJK + Latin + scientific sub/superscript rendering), emitting `label_checklist.json`, `label_checklist.md`, and `edit_manifest.json`.
- **Independent 10-Invariant Auditor (`scripts/verify_text_edits.py`)**: Audits `T1`–`T10` directly against on-disk deliverables.

## Directory Structure

```text
.
├── SKILL.md                               # Main Skill specification & 6-phase playbook
├── SUBMISSION.md                          # Submission overview (好任务 / 好作品 / 好效果)
├── README.md                              # Project documentation
├── GITHUB_URL.txt                         # Public GitHub repository URL
├── scripts/
│   ├── inspect_text_case.py               # Phase 0 forensic inspector, font & tool discovery
│   ├── plan_bilingual_layout.py           # Phase 1 symbol/language lock & collision-free layout solver
│   ├── compile_edit_prompt.py             # Track A 6-block surgical freeze & repair prompt compiler
│   ├── apply_text_layout.py               # Track B SVG patcher & pixel-freezing raster patcher
│   ├── verify_text_edits.py               # Independent 10-invariant (T1-T10) auditor
│   └── run_self_test.py                   # Offline synthetic 5-suite self-test runner
├── templates/
│   ├── label_spec_template.json           # Canonical per-label replacement & bbox template
│   ├── label_checklist_template.json      # Structured label verification checklist template
│   └── result_contract_template.json      # /app/output/result.json contract template
├── references/
│   └── bilingual_typography_guide.md      # Scientific Unicode, unit wrapping & bilingual rules
└── examples/
    └── synthetic_bilingual_case/          # Minimal synthetic SVG + glossary walkthrough
```

## Quick Offline Self-Test

```bash
python3 -B scripts/run_self_test.py
```

Requires Python 3.10+ (`matplotlib`, `numpy`, `pillow` for raster PNG preview / surgical patching).
