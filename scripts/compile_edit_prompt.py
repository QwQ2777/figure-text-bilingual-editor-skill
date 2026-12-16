#!/usr/bin/env python3
"""Track A compiler: build 6-block surgical freeze prompts for image-editing models (G04).

Compiles label_spec.json + layout_plan.json into a deterministic prompt instructing
an image-editing / image-generation model to fix ONLY target text labels with exact
Unicode scientific symbols, line breaks, and requested language version while freezing
every non-target graphic, color, arrow, and logical relationship.

Also supports `--failed-audit verification_report.json` to synthesize a targeted
round-2 repair prompt restricted to failed labels.
"""

from __future__ import annotations

import argparse
import json
import unicodedata
from pathlib import Path
from typing import Any


def describe_special_symbols(text: str) -> list[str]:
    notes: list[str] = []
    seen: set[str] = set()
    for ch in text:
        code = ord(ch)
        if code > 127 and not (0x4E00 <= code <= 0x9FFF) and ch not in "，。、；：！？（）【】《》“”‘’":
            if ch not in seen:
                seen.add(ch)
                name = unicodedata.name(ch, "UNICODE_SYMBOL")
                notes.append(f"'{ch}' (U+{code:04X} {name})")
    return notes


def build_language_lock(target_language: str) -> str:
    lang = (target_language or "en").lower()
    if lang == "en":
        rule = (
            "STRICT ENGLISH-ONLY OUTPUT: Render ALL target labels in English ONLY. "
            "Do NOT translate any label into Chinese—even if these instructions or task notes contain Chinese. "
            "Output ONLY the single English figure; do not generate extra Chinese or bilingual variants."
        )
    elif lang == "zh":
        rule = (
            "STRICT CHINESE-ONLY OUTPUT: Render ALL target labels in Chinese ONLY (preserving standard SI unit symbols "
            "and chemical formulas such as μM, °C, nm, pH, CO₂). Do NOT add unrequested English duplicates."
        )
    elif lang == "bilingual_en_zh":
        rule = (
            "STRICT BILINGUAL (ENGLISH ABOVE CHINESE) OUTPUT: Stack the exact English line(s) on top (bold, primary size) "
            "and the exact Chinese line(s) directly below (~85% size, clean secondary weight) for every target label."
        )
    else:
        rule = (
            "STRICT BILINGUAL (CHINESE ABOVE ENGLISH) OUTPUT: Stack the exact Chinese line(s) on top (bold, primary size) "
            "and the exact English line(s) directly below (~85% size, clean secondary weight) for every target label."
        )
    return f"[LANGUAGE_VERSION_LOCK]\nTarget Language Mode: {lang}\n{rule}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile 6-block surgical freeze prompt for scientific figure text editing."
    )
    parser.add_argument("--spec", required=True, help="Path to label_spec.json")
    parser.add_argument("--plan", required=True, help="Path to layout_plan.json")
    parser.add_argument("--out", required=True, help="Output JSON path for edit_prompt.json")
    parser.add_argument(
        "--failed-audit",
        default=None,
        help="Optional verification_report.json to build a targeted round-2 repair prompt",
    )
    args = parser.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    plan_by_id = {item["label_id"]: item for item in plan.get("labels", [])}

    failed_ids: set[str] | None = None
    audit_notes: list[str] = []
    if args.failed_audit and Path(args.failed_audit).is_file():
        audit = json.loads(Path(args.failed_audit).read_text(encoding="utf-8"))
        failed_ids = set()
        for chk in audit.get("checks", []):
            if chk.get("status") != "PASS":
                for iss in chk.get("details", {}).get("issues", []):
                    audit_notes.append(f"{chk['id']}: {iss}")
                    for lbl in spec.get("labels", []):
                        if lbl["label_id"] in str(iss):
                            failed_ids.add(lbl["label_id"])
        if not failed_ids:
            failed_ids = None

    target_lang = spec.get("target_language", "en")
    typo = spec.get("typography", {})

    b1_freeze = "\n".join(
        [
            "[EDIT_SCOPE_AND_FREEZE_LOCK]",
            f"Source Figure: {spec.get('source_figure_path')}",
            "SURGICAL EDIT ONLY: Modify ONLY the explicitly enumerated target text labels below.",
            "FREEZE 100% OF NON-TARGET ELEMENTS: Keep all curves, data points, axes, ticks, icons, boxes, colors, "
            "gradients, arrows, connectors, borders, aspect ratio, background texture, and unedited labels identical to the original image.",
        ]
    )

    b2_lang = build_language_lock(target_lang)

    table_lines = [
        "[VERBATIM_LABEL_REPLACEMENT_TABLE]",
        "Replace each target label with the EXACT verbatim text and line breaks below (zero spelling errors, zero dropped qualifiers):",
    ]
    labels_included = []
    for idx, lbl in enumerate(spec.get("labels", []), start=1):
        lid = lbl["label_id"]
        if failed_ids is not None and lid not in failed_ids:
            continue
        labels_included.append(lid)
        p_item = plan_by_id.get(lid, {})
        lines_txt = [ln["text"] for ln in p_item.get("lines", [])]
        rendered_repr = " \\n ".join(lines_txt)
        sym_notes = describe_special_symbols(" ".join(lines_txt))
        sym_str = f" | Special Unicode symbols: {', '.join(sym_notes)}" if sym_notes else ""
        quals = lbl.get("required_qualifiers", [])
        qual_str = f" | MUST KEEP qualifiers: {quals}" if quals else ""
        table_lines.append(
            f"  {idx}. [{lid}] Location: {lbl.get('location_hint', 'as indicated')} | bbox={lbl.get('bbox')}\n"
            f"     OLD TEXT: \"{lbl.get('original_text', '')}\"\n"
            f"     NEW VERBATIM TEXT (exact line breaks): \"{rendered_repr}\"\n"
            f"     Target font size: ~{p_item.get('resolved_primary_font_px', lbl.get('base_font_px', 12))}px "
            f"(align={lbl.get('align', 'center')}){sym_str}{qual_str}"
        )
    b3_table = "\n".join(table_lines)

    b4_typo = "\n".join(
        [
            "[TYPOGRAPHY_AND_COLLISION_RULES]",
            f"Font Pairing: Clean sans-serif Latin ({typo.get('latin_font', 'DejaVu Sans / Arial')}) paired with clean Hei/Sans CJK ({typo.get('cjk_font', 'Noto Sans CJK SC')}) when Chinese is required.",
            f"Hierarchy: Primary text bold ({typo.get('primary_color_hex', '#111827')}); bilingual secondary language ~{int(round(float(typo.get('secondary_scale', 0.85)) * 100))}% size ({typo.get('secondary_color_hex', '#374151')}).",
            "Spacing & Anti-Collision: Keep every number attached to its unit on the same line (e.g., '37 °C', '50 μM'). "
            "Maintain crisp padding away from box borders, arrows, and curves—zero overlapping text or occluded visual elements.",
        ]
    )

    b5_neg = "\n".join(
        [
            "[NEGATIVE_CONSTRAINTS]",
            "- DO NOT delete, abbreviate, or paraphrase any scientific qualifier, unit, concentration, temperature, or p-value to save space.",
            "- DO NOT alter any non-target graphic, arrow direction, node count, curve shape, color scheme, or unedited label.",
            "- DO NOT replace Unicode symbols (μ, °C, ±, α, β, Δ, CO₂, 10⁻⁶) with ASCII hacks (u, degC, +/-).",
            "- DO NOT leak Chinese characters into an English-only figure or invent extra unrequested language variants.",
            "- DO NOT produce blurry, garbled, mirrored, or missing-stroke CJK characters.",
        ]
    )

    blocks: dict[str, str] = {
        "EDIT_SCOPE_AND_FREEZE_LOCK": b1_freeze,
        "LANGUAGE_VERSION_LOCK": b2_lang,
        "VERBATIM_LABEL_REPLACEMENT_TABLE": b3_table,
        "TYPOGRAPHY_AND_COLLISION_RULES": b4_typo,
        "NEGATIVE_CONSTRAINTS": b5_neg,
    }
    prompt_parts = [b1_freeze, b2_lang, b3_table, b4_typo, b5_neg]

    if audit_notes:
        b6_repair = "\n".join(
            [
                "[ITERATIVE_REPAIR_PATCH_MODE]",
                "This is a targeted repair pass addressing ONLY the audit findings below while keeping all already-correct regions frozen:",
                *[f"  - {n}" for n in audit_notes[:12]],
            ]
        )
        blocks["ITERATIVE_REPAIR_PATCH_MODE"] = b6_repair
        prompt_parts.append(b6_repair)

    payload = {
        "schema_version": "1.0",
        "case_id": spec.get("case_id"),
        "target_language": target_lang,
        "is_repair_pass": bool(audit_notes),
        "labels_targeted": labels_included,
        "blocks": blocks,
        "compiled_prompt": "\n\n".join(prompt_parts),
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Compiled surgical edit prompt ({len(labels_included)} target labels, repair={bool(audit_notes)}) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
