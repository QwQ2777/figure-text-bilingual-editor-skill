#!/usr/bin/env python3
"""Phase 1 bilingual typography, scientific symbol & collision-free layout solver (G04).

Takes label_spec.json and produces:
  - layout_plan.json: exact atomic-unit wrapped lines, resolved primary/secondary font sizes,
    computed rendered bounding boxes, and pairwise / obstacle collision audit.
  - label_checklist.json: structured before->after audit checklist verifying symbol accuracy,
    qualifier preservation, and strict language-version compliance.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

# Atomic scientific expressions that MUST NOT be split across a line wrap
ATOMIC_SCI_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"[pnRαβγΔμ]\s*[=<>≤≥±]\s*[-+]?\d+(?:\.\d+)?(?:[×x\*]10[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹-]+)?"
    r"|(?:[-+]?\d+(?:\.\d+)?(?:\s*×\s*)?)?10[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+\s*(?:mol/L|M|mM|μM|nM|pM|g/L|mg/mL|μg/mL|m²·s⁻¹|cm⁻²|s⁻¹|Pa|K|Hz)?"
    r"|[-+]?\d+(?:\.\d+)?\s*(?:±\s*\d+(?:\.\d+)?\s*)?(?:°C|°F|°|μm|μM|μL|μg|nm|mm|cm|mL|mg/mL|μg/mL|kDa|kV|mV|Hz|kHz|MHz|mM|nM|pM|mol/L|wt%|vol%|%|min|h|s|ms|K|Pa|kPa|MPa|eV|keV|m²·s⁻¹|cm⁻²|s⁻¹|g/L|rpm)(?![A-Za-z])"
    r"|pH\s*\d+(?:\.\d+)?"
    r")"
)

ASCII_UNIT_PITFALLS = [
    (re.compile(r"\b\d+(?:\.\d+)?\s*u[mMLg]\b"), "ASCII 'u' micro-unit (expected Unicode 'μ')"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*degC\b"), "ASCII 'degC' (expected Unicode '°C')"),
    (re.compile(r"\+/-"), "ASCII '+/-' (expected Unicode '±')"),
]


def has_cjk(text: str) -> bool:
    return any(
        (0x4E00 <= ord(ch) <= 0x9FFF)
        or (0x3400 <= ord(ch) <= 0x4DBF)
        or (0x3000 <= ord(ch) <= 0x303F)
        or (0xFF00 <= ord(ch) <= 0xFFEF)
        for ch in (text or "")
    )


def has_latin_words(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]{2,}", text or ""))


def char_visual_units(ch: str) -> float:
    code = ord(ch)
    if (0x4E00 <= code <= 0x9FFF) or (0x3400 <= code <= 0x4DBF) or (0x3000 <= code <= 0x303F) or (0xFF00 <= code <= 0xFFEF):
        return 1.94
    if ch in "ilI1.,;:'|!()[] ":
        return 0.54
    if ch in "MWmw@#%&":
        return 1.28
    if ch.isupper():
        return 1.12
    return 0.96


def estimate_px(text: str, font_px: float, bold: bool = False) -> float:
    mult = 1.05 if bold else 1.0
    return sum(char_visual_units(ch) for ch in text) * font_px * 0.58 * mult


def tokenize_atomic(text: str) -> list[str]:
    """Split text into wrappable tokens while keeping scientific number+unit & opening brackets atomic."""
    text = (text or "").strip()
    if not text:
        return []
    raw_tokens: list[str] = []
    pos = 0
    for m in ATOMIC_SCI_RE.finditer(text):
        if m.start() > pos:
            raw_tokens.extend(_split_plain_segment(text[pos : m.start()]))
        raw_tokens.append(m.group(0))
        pos = m.end()
    if pos < len(text):
        raw_tokens.extend(_split_plain_segment(text[pos:]))

    # Attach orphan opening brackets ('(', '[', '（', '【') to the next token and closing punctuation to previous
    tokens: list[str] = []
    i = 0
    while i < len(raw_tokens):
        tok = raw_tokens[i]
        if not tok:
            i += 1
            continue
        if tok in ("(", "[", "（", "【") and i + 1 < len(raw_tokens):
            raw_tokens[i + 1] = tok + raw_tokens[i + 1]
            i += 1
            continue
        if tok[0] in (",", ".", ";", ":", ")", "]", "）", "，", "。", "、") and tokens:
            tokens[-1] += tok
            i += 1
            continue
        tokens.append(tok)
        i += 1
    return tokens


def _split_plain_segment(seg: str) -> list[str]:
    out: list[str] = []
    for part in re.findall(r"[^\s]+", seg):
        if has_cjk(part):
            buf = ""
            for ch in part:
                if has_cjk(ch):
                    if buf:
                        out.append(buf)
                        buf = ""
                    # Keep closing Chinese punctuation attached to previous token
                    if ch in "），。、；：！？》】" and out:
                        out[-1] += ch
                    else:
                        out.append(ch)
                else:
                    buf += ch
            if buf:
                out.append(buf)
        else:
            out.append(part)
    return out


def join_tokens(toks: list[str]) -> str:
    if not toks:
        return ""
    res = toks[0]
    for tok in toks[1:]:
        prev_cjk = has_cjk(res[-1])
        cur_cjk = has_cjk(tok[0])
        if prev_cjk and cur_cjk:
            res += tok
        elif tok[0] in ",.;:!?)]}），。；：！？" or res[-1] in "([{（【":
            res += tok
        else:
            res += " " + tok
    return res


def wrap_balanced(text: str, max_px: float, font_px: float, bold: bool = False) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    total_px = estimate_px(text, font_px, bold=bold)
    if total_px <= max_px:
        return [text]

    tokens = tokenize_atomic(text)
    if not tokens:
        return [text]

    def greedy_pack(limit_px: float) -> list[str]:
        lines: list[str] = []
        cur: list[str] = []
        for tok in tokens:
            cand = join_tokens(cur + [tok])
            if cur and estimate_px(cand, font_px, bold=bold) > limit_px:
                lines.append(join_tokens(cur))
                cur = [tok]
            else:
                cur.append(tok)
        if cur:
            lines.append(join_tokens(cur))
        return lines

    base_lines = greedy_pack(max_px)
    if len(base_lines) <= 1:
        return base_lines

    # Try tighter balanced target width to prevent lopsided 90% / 10% wraps
    k = len(base_lines)
    bal_limit = min(max_px, max(total_px / k * 1.18, max_px * 0.62))
    bal_lines = greedy_pack(bal_limit)
    if len(bal_lines) == k and max(estimate_px(l, font_px, bold=bold) for l in bal_lines) <= max_px:
        return bal_lines
    return base_lines


def compose_language_blocks(label: dict[str, Any], target_language: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ordered [(role, text), ...] where role is 'primary'|'secondary', plus any language violations."""
    en_txt = (label.get("target_en") or "").strip()
    zh_txt = (label.get("target_zh") or "").strip()
    lang = (label.get("target_language") or target_language or "en").strip().lower()
    violations: list[str] = []

    if lang == "en":
        if not en_txt:
            violations.append("Missing target_en for target_language='en'")
        if has_cjk(en_txt):
            violations.append(f"CJK character detected in English-only target_en: '{en_txt}'")
        return ([("primary", en_txt)] if en_txt else []), violations

    if lang == "zh":
        if not zh_txt:
            violations.append("Missing target_zh for target_language='zh'")
        return ([("primary", zh_txt)] if zh_txt else []), violations

    if lang in ("bilingual_zh_en", "bilingual"):
        if not zh_txt:
            violations.append("Missing target_zh for bilingual label")
        if not en_txt:
            violations.append("Missing target_en for bilingual label")
        if has_cjk(en_txt):
            violations.append(f"CJK character leaked into target_en: '{en_txt}'")
        blocks = []
        if zh_txt:
            blocks.append(("primary", zh_txt))
        if en_txt:
            blocks.append(("secondary", en_txt))
        return blocks, violations

    if lang == "bilingual_en_zh":
        if not en_txt:
            violations.append("Missing target_en for bilingual_en_zh label")
        if not zh_txt:
            violations.append("Missing target_zh for bilingual_en_zh label")
        if has_cjk(en_txt):
            violations.append(f"CJK character leaked into target_en: '{en_txt}'")
        blocks = []
        if en_txt:
            blocks.append(("primary", en_txt))
        if zh_txt:
            blocks.append(("secondary", zh_txt))
        return blocks, violations

    violations.append(f"Unsupported target_language: '{lang}'")
    return [], violations


