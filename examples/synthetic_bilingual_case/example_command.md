# Synthetic Bilingual & Symbol-Correction Walkthrough (Illustrative Example Only)

> **Disclaimer**: All figures, labels, and glossaries in this folder are **minimal synthetic examples** created strictly for offline verification and usage demonstration. Never treat them as official benchmark data.

## 1. Inspect Inputs & Fonts

```bash
python3 ../../scripts/inspect_text_case.py \
  --input-dir . \
  --work-dir /tmp/g04_demo_work
```

## 2. Plan Collision-Free Bilingual Layout & Symbol Check

```bash
python3 ../../scripts/plan_bilingual_layout.py \
  --spec label_spec_bilingual.json \
  --out-plan /tmp/g04_demo_work/layout_plan.json \
  --out-checklist /tmp/g04_demo_out/label_checklist.json
```

## 3. Compile 6-Block Surgical Image-Editing Prompt (Track A)

```bash
python3 ../../scripts/compile_edit_prompt.py \
  --spec label_spec_bilingual.json \
  --plan /tmp/g04_demo_work/layout_plan.json \
  --out /tmp/g04_demo_work/edit_prompt.json
```

## 4. Apply Precision Text Layout & Render PNG Preview (Track B)

```bash
python3 ../../scripts/apply_text_layout.py \
  --spec label_spec_bilingual.json \
  --plan /tmp/g04_demo_work/layout_plan.json \
  --out-dir /tmp/g04_demo_out \
  --work-dir /tmp/g04_demo_work
```

## 5. Run Independent 10-Invariant Audit (`T1`–`T10`)

```bash
python3 ../../scripts/verify_text_edits.py \
  --spec label_spec_bilingual.json \
  --plan /tmp/g04_demo_work/layout_plan.json \
  --output-dir /tmp/g04_demo_out \
  --strict
```
