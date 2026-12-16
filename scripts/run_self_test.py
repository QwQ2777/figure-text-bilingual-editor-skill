#!/usr/bin/env python3
"""Offline self-test suite for figure-text-bilingual-editor (G04).

Runs entirely in an isolated temporary directory on synthetic data only:
  1. End-to-end bilingual_zh_en SVG text/symbol/long-label correction + result.json -> 10/10 PASS.
  2. Strict English-only mode (en) verifying anti-prompt-language-leak & Unicode symbols -> 10/10 PASS.
  3. Pixel-freezing raster PNG surgical patching (raster_patch) -> 10/10 PASS with 100.0% unchanged non-target pixels.
  4. Track A 6-block surgical image-edit prompt compiler + targeted round-2 repair mode.
  5. Adversarial tamper detection catching T1 (symbol), T2 (qualifier), T3 (EN->ZH leak & extra file), T6 (non-target edit), T10 (SHA-256).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run_py(script: Path, args: list[str], expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", str(script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline self-tests for figure-text-bilingual-editor.")
    parser.add_argument(
        "--keep-demo-dir",
        default=None,
        help="Optional directory outside submission/ to save rendered synthetic PNG previews for visual inspection.",
    )
    args = parser.parse_args()

    skill_dir = Path(__file__).resolve().parent.parent
    scripts_dir = skill_dir / "scripts"
    example_dir = skill_dir / "examples" / "synthetic_bilingual_case"

    inspect_py = scripts_dir / "inspect_text_case.py"
    plan_py = scripts_dir / "plan_bilingual_layout.py"
    prompt_py = scripts_dir / "compile_edit_prompt.py"
    apply_py = scripts_dir / "apply_text_layout.py"
    verify_py = scripts_dir / "verify_text_edits.py"

    with tempfile.TemporaryDirectory(prefix="g04_bilingual_selftest_") as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        shutil.copytree(example_dir, in_dir)

        case_json = in_dir / "case.json"
        case_payload = {
            "case_id": "synthetic-g04-bilingual-001",
            "target_language": "bilingual_zh_en",
            "output_contract": {
                "required_fields": [
                    "case_id",
                    "status",
                    "target_language",
                    "updated_figures",
                    "label_checklist_json",
                    "label_checklist_md",
                ]
            },
        }
        case_json.write_text(json.dumps(case_payload, indent=2), encoding="utf-8")

        # ------------------------------------------------------------------
        # Test 1: Bilingual SVG patch end-to-end + result.json contract
        # ------------------------------------------------------------------
        w1, o1 = root / "work1", root / "out1"
        run_py(inspect_py, ["--input-dir", str(in_dir), "--work-dir", str(w1), "--case-json", str(case_json)])
        insp = json.loads((w1 / "inspection_report.json").read_text(encoding="utf-8"))
        assert insp["case_summary"]["case_id"] == "synthetic-g04-bilingual-001"

        run_py(
            plan_py,
            [
                "--spec", str(in_dir / "label_spec_bilingual.json"),
                "--out-plan", str(w1 / "layout_plan.json"),
                "--out-checklist", str(o1 / "label_checklist.json"),
            ],
        )
        run_py(
            apply_py,
            [
                "--spec", str(in_dir / "label_spec_bilingual.json"),
                "--plan", str(w1 / "layout_plan.json"),
                "--out-dir", str(o1),
                "--work-dir", str(w1),
                "--source-base-dir", str(in_dir),
            ],
        )
        res1 = {
            "case_id": "synthetic-g04-bilingual-001",
            "status": "completed",
            "target_language": "bilingual_zh_en",
            "updated_figures": [
                {
                    "language": "bilingual_zh_en",
                    "png_path": str(o1 / "assay_workflow_bilingual.png"),
                    "svg_path": str(o1 / "assay_workflow_bilingual.svg"),
                }
            ],
            "label_checklist_json": str(o1 / "label_checklist.json"),
            "label_checklist_md": str(o1 / "label_checklist.md"),
        }
        (o1 / "result.json").write_text(json.dumps(res1, indent=2), encoding="utf-8")

        run_py(
            verify_py,
            [
                "--spec", str(in_dir / "label_spec_bilingual.json"),
                "--plan", str(w1 / "layout_plan.json"),
                "--output-dir", str(o1),
                "--case-json", str(case_json),
                "--require-result-json",
                "--strict",
            ],
        )
        v1 = json.loads((o1 / "verification_report.json").read_text(encoding="utf-8"))
        assert v1["overall_status"] == "PASS" and v1["passed_checks"] == 10
        print("[PASS] Test 1: Bilingual (zh+en) SVG typo/symbol/long-label correction (10/10 invariants)")

        # ------------------------------------------------------------------
        # Test 2: Strict English-only mode (en)
        # ------------------------------------------------------------------
        w2, o2 = root / "work2", root / "out2"
        run_py(
            plan_py,
            [
                "--spec", str(in_dir / "label_spec_en_only.json"),
                "--out-plan", str(w2 / "layout_plan_en.json"),
                "--out-checklist", str(o2 / "label_checklist.json"),
            ],
        )
        run_py(
            apply_py,
            [
                "--spec", str(in_dir / "label_spec_en_only.json"),
                "--plan", str(w2 / "layout_plan_en.json"),
                "--out-dir", str(o2),
                "--work-dir", str(w2),
                "--source-base-dir", str(in_dir),
            ],
        )
        run_py(
            verify_py,
            [
                "--spec", str(in_dir / "label_spec_en_only.json"),
                "--plan", str(w2 / "layout_plan_en.json"),
                "--output-dir", str(o2),
                "--strict",
            ],
        )
        v2 = json.loads((o2 / "verification_report.json").read_text(encoding="utf-8"))
        assert v2["overall_status"] == "PASS" and v2["passed_checks"] == 10
        print("[PASS] Test 2: Strict English-only correction & zero CJK leak (10/10 invariants)")

        # ------------------------------------------------------------------
        # Test 3: Pixel-freezing raster PNG surgical patch
        # ------------------------------------------------------------------
        # First render the raw erroneous SVG to a raster PNG as our synthetic raster source
        w3, o3 = root / "work3", root / "out3"
        w3.mkdir(parents=True, exist_ok=True)
        raw_png = w3 / "source_erroneous_raster.png"
        sys.path.insert(0, str(scripts_dir))
        import xml.etree.ElementTree as ET
        import apply_text_layout as atl

        raw_tree = ET.parse(in_dir / "source_erroneous_fig.svg")
        atl.render_svg_via_matplotlib(raw_tree.getroot(), raw_png, dpi=150, need_cjk=False, exceptions=[])

        raster_spec = json.loads((in_dir / "label_spec_bilingual.json").read_text(encoding="utf-8"))
        raster_spec["source_figure_path"] = str(raw_png)
        raster_spec["source_format"] = "png"
        raster_spec["edit_mode"] = "raster_patch"
        raster_spec["output_basename"] = "assay_raster_patched_bilingual"
        raster_spec_path = w3 / "label_spec_raster.json"
        raster_spec_path.write_text(json.dumps(raster_spec, indent=2, ensure_ascii=False), encoding="utf-8")

        run_py(
            plan_py,
            [
                "--spec", str(raster_spec_path),
                "--out-plan", str(w3 / "layout_plan_raster.json"),
                "--out-checklist", str(o3 / "label_checklist.json"),
            ],
        )
        run_py(
            apply_py,
            [
                "--spec", str(raster_spec_path),
                "--plan", str(w3 / "layout_plan_raster.json"),
                "--out-dir", str(o3),
                "--mode", "raster_patch",
            ],
        )
        run_py(
            verify_py,
            [
                "--spec", str(raster_spec_path),
                "--plan", str(w3 / "layout_plan_raster.json"),
                "--output-dir", str(o3),
                "--strict",
            ],
        )
        v3 = json.loads((o3 / "verification_report.json").read_text(encoding="utf-8"))
        assert v3["overall_status"] == "PASS" and v3["passed_checks"] == 10
        t6 = next(c for c in v3["checks"] if c["id"] == "T6")
        assert t6["details"]["unchanged_pct"] == 100.0 and t6["details"]["outside_max_abs_diff"] == 0
        print("[PASS] Test 3: Pixel-freezing raster PNG surgical patch (10/10 invariants, 100.0% outside-bbox exact preservation)")

        # ------------------------------------------------------------------
        # Test 4: Track A 6-block surgical prompt compiler + repair pass
        # ------------------------------------------------------------------
        prompt_json = w1 / "edit_prompt.json"
        run_py(
            prompt_py,
            [
                "--spec", str(in_dir / "label_spec_bilingual.json"),
                "--plan", str(w1 / "layout_plan.json"),
                "--out", str(prompt_json),
            ],
        )
        pdata = json.loads(prompt_json.read_text(encoding="utf-8"))
        for blk in (
            "EDIT_SCOPE_AND_FREEZE_LOCK",
            "LANGUAGE_VERSION_LOCK",
            "VERBATIM_LABEL_REPLACEMENT_TABLE",
            "TYPOGRAPHY_AND_COLLISION_RULES",
            "NEGATIVE_CONSTRAINTS",
        ):
            assert blk in pdata["blocks"]
        assert "U+03BC" in pdata["compiled_prompt"] and "U+00B1" in pdata["compiled_prompt"]
        print("[PASS] Test 4: Track A 6-block surgical freeze prompt compiler verified")

        # ------------------------------------------------------------------
        # Test 5: Adversarial tamper detection + round-2 repair prompt
        # ------------------------------------------------------------------
        o_tamp = root / "out_tamper"
        shutil.copytree(o2, o_tamp)
        svg_t = o_tamp / "assay_workflow_en.svg"
        txt = svg_t.read_text(encoding="utf-8")
        # 1) Corrupt symbol & qualifier (50 μM -> 50 uM) -> triggers T1 & T2
        txt = txt.replace("50 μM", "50 uM")
        # 2) Leak Chinese into English-only label -> triggers T3
        txt = txt.replace("CO₂ Thermal Incubation", "CO₂ 中文误译 Incubation")
        # 3) Modify non-target blue box border -> triggers T6
        txt = txt.replace('stroke="#0072B2"', 'stroke="#FF00FF"', 1)
        svg_t.write_text(txt, encoding="utf-8")
        # 4) Drop unrequested extra PNG file -> also triggers T3
        shutil.copy2(o_tamp / "assay_workflow_en.png", o_tamp / "extra_unrequested_zh.png")

        t_proc = run_py(
            verify_py,
            [
                "--spec", str(in_dir / "label_spec_en_only.json"),
                "--plan", str(w2 / "layout_plan_en.json"),
                "--output-dir", str(o_tamp),
                "--strict",
            ],
            expect_ok=False,
        )
        assert t_proc.returncode != 0
        trep = json.loads((o_tamp / "verification_report.json").read_text(encoding="utf-8"))
        statuses = {c["id"]: c["status"] for c in trep["checks"]}
        for expected_fail in ("T1", "T2", "T3", "T6", "T10"):
            assert statuses[expected_fail] == "FAIL", f"Expected {expected_fail} FAIL, got {statuses}"

        # Also verify round-2 repair prompt narrows cleanly on failed audit
        repair_json = w2 / "repair_prompt.json"
        run_py(
            prompt_py,
            [
                "--spec", str(in_dir / "label_spec_en_only.json"),
                "--plan", str(w2 / "layout_plan_en.json"),
                "--failed-audit", str(o_tamp / "verification_report.json"),
                "--out", str(repair_json),
            ],
        )
        rdata = json.loads(repair_json.read_text(encoding="utf-8"))
        assert rdata["is_repair_pass"] is True and "ITERATIVE_REPAIR_PATCH_MODE" in rdata["blocks"]
        print("[PASS] Test 5: Adversarial tamper detection (T1, T2, T3, T6, T10) & targeted repair prompt verified")

        if args.keep_demo_dir:
            demo = Path(args.keep_demo_dir)
            if demo.exists():
                shutil.rmtree(demo)
            demo.mkdir(parents=True, exist_ok=True)
            shutil.copy2(raw_png, demo / "0_source_erroneous.png")
            shutil.copy2(o1 / "assay_workflow_bilingual.png", demo / "1_svg_patched_bilingual.png")
            shutil.copy2(o2 / "assay_workflow_en.png", demo / "2_svg_patched_en_only.png")
            shutil.copy2(o3 / "assay_raster_patched_bilingual.png", demo / "3_raster_patched_bilingual.png")
            shutil.copy2(o1 / "label_checklist.md", demo / "label_checklist.md")
            print(f"Saved rendered G04 demo previews to: {demo}")

    print("\nALL 5 G04 SELF-TESTS PASSED SUCCESSFULLY.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
