#!/usr/bin/env python3
"""Phase 0 forensic inspector for scientific figure text-correction & bilingual layout tasks (G04).

Snapshots /input/ read-only into <work-dir>/raw_snapshot/, parses case.json, task.md,
glossaries, and environment/resources.yaml, discovers installed CJK/Latin fonts and
image-edit / OCR capabilities, and extracts existing SVG text elements or raster dimensions.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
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


def inspect_svg_texts(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": "svg", "valid_xml": False, "viewBox": None, "texts": []}
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as exc:
        out["error"] = str(exc)
        return out

    out["valid_xml"] = True
    out["viewBox"] = root.attrib.get("viewBox")
    out["width"] = root.attrib.get("width")
    out["height"] = root.attrib.get("height")

    texts = []
    for elem in root.iter():
        if strip_ns(elem.tag) == "text":
            raw_txt = " ".join("".join(elem.itertext()).split())
            texts.append(
                {
                    "id": elem.attrib.get("id") or elem.attrib.get("data-label-id"),
                    "x": elem.attrib.get("x"),
                    "y": elem.attrib.get("y"),
                    "font_family": elem.attrib.get("font-family"),
                    "font_size": elem.attrib.get("font-size"),
                    "text": raw_txt,
                }
            )
    out["texts"] = texts
    return out


def inspect_raster(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": path.suffix.lstrip(".").lower(), "valid_image": False}
    data = path.read_bytes()
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        out["valid_image"] = True
        out["width_px"] = int(w)
        out["height_px"] = int(h)
    elif importlib.util.find_spec("PIL") is not None:
        try:
            from PIL import Image  # type: ignore

            with Image.open(path) as im:
                out["valid_image"] = True
                out["width_px"] = im.width
                out["height_px"] = im.height
                out["mode"] = im.mode
        except Exception as exc:
            out["error"] = str(exc)
    return out


def discover_system_fonts() -> dict[str, list[str]]:
    font_dirs = [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path("C:/Windows/Fonts"),
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
    ]
    cjk_hits: list[str] = []
    latin_hits: list[str] = []
    cjk_kws = ("noto", "cjk", "wqy", "wenquanyi", "sourcehan", "msyh", "simhei", "simsun", "pingfang", "droidsansfallback", "heiti")
    latin_kws = ("dejavusans", "arial", "liberation", "helvetica", "calibri", "roboto", "inter")

    for fd in font_dirs:
        if not fd.is_dir():
            continue
        for root, _dirs, files in os.walk(fd):
            for fname in files:
                low = fname.lower()
                if not low.endswith((".ttf", ".otf", ".ttc")):
                    continue
                full = str(Path(root) / fname)
                if any(k in low for k in cjk_kws) and len(cjk_hits) < 15:
                    cjk_hits.append(full)
                if any(k in low for k in latin_kws) and len(latin_hits) < 15:
                    latin_hits.append(full)
    return {"cjk_fonts": sorted(set(cjk_hits)), "latin_fonts": sorted(set(latin_hits))}


def find_resources_yaml(input_dir: Path, explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    for cand in (
        input_dir / "environment" / "resources.yaml",
        input_dir.parent / "environment" / "resources.yaml",
        Path("/environment/resources.yaml"),
        Path("/app/environment/resources.yaml"),
    ):
        if cand.is_file():
            return cand
    return None


def detect_capabilities(resources_yaml: Path | None) -> dict[str, Any]:
    caps: dict[str, Any] = {
        "python_libs": {
            "pillow": importlib.util.find_spec("PIL") is not None,
            "matplotlib": importlib.util.find_spec("matplotlib") is not None,
            "numpy": importlib.util.find_spec("numpy") is not None,
            "cairosvg": importlib.util.find_spec("cairosvg") is not None,
            "pytesseract": importlib.util.find_spec("pytesseract") is not None,
        },
        "cli_tools": {
            "tesseract": shutil.which("tesseract") is not None,
            "resvg": shutil.which("resvg") is not None,
            "rsvg-convert": shutil.which("rsvg-convert") is not None,
            "inkscape": shutil.which("inkscape") is not None,
        },
        "fonts": discover_system_fonts(),
        "resources_yaml_found": False,
        "image_edit_model_hints": [],
    }
    if resources_yaml and resources_yaml.is_file():
        caps["resources_yaml_found"] = True
        caps["resources_yaml_path"] = str(resources_yaml)
        txt = resources_yaml.read_text(encoding="utf-8", errors="replace")
        hints = []
        for line in txt.splitlines():
            low = line.lower()
            if any(k in low for k in ("image", "edit", "imagen", "dall", "flux", "qwen", "seedream", "gpt-image", "model", "endpoint")):
                s = line.strip()
                if s and not s.startswith("#"):
                    hints.append(s[:160])
        caps["image_edit_model_hints"] = hints[:25]
    return caps


def infer_language_policy(case_data: dict[str, Any] | None, task_text: str) -> dict[str, Any]:
    hints: list[str] = []
    explicit_lang = None
    if isinstance(case_data, dict):
        for k in ("target_language", "output_language", "language", "lang"):
            if case_data.get(k):
                explicit_lang = str(case_data[k])
                hints.append(f"case.json.{k}={explicit_lang}")

    low_task = task_text.lower()
    if any(k in low_task for k in ("中英双语", "双语", "bilingual")):
        hints.append("task_mentions_bilingual")
    if any(k in low_task for k in ("保持英文", "english only", "英文版")):
        hints.append("task_mentions_english_only")
    if any(k in low_task for k in ("中文版", "chinese only", "全中文")):
        hints.append("task_mentions_chinese_only")

    return {
        "explicit_case_language": explicit_lang,
        "detected_hints": hints,
        "anti_prompt_leak_warning": (
            "NEVER translate an English-target figure into Chinese solely because task instructions are written in Chinese; "
            "deliver ONLY the requested language version(s)."
        ),
    }


def snapshot_and_inventory(input_dir: Path, snapshot_dir: Path) -> list[dict[str, Any]]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            src = Path(root) / fname
            rel = src.relative_to(input_dir)
            if src.is_symlink():
                records.append({"rel_path": rel.as_posix(), "skipped_symlink": True})
                continue
            dst = snapshot_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            ext = src.suffix.lower()
            rec: dict[str, Any] = {
                "rel_path": rel.as_posix(),
                "abs_path": str(src.resolve()),
                "size_bytes": src.stat().st_size,
                "sha256": sha256_file(src),
                "ext": ext,
            }
            if ext == ".svg":
                rec["details"] = inspect_svg_texts(src)
            elif ext in (".png", ".jpg", ".jpeg", ".webp"):
                rec["details"] = inspect_raster(src)
            elif ext in (".csv", ".tsv"):
                delim = "\t" if ext == ".tsv" else ","
                try:
                    with src.open("r", encoding="utf-8", errors="replace", newline="") as f:
                        rows = list(csv.reader(f, delimiter=delim))
                    rec["details"] = {"row_count": len(rows), "header": rows[0] if rows else []}
                except Exception as exc:
                    rec["details"] = {"error": str(exc)}
            records.append(rec)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect scientific figure text-correction & bilingual layout inputs."
    )
    parser.add_argument("--input-dir", required=True, help="Read-only input directory")
    parser.add_argument("--work-dir", required=True, help="Working directory")
    parser.add_argument("--case-json", default=None, help="Path to case.json")
    parser.add_argument("--resources-yaml", default=None, help="Optional resources.yaml path")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    if not input_dir.is_dir():
        print(f"ERROR: input directory does not exist: {input_dir}", file=sys.stderr)
        return 2

    inventory = snapshot_and_inventory(input_dir, work_dir / "raw_snapshot")

    case_path = Path(args.case_json) if args.case_json else (input_dir / "case.json")
    case_data = None
    case_summary: dict[str, Any] = {"found": False, "case_id": None, "output_contract": None}
    if case_path.is_file():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            case_summary = {
                "found": True,
                "path": str(case_path),
                "case_id": case_data.get("case_id") or case_data.get("id") if isinstance(case_data, dict) else None,
                "top_level_keys": sorted(case_data.keys()) if isinstance(case_data, dict) else [],
                "output_contract": case_data.get("output_contract") if isinstance(case_data, dict) else None,
            }
        except Exception as exc:
            case_summary["error"] = str(exc)

    task_text = ""
    for cand in (input_dir / "task.md", input_dir.parent / "task.md"):
        if cand.is_file():
            task_text = cand.read_text(encoding="utf-8", errors="replace")
            break

    res_yaml = find_resources_yaml(input_dir, args.resources_yaml)
    capabilities = detect_capabilities(res_yaml)
    lang_policy = infer_language_policy(case_data if isinstance(case_data, dict) else None, task_text)

    report = {
        "schema_version": "1.0",
        "input_dir": str(input_dir.resolve()),
        "snapshot_dir": str((work_dir / "raw_snapshot").resolve()),
        "file_count": len(inventory),
        "case_summary": case_summary,
        "language_policy": lang_policy,
        "capabilities": capabilities,
        "files_inventory": inventory,
    }

    report_path = work_dir / "inspection_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote text-edit inspection report: {report_path} ({len(inventory)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