def boxes_overlap(a: list[float], b: list[float], pad: float = 1.0) -> bool:
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def plan_single_label(
    label: dict[str, Any],
    target_language: str,
    typo: dict[str, Any],
    canvas: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    lid = label["label_id"]
    bbox = [float(v) for v in label.get("bbox", [40, 40, 220, 100])]
    box_w = max(40.0, bbox[2] - bbox[0])
    box_h = max(20.0, bbox[3] - bbox[1])
    pad_x = float(label.get("pad_x_px", 6.0))
    pad_y = float(label.get("pad_y_px", 4.0))
    avail_w = max(32.0, box_w - 2.0 * pad_x)
    avail_h = max(16.0, box_h - 2.0 * pad_y)

    base_fs = float(label.get("base_font_px", 12.0))
    min_fs = float(typo.get("min_font_px", 8.5))
    sec_scale = float(typo.get("secondary_scale", 0.85))
    lh_ratio = float(typo.get("line_height_ratio", 1.24))
    bi_gap = float(typo.get("bilingual_gap_px", 3.0))

    blocks, lang_violations = compose_language_blocks(label, target_language)

    # Solve optimal font size & wrapped lines to fit box cleanly without dropping a single character
    chosen_fs = base_fs
    chosen_lines: list[dict[str, Any]] = []
    total_h = 0.0
    max_line_w = 0.0

    fs = base_fs
    while True:
        cur_lines: list[dict[str, Any]] = []
        h_acc = 0.0
        w_max = 0.0
        for b_idx, (role, txt) in enumerate(blocks):
            is_bold = role == "primary"
            cur_fs = fs if is_bold else max(min_fs - 0.5, round(fs * sec_scale, 2))
            wrapped = wrap_balanced(txt, avail_w, cur_fs, bold=is_bold)
            if b_idx > 0 and wrapped:
                h_acc += bi_gap
            for ln in wrapped:
                lw = estimate_px(ln, cur_fs, bold=is_bold)
                w_max = max(w_max, lw)
                cur_lines.append(
                    {
                        "role": role,
                        "text": ln,
                        "font_px": round(cur_fs, 2),
                        "est_width_px": round(lw, 2),
                        "line_height_px": round(cur_fs * lh_ratio, 2),
                    }
                )
                h_acc += cur_fs * lh_ratio
        chosen_fs = round(fs, 2)
        chosen_lines = cur_lines
        total_h = round(h_acc, 2)
        max_line_w = round(w_max, 2)
        if total_h <= avail_h and max_line_w <= avail_w * 1.03:
            break
        if fs - 0.5 < min_fs:
            break
        fs = round(fs - 0.5, 2)

    # Compute actual rendered text bounding box centered vertically inside bbox
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0
    align = label.get("align", "center")
    if align == "left":
        rx1 = bbox[0] + pad_x
        rx2 = rx1 + max_line_w
    elif align == "right":
        rx2 = bbox[2] - pad_x
        rx1 = rx2 - max_line_w
    else:
        rx1 = cx - max_line_w / 2.0
        rx2 = cx + max_line_w / 2.0
    ry1 = cy - total_h / 2.0
    ry2 = cy + total_h / 2.0
    rendered_bbox = [round(rx1, 2), round(ry1, 2), round(rx2, 2), round(ry2, 2)]

    # Clamp inside canvas if needed
    cw = float(canvas.get("width_px", 800))
    ch = float(canvas.get("height_px", 400))
    margin = float(canvas.get("margin_px", 8))
    out_of_canvas = (
        rendered_bbox[0] < margin
        or rendered_bbox[1] < margin
        or rendered_bbox[2] > cw - margin
        or rendered_bbox[3] > ch - margin
    )

    # Full concatenated rendered text per language block for exact integrity checks
    full_rendered = "\n".join(ln["text"] for ln in chosen_lines)
    joined_norm = " ".join(full_rendered.split())

    # Verify required qualifiers & scientific symbols survived 100% verbatim
    missing_qualifiers = [
        q for q in label.get("required_qualifiers", []) if q not in full_rendered and q not in joined_norm
    ]
    missing_symbols = [
        s for s in label.get("required_symbols", []) if s not in full_rendered
    ]

    # Check ASCII pitfalls only if NOT intentionally present in target_en/target_zh
    pitfall_warnings: list[str] = []
    for pat, msg in ASCII_UNIT_PITFALLS:
        if pat.search(full_rendered):
            pitfall_warnings.append(msg)

    # Check whether any atomic scientific unit was broken across adjacent lines
    broken_unit_wraps: list[str] = []
    for i in range(len(chosen_lines) - 1):
        end_tok = chosen_lines[i]["text"].rstrip()
        nxt_tok = chosen_lines[i + 1]["text"].lstrip()
        if re.search(r"\d+$", end_tok) and re.match(r"^(?:°C|°F|μm|μM|μL|nm|mm|cm|mL|mg/mL|%|min|h|s|kDa)\b", nxt_tok):
            broken_unit_wraps.append(f"'{end_tok}' / '{nxt_tok}'")

    plan_item = {
        "label_id": lid,
        "svg_element_id": label.get("svg_element_id"),
        "location_hint": label.get("location_hint", ""),
        "target_bbox": bbox,
        "rendered_bbox": rendered_bbox,
        "align": align,
        "base_font_px": base_fs,
        "resolved_primary_font_px": chosen_fs,
        "resolved_secondary_font_px": round(max(min_fs - 0.5, chosen_fs * sec_scale), 2),
        "lines": chosen_lines,
        "total_height_px": total_h,
        "max_line_width_px": max_line_w,
        "fits_target_bbox": (total_h <= avail_h * 1.05 and max_line_w <= avail_w * 1.05),
        "out_of_canvas": out_of_canvas,
        "language_violations": lang_violations,
        "missing_qualifiers": missing_qualifiers,
        "missing_symbols": missing_symbols,
        "broken_unit_wraps": broken_unit_wraps,
        "pitfall_warnings": pitfall_warnings,
        "clear_bg_hex": label.get("clear_bg_hex"),
    }

    ok = (
        not lang_violations
        and not missing_qualifiers
        and not missing_symbols
        and not broken_unit_wraps
        and not out_of_canvas
    )
    checklist_item = {
        "label_id": lid,
        "location_hint": label.get("location_hint", ""),
        "error_types": label.get("error_types", []),
        "original_text": label.get("original_text", ""),
        "target_language": label.get("target_language") or target_language,
        "target_en": label.get("target_en"),
        "target_zh": label.get("target_zh"),
        "target_text_rendered": full_rendered,
        "wrap_lines": [ln["text"] for ln in chosen_lines],
        "resolved_font_px": chosen_fs,
        "required_symbols_present": len(missing_symbols) == 0,
        "qualifiers_preserved": len(missing_qualifiers) == 0,
        "language_compliant": len(lang_violations) == 0,
        "broken_unit_wrap": len(broken_unit_wraps) > 0,
        "overflow_or_overlap": out_of_canvas,
        "verification_status": "PASS" if ok else "WARN",
    }
    return plan_item, checklist_item


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Plan collision-free bilingual scientific typography & verify symbols/qualifiers."
    )
    parser.add_argument("--spec", required=True, help="Path to label_spec.json")
    parser.add_argument("--out-plan", required=True, help="Output path for layout_plan.json")
    parser.add_argument("--out-checklist", required=True, help="Output path for label_checklist.json")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    target_language = spec.get("target_language", "en")
    typo = spec.get("typography", {})
    canvas = spec.get("canvas", {})
    obstacles = spec.get("obstacles", [])

    plan_items: list[dict[str, Any]] = []
    checklist_items: list[dict[str, Any]] = []

    for lbl in spec.get("labels", []):
        pi, ci = plan_single_label(lbl, target_language, typo, canvas)
        plan_items.append(pi)
        checklist_items.append(ci)

    # Check pairwise label collisions & obstacle collisions
    overlaps: list[dict[str, Any]] = []
    for i in range(len(plan_items)):
        for j in range(i + 1, len(plan_items)):
            a, b = plan_items[i], plan_items[j]
            if boxes_overlap(a["rendered_bbox"], b["rendered_bbox"], pad=2.0):
                overlaps.append({"kind": "label_label", "a": a["label_id"], "b": b["label_id"]})
                checklist_items[i]["overflow_or_overlap"] = True
                checklist_items[j]["overflow_or_overlap"] = True
                checklist_items[i]["verification_status"] = "WARN"
                checklist_items[j]["verification_status"] = "WARN"
        for obs in obstacles:
            ob = [float(v) for v in obs["bbox"]]
            if boxes_overlap(plan_items[i]["rendered_bbox"], ob, pad=1.0):
                overlaps.append(
                    {"kind": "label_obstacle", "label": plan_items[i]["label_id"], "obstacle": obs.get("id", "obs")}
                )
                checklist_items[i]["overflow_or_overlap"] = True
                checklist_items[i]["verification_status"] = "WARN"

    summary = {
        "total_labels": len(plan_items),
        "overlap_count": len(overlaps),
        "qualifier_loss_count": sum(len(p["missing_qualifiers"]) for p in plan_items),
        "symbol_loss_count": sum(len(p["missing_symbols"]) for p in plan_items),
        "language_violation_count": sum(len(p["language_violations"]) for p in plan_items),
        "broken_unit_wrap_count": sum(len(p["broken_unit_wraps"]) for p in plan_items),
        "out_of_canvas_count": sum(1 for p in plan_items if p["out_of_canvas"]),
    }

    plan_payload = {
        "schema_version": "1.0",
        "case_id": spec.get("case_id"),
        "target_language": target_language,
        "summary": summary,
        "overlaps": overlaps,
        "labels": plan_items,
    }
    out_plan = Path(args.out_plan)
    out_plan.parent.mkdir(parents=True, exist_ok=True)
    out_plan.write_text(json.dumps(plan_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    checklist_payload = {
        "schema_version": "1.0",
        "case_id": spec.get("case_id"),
        "target_language": target_language,
        "total_labels": len(checklist_items),
        "verified_labels": sum(1 for c in checklist_items if c["verification_status"] == "PASS"),
        "items": checklist_items,
    }
    out_ck = Path(args.out_checklist)
    out_ck.parent.mkdir(parents=True, exist_ok=True)
    out_ck.write_text(json.dumps(checklist_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"Planned {len(plan_items)} labels ({target_language}): "
        f"overlaps={summary['overlap_count']}, qualifier_loss={summary['qualifier_loss_count']}, "
        f"symbol_loss={summary['symbol_loss_count']}, lang_violations={summary['language_violation_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
