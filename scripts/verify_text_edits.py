#!/usr/bin/env python3
"""Independent 10-invariant (T1-T10) auditor for scientific figure text correction & bilingual typography (G04).

Audits actual on-disk deliverables (updated PNG/SVG, source figure, label_spec.json,
layout_plan.json, label_checklist.json/md, edit_manifest.json, and optionally result.json):
  T1  Verbatim text, digit & scientific symbol accuracy
  T2  Zero deletion of scientific qualifiers/units/conditions
  T3  Strict language version compliance (no EN->ZH prompt leak, no extra language outputs)
  T4  Typography, minimum legibility & atomic number-unit line-wrap hygiene
  T5  Zero AABB label/obstacle collisions & canvas margin bounds
  T6  Strict non-target graphic preservation (SVG canonical non-target hash or raster outside-bbox pixel diff)
  T7  Image deliverable integrity (PNG header, resolution, non-blank variance, valid SVG XML)
  T8  Label verification checklist completeness (label_checklist.json + label_checklist.md)
  T9  result.json & case.json output_contract compliance
  T10 SHA-256 provenance integrity across manifest and on-disk deliverables
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def has_cjk(text: str) -> bool:
    return any(
        (0x4E00 <= ord(ch) <= 0x9FFF)
        or (0x3400 <= ord(ch) <= 0x4DBF)
        or (0x3000 <= ord(ch) <= 0x303F)
        or (0xFF00 <= ord(ch) <= 0xFFEF)
        for ch in (text or "")
    )


def norm_ws(text: str) -> str:
    return " ".join((text or "").split())


def boxes_overlap(a: list[float], b: list[float], pad: float = 1.0) -> bool:
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def extract_svg_target_texts(svg_path: Path) -> dict[str, dict[str, Any]]:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    out: dict[str, dict[str, Any]] = {}
    for el in root.iter():
        if strip_ns(el.tag) != "text":
            continue
        lid = el.attrib.get("data-label-id")
        if not lid:
            continue
        tspans = [ch for ch in el if strip_ns(ch.tag) == "tspan"]
        if tspans:
            lines = [(ts.text or "") for ts in tspans]
            roles = [ts.attrib.get("data-line-role", "primary") for ts in tspans]
            sizes = [float(re.search(r"[-+]?(?:\d*\.\d+|\d+)", ts.attrib.get("font-size", "12")).group(0)) for ts in tspans]  # type: ignore[union-attr]
        else:
            lines = [norm_ws("".join(el.itertext()))]
            roles = ["primary"]
            sizes = [12.0]
        out[lid] = {
            "lines": lines,
            "roles": roles,
            "sizes": sizes,
            "full_text": "\n".join(lines),
            "verbatim_attr": el.attrib.get("data-verbatim-text", ""),
        }
    return out


def canonical_non_target_svg_hash(svg_path: Path, target_ids: set[str], target_svg_ids: set[str], target_orig_texts: set[str]) -> str:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    items: list[str] = []

    def walk(el: ET.Element) -> None:
        tag = strip_ns(el.tag)
        if tag == "svg":
            for ch in el:
                walk(ch)
            return
        if tag == "text":
            lid = el.attrib.get("data-label-id", "")
            eid = el.attrib.get("id", "")
            txt = norm_ws("".join(el.itertext()))
            if lid in target_ids or eid in target_svg_ids or txt in target_orig_texts:
                return
        # Record structural tag + attributes (excluding transient data-target-language on root)
        attrs = sorted(
            (k, v) for k, v in el.attrib.items() if not k.startswith("data-target-language")
        )
        txt_part = norm_ws(el.text or "") if tag == "text" else ""
        items.append(f"{tag}:{attrs}:{txt_part}")
        for ch in el:
            walk(ch)

    walk(root)
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()


def check_raster_non_target_preservation(
    src_img: Path,
    out_img: Path,
    spec: dict[str, Any],
    plan: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    if importlib.util.find_spec("PIL") is None or importlib.util.find_spec("numpy") is None:
        return True, {"skipped": "PIL or numpy unavailable"}

    import numpy as np  # type: ignore
    from PIL import Image  # type: ignore

    with Image.open(src_img) as s_im, Image.open(out_img) as o_im:
        s_rgb = s_im.convert("RGB")
        o_rgb = o_im.convert("RGB")
        if s_rgb.size != o_rgb.size:
            return False, {"error": f"Image size drifted: {s_rgb.size} -> {o_rgb.size}"}
        s_arr = np.asarray(s_rgb, dtype=np.int16)
        o_arr = np.asarray(o_rgb, dtype=np.int16)

    h, w = s_arr.shape[:2]
    spec_w = float((spec.get("canvas") or {}).get("width_px", w))
    spec_h = float((spec.get("canvas") or {}).get("height_px", h))
    sx = w / max(1.0, spec_w)
    sy = h / max(1.0, spec_h)

    mask = np.ones((h, w), dtype=bool)
    for p in plan.get("labels", []):
        bx1, by1, bx2, by2 = p["target_bbox"]
        x1 = max(0, int(round(bx1 * sx)) - 1)
        y1 = max(0, int(round(by1 * sy)) - 1)
        x2 = min(w, int(round(bx2 * sx)) + 1)
        y2 = min(h, int(round(by2 * sy)) + 1)
        mask[y1:y2, x1:x2] = False

    if not mask.any():
        return True, {"note": "All pixels inside target bboxes"}

    diff = np.abs(s_arr[mask] - o_arr[mask])
    max_diff = int(diff.max())
    mae = float(diff.mean())
    unchanged_pct = float((diff.max(axis=1) == 0).mean() * 100.0)
    ok = unchanged_pct >= 99.5 and mae < 1.0
    return ok, {
        "outside_bbox_pixels": int(mask.sum()),
        "unchanged_pct": round(unchanged_pct, 4),
        "outside_mae": round(mae, 5),
        "outside_max_abs_diff": max_diff,
    }


def check_png_integrity(png_path: Path) -> tuple[bool, dict[str, Any]]:
    meta: dict[str, Any] = {"exists": png_path.is_file()}
    if not png_path.is_file():
        return False, meta
    raw = png_path.read_bytes()
    meta["size_bytes"] = len(raw)
    if len(raw) < 2048 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        meta["error"] = "Invalid PNG header or tiny file"
        return False, meta
    w, h = struct.unpack(">II", raw[16:24])
    meta["width_px"] = int(w)
    meta["height_px"] = int(h)
    if w < 200 or h < 120:
        meta["error"] = f"PNG resolution too low: {w}x{h}"
        return False, meta

    if importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("numpy") is not None:
        import numpy as np  # type: ignore
        from PIL import Image  # type: ignore

        with Image.open(png_path) as im:
            arr = np.asarray(im.convert("RGB"), dtype=np.float32)
            std_val = float(arr.std())
            meta["rgb_std"] = round(std_val, 3)
            if std_val < 1.0:
                meta["error"] = f"PNG appears blank (rgb_std={std_val:.3f})"
                return False, meta
    return True, meta


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify 10 hard invariants (T1-T10) for scientific figure text correction & bilingual layout."
    )
    parser.add_argument("--spec", required=True, help="Path to label_spec.json")
    parser.add_argument("--plan", required=True, help="Path to layout_plan.json")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--case-json", default=None, help="Optional path to case.json")
    parser.add_argument("--require-result-json", action="store_true", help="Require valid result.json")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any invariant fails")
    parser.add_argument("--report-out", default=None, help="Optional verification_report.json path")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    plan_path = Path(args.plan)
    out_dir = Path(args.output_dir)

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    manifest_path = out_dir / "edit_manifest.json"
    ck_json_path = out_dir / "label_checklist.json"
    ck_md_path = out_dir / "label_checklist.md"
    result_path = out_dir / "result.json"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    checklist = json.loads(ck_json_path.read_text(encoding="utf-8")) if ck_json_path.is_file() else {}
    case_data = (
        json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        if args.case_json and Path(args.case_json).is_file()
        else None
    )

    target_lang = spec.get("target_language", "en")
    basename = spec.get("output_basename") or f"figure_{target_lang}"
    out_png = out_dir / f"{basename}.png"
    out_svg = out_dir / f"{basename}.svg"
    svg_texts = extract_svg_target_texts(out_svg) if out_svg.is_file() else {}
    ck_by_id = {it["label_id"]: it for it in checklist.get("items", []) if "label_id" in it}
    plan_by_id = {p["label_id"]: p for p in plan.get("labels", []) if "label_id" in p}

    checks: list[dict[str, Any]] = []

    def add_check(cid: str, name: str, passed: bool, details: Any) -> None:
        checks.append({"id": cid, "name": name, "status": "PASS" if passed else "FAIL", "details": details})

    def get_actual_text_for_label(lid: str) -> tuple[str, list[str]]:
        if lid in svg_texts:
            return svg_texts[lid]["full_text"], svg_texts[lid]["lines"]
        if lid in ck_by_id:
            return ck_by_id[lid].get("target_text_rendered", ""), ck_by_id[lid].get("wrap_lines", [])
        return "", []

    # T1: Verbatim text, digit & scientific symbol accuracy
    t1_issues: list[str] = []
    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        lang = (lbl.get("target_language") or target_lang).lower()
        actual_full, actual_lines = get_actual_text_for_label(lid)
        actual_flat = norm_ws(" ".join(actual_lines))
        actual_compact = re.sub(r"\s+", "", actual_flat)
        if not actual_flat:
            t1_issues.append(f"{lid}: rendered text missing")
            continue

        expected_strs: list[str] = []
        if lang in ("en", "bilingual_zh_en", "bilingual_en_zh", "bilingual") and lbl.get("target_en"):
            expected_strs.append(lbl["target_en"])
        if lang in ("zh", "bilingual_zh_en", "bilingual_en_zh", "bilingual") and lbl.get("target_zh"):
            expected_strs.append(lbl["target_zh"])

        for exp in expected_strs:
            exp_flat = norm_ws(exp)
            exp_compact = re.sub(r"\s+", "", exp_flat)
            if exp_flat not in actual_flat and exp_compact not in actual_compact:
                t1_issues.append(f"{lid}: expected verbatim '{exp_flat}' not found in '{actual_flat}'")

        for sym in lbl.get("required_symbols", []):
            if sym not in actual_full:
                t1_issues.append(f"{lid}: required scientific symbol '{sym}' missing from rendered text")
    add_check("T1", "verbatim_text_and_symbol_accuracy", len(t1_issues) == 0, {"issues": t1_issues})

    # T2: Zero scientific qualifier deletion
    t2_issues: list[str] = []
    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        actual_full, actual_lines = get_actual_text_for_label(lid)
        actual_flat = norm_ws(" ".join(actual_lines))
        for qual in lbl.get("required_qualifiers", []):
            if qual not in actual_full and qual not in actual_flat:
                t2_issues.append(f"{lid}: scientific qualifier '{qual}' was truncated or altered")
    add_check("T2", "no_qualifier_deletion", len(t2_issues) == 0, {"issues": t2_issues})

    # T3: Strict language version compliance (no EN->ZH leak, no extra unrequested language files)
    t3_issues: list[str] = []
    png_files = sorted(p.name for p in out_dir.glob("*.png"))
    svg_files = sorted(p.name for p in out_dir.glob("*.svg"))
    if len(png_files) != 1 or png_files[0] != out_png.name:
        t3_issues.append(f"Expected strictly 1 requested PNG '{out_png.name}', found {png_files}")
    if out_svg.is_file() and (len(svg_files) != 1 or svg_files[0] != out_svg.name):
        t3_issues.append(f"Expected strictly 1 requested SVG '{out_svg.name}', found {svg_files}")

    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        lang = (lbl.get("target_language") or target_lang).lower()
        actual_full, actual_lines = get_actual_text_for_label(lid)
        if lang == "en":
            if has_cjk(actual_full):
                t3_issues.append(f"{lid}: CJK leaked into English-only figure ('{norm_ws(actual_full)}')")
        elif lang == "zh":
            if lbl.get("target_zh") and has_cjk(lbl["target_zh"]) and not has_cjk(actual_full):
                t3_issues.append(f"{lid}: Chinese text missing in Chinese-only figure")
        elif lang in ("bilingual_zh_en", "bilingual", "bilingual_en_zh"):
            if not has_cjk(actual_full):
                t3_issues.append(f"{lid}: bilingual label missing Chinese text")
            if not re.search(r"[A-Za-z]{2,}", actual_full):
                t3_issues.append(f"{lid}: bilingual label missing English text")
            if actual_lines:
                first_has_cjk = has_cjk(actual_lines[0])
                if lang in ("bilingual_zh_en", "bilingual") and not first_has_cjk:
                    t3_issues.append(f"{lid}: bilingual_zh_en requires Chinese line first, got '{actual_lines[0]}'")
                if lang == "bilingual_en_zh" and first_has_cjk:
                    t3_issues.append(f"{lid}: bilingual_en_zh requires English line first, got '{actual_lines[0]}'")
    add_check("T3", "language_version_compliance", len(t3_issues) == 0, {"issues": t3_issues})

    # T4: Typography, legibility & atomic number-unit line-wrap hygiene
    t4_issues: list[str] = []
    min_fs = float((spec.get("typography") or {}).get("min_font_px", 8.5))
    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        _full, lines = get_actual_text_for_label(lid)
        for i in range(len(lines) - 1):
            a = lines[i].rstrip()
            b = lines[i + 1].lstrip()
            if re.search(r"\d+$", a) and re.match(r"^(?:°C|°F|μm|μM|μL|nm|mm|cm|mL|mg/mL|%|min|h|s|kDa)\b", b):
                t4_issues.append(f"{lid}: broken number-unit across line wrap ('{a}' / '{b}')")
        pi = plan_by_id.get(lid)
        if pi:
            if float(pi.get("resolved_primary_font_px", 0)) < min_fs - 0.1:
                t4_issues.append(f"{lid}: primary font size {pi.get('resolved_primary_font_px')}px < min {min_fs}px")
            if float(pi.get("resolved_secondary_font_px", 0)) > float(pi.get("resolved_primary_font_px", 0)) + 0.05:
                t4_issues.append(f"{lid}: secondary bilingual font exceeds primary font size")
        if lid in svg_texts:
            sizes = svg_texts[lid]["sizes"]
            if any(s < min_fs - 0.6 for s in sizes):
                t4_issues.append(f"{lid}: SVG tspan font-size below legibility floor: {sizes}")
    add_check("T4", "typography_and_linewrap_hygiene", len(t4_issues) == 0, {"issues": t4_issues})

    # T5: Zero AABB collisions & canvas bounds
    t5_issues: list[str] = []
    canvas = spec.get("canvas", {})
    cw = float(canvas.get("width_px", 800))
    ch = float(canvas.get("height_px", 400))
    margin = float(canvas.get("margin_px", 8))
    plan_labels = plan.get("labels", [])
    for i, a in enumerate(plan_labels):
        rb = a["rendered_bbox"]
        if rb[0] < margin or rb[1] < margin or rb[2] > cw - margin or rb[3] > ch - margin:
            t5_issues.append(f"{a['label_id']}: rendered bbox {rb} exceeds canvas bounds ({cw}x{ch}, margin={margin})")
        for j in range(i + 1, len(plan_labels)):
            b = plan_labels[j]
            if boxes_overlap(rb, b["rendered_bbox"], pad=1.5):
                t5_issues.append(f"Label overlap between {a['label_id']} and {b['label_id']}")
        for obs in spec.get("obstacles", []):
            if boxes_overlap(rb, [float(v) for v in obs["bbox"]], pad=1.0):
                t5_issues.append(f"Label {a['label_id']} collides with obstacle '{obs.get('id', 'obs')}'")
    add_check("T5", "zero_overlap_and_canvas_bounds", len(t5_issues) == 0, {"issues": t5_issues})

    # T6: Non-target graphics & relationship preservation
    t6_issues: list[str] = []
    t6_meta: dict[str, Any] = {}
    src_path_str = manifest.get("source_figure_path")
    src_path = Path(src_path_str) if src_path_str else None
    if src_path and src_path.is_file():
        if src_path.suffix.lower() == ".svg" and out_svg.is_file():
            t_ids = {l["label_id"] for l in spec.get("labels", [])}
            t_svg_ids = {l["svg_element_id"] for l in spec.get("labels", []) if l.get("svg_element_id")}
            t_origs = {norm_ws(l.get("original_text", "")) for l in spec.get("labels", []) if l.get("original_text")}
            h_before = canonical_non_target_svg_hash(src_path, t_ids, t_svg_ids, t_origs)
            h_after = canonical_non_target_svg_hash(out_svg, t_ids, t_svg_ids, t_origs)
            t6_meta = {"mode": "svg_non_target_hash", "before": h_before, "after": h_after}
            if h_before != h_after:
                t6_issues.append("Non-target SVG graphics or non-target text were modified!")
        elif src_path.suffix.lower() in (".png", ".jpg", ".jpeg") and out_png.is_file():
            ok_px, px_meta = check_raster_non_target_preservation(src_path, out_png, spec, plan)
            t6_meta = {"mode": "raster_outside_bbox_diff", **px_meta}
            if not ok_px:
                t6_issues.append(f"Non-target raster pixels drifted outside target bboxes: {px_meta}")
    else:
        t6_issues.append("Could not locate source_figure_path from edit_manifest.json to verify non-target preservation")
    add_check("T6", "non_target_graphics_preservation", len(t6_issues) == 0, {**t6_meta, "issues": t6_issues})

    # T7: Image deliverable integrity
    t7_issues: list[str] = []
    ok_png, png_meta = check_png_integrity(out_png)
    if not ok_png:
        t7_issues.append(f"PNG deliverable failed check: {png_meta}")
    if out_svg.is_file():
        try:
            ET.parse(out_svg)
        except Exception as exc:
            t7_issues.append(f"SVG deliverable is malformed XML: {exc}")
    add_check("T7", "image_deliverable_integrity", len(t7_issues) == 0, {"png": png_meta, "issues": t7_issues})

    # T8: Label checklist completeness
    t8_issues: list[str] = []
    if not ck_json_path.is_file():
        t8_issues.append("Missing label_checklist.json")
    if not ck_md_path.is_file() or ck_md_path.stat().st_size < 40:
        t8_issues.append("Missing or empty label_checklist.md")
    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        if lid not in ck_by_id:
            t8_issues.append(f"label_checklist.json missing entry for '{lid}'")
        elif ck_by_id[lid].get("verification_status") != "PASS":
            t8_issues.append(f"label_checklist.json item '{lid}' status is {ck_by_id[lid].get('verification_status')}")
    add_check("T8", "label_checklist_completeness", len(t8_issues) == 0, {"issues": t8_issues})

    # T9: result.json output_contract compliance
    t9_issues: list[str] = []
    if args.require_result_json:
        if not result_path.is_file():
            t9_issues.append("Missing required result.json")
        else:
            try:
                rj = json.loads(result_path.read_text(encoding="utf-8"))
                if not rj.get("case_id"):
                    t9_issues.append("result.json missing case_id")
                if isinstance(case_data, dict):
                    exp_cid = case_data.get("case_id") or case_data.get("id")
                    if exp_cid and rj.get("case_id") != exp_cid:
                        t9_issues.append(f"result.json case_id '{rj.get('case_id')}' != '{exp_cid}'")
                    oc = case_data.get("output_contract")
                    req_keys: list[str] = []
                    if isinstance(oc, dict):
                        req_keys = oc.get("required_fields") if isinstance(oc.get("required_fields"), list) else list(oc.keys())
                    elif isinstance(oc, list):
                        req_keys = [k for k in oc if isinstance(k, str)]
                    for k in req_keys:
                        if k not in rj:
                            t9_issues.append(f"result.json missing required output_contract key '{k}'")
            except Exception as exc:
                t9_issues.append(f"result.json parse error: {exc}")
    add_check("T9", "output_contract_compliance", len(t9_issues) == 0, {"issues": t9_issues})

    # T10: SHA-256 provenance integrity
    t10_issues: list[str] = []
    if not manifest_path.is_file():
        t10_issues.append("Missing edit_manifest.json")
    else:
        if out_png.is_file() and manifest.get("output_png_sha256") != sha256_file(out_png):
            t10_issues.append("output PNG SHA-256 mismatch with edit_manifest.json")
        if out_svg.is_file() and manifest.get("output_svg_sha256") != sha256_file(out_svg):
            t10_issues.append("output SVG SHA-256 mismatch with edit_manifest.json")
        if ck_json_path.is_file() and manifest.get("label_checklist_json_sha256") != sha256_file(ck_json_path):
            t10_issues.append("label_checklist.json SHA-256 mismatch with edit_manifest.json")
        if ck_md_path.is_file() and manifest.get("label_checklist_md_sha256") != sha256_file(ck_md_path):
            t10_issues.append("label_checklist.md SHA-256 mismatch with edit_manifest.json")
    add_check("T10", "provenance_and_reproducibility", len(t10_issues) == 0, {"issues": t10_issues})

    passed = sum(1 for c in checks if c["status"] == "PASS")
    total = len(checks)
    overall = "PASS" if passed == total else "FAIL"

    report = {
        "schema_version": "1.0",
        "overall_status": overall,
        "passed_checks": passed,
        "total_checks": total,
        "target_language": target_lang,
        "checks": checks,
    }
    report_out = Path(args.report_out) if args.report_out else (out_dir / "verification_report.json")
    report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Text-edit verification: {overall} ({passed}/{total} invariants passed) -> {report_out}")
    for c in checks:
        print(f"  [{c['status']}] {c['id']} {c['name']}")
        if c["status"] != "PASS":
            for iss in (c["details"].get("issues") or [])[:5]:
                print(f"         - {iss}")

    if args.strict and overall != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
