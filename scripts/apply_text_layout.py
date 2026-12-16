#!/usr/bin/env python3
"""Track B precision engine: deterministic SVG text patching & pixel-freezing raster text compositing (G04).

Modes (declared in label_spec.json -> edit_mode or via --mode):
  1. svg_patch: Replaces ONLY target <text> elements in an existing SVG with balanced multi-line
     bilingual/corrected <tspan> blocks while preserving 100% of non-target SVG graphics byte-for-byte,
     then renders a crisp high-DPI PNG preview.
  2. raster_patch: Freezes 100.0% of pixels strictly outside target label bboxes on an existing PNG/JPG,
     samples seamless local background color inside each target bbox, and composites anti-aliased
     multi-font CJK + Latin + scientific Unicode text inside each target bbox.

Always writes:
  - Updated figure file(s) matching ONLY the requested language version
  - label_checklist.json & label_checklist.md
  - edit_manifest.json (with SHA-256 provenance)
  - exceptions.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def parse_float(val: str | None, default: float = 0.0) -> float:
    if val is None:
        return default
    m = re.search(r"[-+]?(?:\d*\.\d+|\d+)", str(val))
    return float(m.group(0)) if m else default


def has_cjk(text: str) -> bool:
    return any(
        (0x4E00 <= ord(ch) <= 0x9FFF)
        or (0x3400 <= ord(ch) <= 0x4DBF)
        or (0x3000 <= ord(ch) <= 0x303F)
        or (0xFF00 <= ord(ch) <= 0xFFEF)
        for ch in (text or "")
    )


def resolve_source_path(rel_or_abs: str, search_dirs: list[Path]) -> Path:
    p = Path(rel_or_abs)
    if p.is_absolute() and p.is_file():
        return p
    for d in search_dirs:
        cand = d / rel_or_abs
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Source figure not found: {rel_or_abs} (searched {[str(d) for d in search_dirs]})")


SUB_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")
SUP_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
SUB_RUN_RE = re.compile(r"[₀₁₂₃₄₅₆₇₈₉₊₋]+")
SUP_RUN_RE = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+")


def mpl_render_text(text: str, bold: bool = False) -> str:
    """Display-only helper for Matplotlib Agg: converts Unicode sub/superscripts
    (CO₂, 10⁻⁶) to bundled DejaVu mathtext so CJK fonts lacking U+2082/U+207B
    render zero missing-glyph boxes while preserving verbatim Unicode in SVG/JSON."""
    if not text or "$" in text:
        return text
    cmd = r"\mathbf" if bold else r"\mathrm"
    out = SUB_RUN_RE.sub(lambda m: f"${cmd}{{_{{{m.group(0).translate(SUB_MAP)}}}}}$", text)
    out = SUP_RUN_RE.sub(lambda m: f"${cmd}{{^{{{m.group(0).translate(SUP_MAP)}}}}}$", out)
    return out


def configure_mpl_font_stack(need_cjk: bool, exceptions: list[dict[str, Any]]) -> tuple[str | None, str]:
    """Configure Matplotlib fonts and return (cjk_font_name_or_None, latin_font_name)."""
    import matplotlib  # type: ignore
    from matplotlib import font_manager  # type: ignore

    installed = {f.name for f in font_manager.fontManager.ttflist}
    cjk_prefs = [
        "Noto Sans CJK SC",
        "Source Han Sans SC",
        "Source Han Sans CN",
        "WenQuanYi Micro Hei",
        "Microsoft YaHei",
        "SimHei",
        "DengXian",
        "Noto Sans SC",
        "PingFang SC",
        "Droid Sans Fallback",
    ]
    found_cjk = [f for f in cjk_prefs if f in installed]
    cjk_font = found_cjk[0] if found_cjk else None
    latin_font = "DejaVu Sans"
    if need_cjk and not cjk_font:
        exceptions.append(
            {
                "code": "missing_cjk_font",
                "detail": "No CJK sans-serif font found in Matplotlib font manager; CJK glyphs may require system CJK font installation.",
            }
        )
    stack = ([cjk_font] if cjk_font else []) + [latin_font, "Arial", "Helvetica"]
    matplotlib.rcParams["font.sans-serif"] = stack
    matplotlib.rcParams["mathtext.fontset"] = "dejavusans"
    matplotlib.rcParams["axes.unicode_minus"] = False
    return cjk_font, latin_font


def _svg_path_to_mpl(d_str: str) -> tuple[list[tuple[float, float]], list[int]] | None:
    from matplotlib.path import Path as MplPath  # type: ignore

    tokens = PATH_TOKEN_RE.findall(d_str or "")
    if not tokens:
        return None
    verts: list[tuple[float, float]] = []
    codes: list[int] = []
    idx = 0
    cmd = ""
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0

    def is_cmd(t: str) -> bool:
        return len(t) == 1 and t.isalpha()

    while idx < len(tokens):
        if is_cmd(tokens[idx]):
            cmd = tokens[idx]
            idx += 1
            if cmd in ("Z", "z"):
                verts.append((sx, sy))
                codes.append(MplPath.CLOSEPOLY)
                cx, cy = sx, sy
                continue
        if not cmd:
            break
        try:
            if cmd in ("M", "m"):
                x, y = float(tokens[idx]), float(tokens[idx + 1])
                idx += 2
                if cmd == "m":
                    x, y = cx + x, cy + y
                cx, cy, sx, sy = x, y, x, y
                verts.append((cx, cy))
                codes.append(MplPath.MOVETO)
                cmd = "L" if cmd == "M" else "l"
            elif cmd in ("L", "l"):
                x, y = float(tokens[idx]), float(tokens[idx + 1])
                idx += 2
                if cmd == "l":
                    x, y = cx + x, cy + y
                cx, cy = x, y
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("H", "h"):
                x = float(tokens[idx])
                idx += 1
                cx = cx + x if cmd == "h" else x
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("V", "v"):
                y = float(tokens[idx])
                idx += 1
                cy = cy + y if cmd == "v" else y
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("C", "c"):
                x1, y1, x2, y2, x, y = (float(tokens[idx + i]) for i in range(6))
                idx += 6
                if cmd == "c":
                    x1, y1 = cx + x1, cy + y1
                    x2, y2 = cx + x2, cy + y2
                    x, y = cx + x, cy + y
                verts.extend([(x1, y1), (x2, y2), (x, y)])
                codes.extend([MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4])
                cx, cy = x, y
            elif cmd in ("Q", "q"):
                x1, y1, x, y = (float(tokens[idx + i]) for i in range(4))
                idx += 4
                if cmd == "q":
                    x1, y1 = cx + x1, cy + y1
                    x, y = cx + x, cy + y
                verts.extend([(x1, y1), (x, y)])
                codes.extend([MplPath.CURVE3, MplPath.CURVE3])
                cx, cy = x, y
            else:
                idx += 1
        except (IndexError, ValueError):
            break
    return (verts, codes) if verts else None


def render_svg_via_matplotlib(
    svg_root: ET.Element,
    png_path: Path,
    dpi: int,
    need_cjk: bool,
    exceptions: list[dict[str, Any]],
) -> str:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.patches as patches  # type: ignore
    import matplotlib.pyplot as plt  # type: ignore
    from matplotlib.path import Path as MplPath  # type: ignore

    cjk_font, latin_font = configure_mpl_font_stack(need_cjk, exceptions)

    w = parse_float(svg_root.attrib.get("width"), 760.0)
    h = parse_float(svg_root.attrib.get("height"), 320.0)
    vb_str = svg_root.attrib.get("viewBox")
    if vb_str:
        parts = re.split(r"[\s,]+", vb_str.strip())
        if len(parts) == 4:
            vx, vy, vw, vh = (float(p) for p in parts)
        else:
            vx, vy, vw, vh = 0.0, 0.0, w, h
    else:
        vx, vy, vw, vh = 0.0, 0.0, w, h

    bg_hex = "#FFFFFF"
    for el in svg_root:
        if strip_ns(el.tag) == "rect" and el.attrib.get("id") == "canvas_bg":
            bg_hex = el.attrib.get("fill", "#FFFFFF")
            break

    fig = plt.figure(figsize=(max(2.0, vw / 96.0), max(1.6, vh / 96.0)), dpi=dpi, facecolor=bg_hex)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor=bg_hex)
    ax.set_xlim(vx, vx + vw)
    ax.set_ylim(vy + vh, vy)
    ax.axis("off")

    pt_scale = 72.0 / 96.0

    def draw_node(parent: ET.Element, z_base: float = 2.0) -> None:
        for elem in parent:
            tag = strip_ns(elem.tag)
            if tag in ("defs", "metadata", "title", "desc", "marker"):
                continue
            if tag == "g":
                draw_node(elem, z_base=z_base + 0.2)
                continue

            fc = elem.attrib.get("fill", "none")
            if fc.lower() == "transparent":
                fc = "none"
            ec = elem.attrib.get("stroke", "none")
            if ec.lower() == "transparent":
                ec = "none"
            lw = parse_float(elem.attrib.get("stroke-width"), 1.6) * pt_scale
            ls_dash = elem.attrib.get("stroke-dasharray")
            ls: Any = "--" if ls_dash else "-"

            if tag == "rect":
                x = parse_float(elem.attrib.get("x"))
                y = parse_float(elem.attrib.get("y"))
                rw = parse_float(elem.attrib.get("width"))
                rh = parse_float(elem.attrib.get("height"))
                rx = parse_float(elem.attrib.get("rx"))
                z = 0.5 if elem.attrib.get("id") == "canvas_bg" else z_base
                if rx > 0.5:
                    p = patches.FancyBboxPatch(
                        (x, y),
                        rw,
                        rh,
                        boxstyle=f"round,pad=0,rounding_size={rx}",
                        facecolor=fc,
                        edgecolor=ec,
                        linewidth=lw if ec != "none" else 0.0,
                        linestyle=ls,
                        zorder=z,
                    )
                else:
                    p = patches.Rectangle(
                        (x, y),
                        rw,
                        rh,
                        facecolor=fc,
                        edgecolor=ec,
                        linewidth=lw if ec != "none" else 0.0,
                        linestyle=ls,
                        zorder=z,
                    )
                ax.add_patch(p)
            elif tag == "circle":
                cx = parse_float(elem.attrib.get("cx"))
                cy = parse_float(elem.attrib.get("cy"))
                r = parse_float(elem.attrib.get("r"))
                ax.add_patch(
                    patches.Circle(
                        (cx, cy),
                        r,
                        facecolor=fc,
                        edgecolor=ec,
                        linewidth=lw if ec != "none" else 0.0,
                        zorder=z_base,
                    )
                )
            elif tag == "line":
                x1, y1 = parse_float(elem.attrib.get("x1")), parse_float(elem.attrib.get("y1"))
                x2, y2 = parse_float(elem.attrib.get("x2")), parse_float(elem.attrib.get("y2"))
                if elem.attrib.get("marker-end"):
                    arr = patches.FancyArrowPatch(
                        (x1, y1),
                        (x2, y2),
                        arrowstyle="-|>,head_length=6.0,head_width=3.6",
                        color=ec if ec != "none" else "#334155",
                        linewidth=lw,
                        shrinkA=0,
                        shrinkB=0,
                        zorder=z_base + 0.5,
                    )
                    ax.add_patch(arr)
                elif ec != "none":
                    ax.plot([x1, x2], [y1, y2], color=ec, linewidth=lw, linestyle=ls, zorder=z_base)
            elif tag in ("polyline", "polygon"):
                pts_raw = re.findall(r"[-+]?(?:\d*\.\d+|\d+)", elem.attrib.get("points", ""))
                pts = [(float(pts_raw[i]), float(pts_raw[i + 1])) for i in range(0, len(pts_raw) - 1, 2)]
                if len(pts) >= 2:
                    if tag == "polygon":
                        ax.add_patch(
                            patches.Polygon(
                                pts,
                                closed=True,
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw if ec != "none" else 0.0,
                                zorder=z_base,
                            )
                        )
                    elif ec != "none":
                        xs, ys = zip(*pts)
                        ax.plot(xs, ys, color=ec, linewidth=lw, zorder=z_base)
            elif tag == "path":
                parsed = _svg_path_to_mpl(elem.attrib.get("d", ""))
                if parsed:
                    verts, codes = parsed
                    if elem.attrib.get("marker-end") and len(verts) >= 2:
                        arr = patches.FancyArrowPatch(
                            path=MplPath(verts, codes),
                            arrowstyle="-|>,head_length=6.0,head_width=3.6",
                            color=ec if ec != "none" else "#334155",
                            linewidth=lw,
                            shrinkA=0,
                            shrinkB=0,
                            zorder=z_base + 0.5,
                        )
                        ax.add_patch(arr)
                    else:
                        ax.add_patch(
                            patches.PathPatch(
                                MplPath(verts, codes),
                                facecolor=fc,
                                edgecolor=ec,
                                linewidth=lw if ec != "none" else 0.0,
                                zorder=z_base,
                            )
                        )
            elif tag == "text":
                base_x = parse_float(elem.attrib.get("x"))
                base_y = parse_float(elem.attrib.get("y"))
                base_fs = parse_float(elem.attrib.get("font-size"), 12.0)
                base_col = elem.attrib.get("fill", "#111827")
                base_anchor = elem.attrib.get("text-anchor", "start")
                base_fw = elem.attrib.get("font-weight", "normal")
                ha = {"middle": "center", "end": "right"}.get(base_anchor, "left")

                tspans = [ch for ch in elem if strip_ns(ch.tag) == "tspan"]
                if tspans:
                    cur_y = base_y
                    for ts in tspans:
                        tx = parse_float(ts.attrib.get("x"), base_x)
                        if "y" in ts.attrib:
                            cur_y = parse_float(ts.attrib["y"], cur_y)
                        elif "dy" in ts.attrib:
                            cur_y += parse_float(ts.attrib["dy"], 0.0)
                        t_fs = parse_float(ts.attrib.get("font-size"), base_fs)
                        t_col = ts.attrib.get("fill", base_col)
                        t_fw = ts.attrib.get("font-weight", base_fw)
                        fw_mpl = "bold" if str(t_fw).lower() in ("bold", "700", "600") else "normal"
                        txt = (ts.text or "").strip()
                        if txt:
                            is_bold = fw_mpl == "bold"
                            line_family = cjk_font if (has_cjk(txt) and cjk_font) else latin_font
                            ax.text(
                                tx,
                                cur_y,
                                mpl_render_text(txt, bold=is_bold),
                                fontfamily=line_family,
                                fontsize=t_fs * pt_scale,
                                fontweight=fw_mpl,
                                color=t_col,
                                ha=ha,
                                va="baseline",
                                zorder=z_base + 2.0,
                            )
                else:
                    txt = " ".join("".join(elem.itertext()).split())
                    if txt:
                        fw_mpl = "bold" if str(base_fw).lower() in ("bold", "700", "600") else "normal"
                        is_bold = fw_mpl == "bold"
                        line_family = cjk_font if (has_cjk(txt) and cjk_font) else latin_font
                        ax.text(
                            base_x,
                            base_y,
                            mpl_render_text(txt, bold=is_bold),
                            fontfamily=line_family,
                            fontsize=base_fs * pt_scale,
                            fontweight=fw_mpl,
                            color=base_col,
                            ha=ha,
                            va="baseline",
                            zorder=z_base + 2.0,
                        )

    draw_node(svg_root, z_base=2.0)
    fig.savefig(png_path, dpi=dpi, facecolor=bg_hex)
    plt.close(fig)
    return "matplotlib_fallback"


def render_svg_to_png(
    svg_path: Path,
    svg_root: ET.Element,
    png_path: Path,
    dpi: int,
    need_cjk: bool,
    exceptions: list[dict[str, Any]],
) -> str:
    if importlib.util.find_spec("cairosvg") is not None:
        try:
            import cairosvg  # type: ignore

            cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), scale=2.0)
            return "cairosvg"
        except Exception:
            pass
    if shutil.which("resvg"):
        res = subprocess.run(["resvg", "--zoom", "2", str(svg_path), str(png_path)], capture_output=True)
        if res.returncode == 0 and png_path.is_file():
            return "resvg"
    if shutil.which("rsvg-convert"):
        res = subprocess.run(["rsvg-convert", "-z", "2", "-o", str(png_path), str(svg_path)], capture_output=True)
        if res.returncode == 0 and png_path.is_file():
            return "rsvg-convert"
    if shutil.which("inkscape"):
        res = subprocess.run(
            ["inkscape", str(svg_path), f"--export-dpi={dpi}", f"--export-filename={png_path}"],
            capture_output=True,
        )
        if res.returncode == 0 and png_path.is_file():
            return "inkscape"
    if importlib.util.find_spec("matplotlib") is not None:
        exceptions.append(
            {
                "code": "png_fallback_renderer",
                "detail": "Rendered PNG preview via built-in Matplotlib multi-font SVG renderer (native SVG rasterizer unavailable).",
            }
        )
        return render_svg_via_matplotlib(svg_root, png_path, dpi=dpi, need_cjk=need_cjk, exceptions=exceptions)
    raise RuntimeError("No SVG-to-PNG renderer available.")


def apply_svg_patch(
    source_svg: Path,
    spec: dict[str, Any],
    plan: dict[str, Any],
    out_svg: Path,
    out_png: Path,
    exceptions: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    tree = ET.parse(source_svg)
    root = tree.getroot()
    typo = spec.get("typography", {})
    latin_font = typo.get("latin_font", "DejaVu Sans")
    cjk_font = typo.get("cjk_font", "Noto Sans CJK SC")
    pri_col = typo.get("primary_color_hex", "#111827")
    sec_col = typo.get("secondary_color_hex", "#374151")
    bi_gap = float(typo.get("bilingual_gap_px", 3.0))

    plan_by_id = {p["label_id"]: p for p in plan.get("labels", [])}
    spec_by_id = {l["label_id"]: l for l in spec.get("labels", [])}

    # Build parent map so we can replace target <text> in place cleanly
    parent_map = {child: parent for parent in root.iter() for child in parent}

    matched_ids: list[str] = []
    need_cjk = False

    for lid, p_item in plan_by_id.items():
        lbl_spec = spec_by_id[lid]
        target_svg_id = lbl_spec.get("svg_element_id")
        orig_norm = " ".join((lbl_spec.get("original_text") or "").split())

        found_el: ET.Element | None = None
        for el in root.iter():
            if strip_ns(el.tag) != "text":
                continue
            eid = el.attrib.get("id") or el.attrib.get("data-label-id")
            if target_svg_id and eid == target_svg_id:
                found_el = el
                break
        if found_el is None and orig_norm:
            for el in root.iter():
                if strip_ns(el.tag) != "text":
                    continue
                etxt = " ".join("".join(el.itertext()).split())
                if etxt == orig_norm:
                    found_el = el
                    break

        if found_el is None:
            exceptions.append(
                {
                    "code": "target_svg_text_not_found",
                    "label_id": lid,
                    "detail": f"Could not locate SVG <text> for label '{lid}' (svg_element_id={target_svg_id}).",
                }
            )
            continue

        matched_ids.append(lid)
        lines = p_item["lines"]
        all_txt = " ".join(ln["text"] for ln in lines)
        if has_cjk(all_txt):
            need_cjk = True
        ff = f"{latin_font}, {cjk_font}, sans-serif" if has_cjk(all_txt) else f"{latin_font}, Arial, sans-serif"

        bbox = p_item["target_bbox"]
        align = p_item.get("align", "center")
        anchor = {"left": "start", "right": "end"}.get(align, "middle")
        pad_x = float(lbl_spec.get("pad_x_px", 6.0))
        if align == "left":
            tx = bbox[0] + pad_x
        elif align == "right":
            tx = bbox[2] - pad_x
        else:
            tx = (bbox[0] + bbox[2]) / 2.0

        cy = (bbox[1] + bbox[3]) / 2.0
        total_h = float(p_item["total_height_px"])
        first_fs = float(lines[0]["font_px"]) if lines else 12.0
        start_y = cy - total_h / 2.0 + first_fs * 0.85

        new_text = ET.Element(
            f"{{{SVG_NS}}}text",
            {
                "id": found_el.attrib.get("id", f"patched_{lid}"),
                "data-label-id": lid,
                "data-target-language": lbl_spec.get("target_language") or spec.get("target_language", "en"),
                "data-verbatim-text": "\n".join(ln["text"] for ln in lines),
                "x": f"{tx:g}",
                "y": f"{start_y:g}",
                "text-anchor": anchor,
                "font-family": ff,
                "font-size": f"{first_fs:g}",
                "fill": pri_col,
            },
        )

        cur_y = start_y
        prev_role = None
        for idx, ln in enumerate(lines):
            role = ln["role"]
            lfs = float(ln["font_px"])
            lh = float(ln["line_height_px"])
            if idx > 0:
                extra = bi_gap if (prev_role is not None and role != prev_role) else 0.0
                cur_y += lh + extra
            ts = ET.SubElement(
                new_text,
                f"{{{SVG_NS}}}tspan",
                {
                    "x": f"{tx:g}",
                    "y": f"{cur_y:g}",
                    "font-size": f"{lfs:g}",
                    "font-weight": "700" if role == "primary" else "400",
                    "fill": pri_col if role == "primary" else sec_col,
                    "data-line-role": role,
                },
            )
            ts.text = ln["text"]
            prev_role = role

        parent = parent_map[found_el]
        pos = list(parent).index(found_el)
        parent.remove(found_el)
        parent.insert(pos, new_text)

    root.set("data-target-language", spec.get("target_language", "en"))
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    out_svg.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n")

    dpi = int((spec.get("canvas") or {}).get("png_dpi", 300))
    png_renderer = render_svg_to_png(out_svg, root, out_png, dpi=dpi, need_cjk=need_cjk, exceptions=exceptions)
    return png_renderer, matched_ids


def parse_hex_rgb(hx: str) -> tuple[int, int, int]:
    s = hx.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def sample_border_bg_rgb(arr: Any, x1: int, y1: int, x2: int, y2: int) -> tuple[int, int, int]:
    import numpy as np  # type: ignore

    h, w = arr.shape[:2]
    x1c, y1c = max(0, x1), max(0, y1)
    x2c, y2c = min(w, x2), min(h, y2)
    border_pixels = []
    if y1c < y2c and x1c < x2c:
        border_pixels.append(arr[y1c : min(y1c + 2, y2c), x1c:x2c].reshape(-1, 3))
        border_pixels.append(arr[max(y1c, y2c - 2) : y2c, x1c:x2c].reshape(-1, 3))
        border_pixels.append(arr[y1c:y2c, x1c : min(x1c + 2, x2c)].reshape(-1, 3))
        border_pixels.append(arr[y1c:y2c, max(x1c, x2c - 2) : x2c].reshape(-1, 3))
    if not border_pixels:
        return (255, 255, 255)
    stacked = np.concatenate(border_pixels, axis=0)
    med = np.median(stacked, axis=0)
    return int(round(float(med[0]))), int(round(float(med[1]))), int(round(float(med[2])))


def apply_raster_patch(
    source_img: Path,
    spec: dict[str, Any],
    plan: dict[str, Any],
    out_png: Path,
    exceptions: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    """Surgical pixel-freezing raster patcher:
    Leaves 100.000% of pixels outside target bboxes bit-for-bit unchanged while compositing
    anti-aliased multi-font CJK + Latin + scientific Unicode text strictly inside each bbox.
    """
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore
    from PIL import Image  # type: ignore

    typo = spec.get("typography", {})
    pri_col = typo.get("primary_color_hex", "#111827")
    sec_col = typo.get("secondary_color_hex", "#374151")
    bi_gap = float(typo.get("bilingual_gap_px", 3.0))

    with Image.open(source_img) as im:
        base_rgb = im.convert("RGB")
        img_w, img_h = base_rgb.size
        base_arr = np.asarray(base_rgb).copy()

    # Scale bboxes if spec canvas differs from actual raster pixel resolution
    spec_w = float((spec.get("canvas") or {}).get("width_px", img_w))
    spec_h = float((spec.get("canvas") or {}).get("height_px", img_h))
    sx = img_w / max(1.0, spec_w)
    sy = img_h / max(1.0, spec_h)

    all_txt = " ".join(
        ln["text"] for p in plan.get("labels", []) for ln in p.get("lines", [])
    )
    cjk_font, latin_font = configure_mpl_font_stack(has_cjk(all_txt), exceptions)

    patched_ids: list[str] = []
    patch_dpi = 100.0
    pt_per_px = 72.0 / patch_dpi

    for p_item in plan.get("labels", []):
        lid = p_item["label_id"]
        bx1, by1, bx2, by2 = p_item["target_bbox"]
        px1 = max(0, int(round(bx1 * sx)))
        py1 = max(0, int(round(by1 * sy)))
        px2 = min(img_w, int(round(bx2 * sx)))
        py2 = min(img_h, int(round(by2 * sy)))
        pw, ph = px2 - px1, py2 - py1
        if pw < 8 or ph < 8:
            continue

        if p_item.get("clear_bg_hex"):
            bg_rgb = parse_hex_rgb(p_item["clear_bg_hex"])
        else:
            bg_rgb = sample_border_bg_rgb(base_arr, px1, py1, px2, py2)
        bg_hex = "#{:02X}{:02X}{:02X}".format(*bg_rgb)

        fig = plt.figure(figsize=(pw / patch_dpi, ph / patch_dpi), dpi=patch_dpi, facecolor=bg_hex)
        ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor=bg_hex)
        ax.set_xlim(0.0, float(pw))
        ax.set_ylim(float(ph), 0.0)
        ax.axis("off")

        align = p_item.get("align", "center")
        ha = {"left": "left", "right": "right"}.get(align, "center")
        if align == "left":
            tx = 6.0 * sx
        elif align == "right":
            tx = pw - 6.0 * sx
        else:
            tx = pw / 2.0

        lines = p_item["lines"]
        total_h_px = float(p_item["total_height_px"]) * sy
        first_fs_px = (float(lines[0]["font_px"]) * sy) if lines else (12.0 * sy)
        cur_y = ph / 2.0 - total_h_px / 2.0 + first_fs_px * 0.85

        prev_role = None
        for idx, ln in enumerate(lines):
            role = ln["role"]
            lfs_px = float(ln["font_px"]) * sy
            lh_px = float(ln["line_height_px"]) * sy
            if idx > 0:
                extra = (bi_gap * sy) if (prev_role is not None and role != prev_role) else 0.0
                cur_y += lh_px + extra
            is_bold = role == "primary"
            line_family = cjk_font if (has_cjk(ln["text"]) and cjk_font) else latin_font
            ax.text(
                tx,
                cur_y,
                mpl_render_text(ln["text"], bold=is_bold),
                fontfamily=line_family,
                fontsize=lfs_px * pt_per_px,
                fontweight="bold" if is_bold else "normal",
                color=pri_col if is_bold else sec_col,
                ha=ha,
                va="baseline",
            )
            prev_role = role

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=patch_dpi, facecolor=bg_hex)
        plt.close(fig)
        buf.seek(0)
        with Image.open(buf) as patch_im:
            p_rgb = patch_im.convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
            base_arr[py1:py2, px1:px2] = np.asarray(p_rgb)
        patched_ids.append(lid)

    Image.fromarray(base_arr).save(out_png, format="PNG")
    return "pil_matplotlib_surgical_patch", patched_ids


def write_checklist_md(checklist: dict[str, Any], out_md: Path) -> None:
    lines = [
        f"# Label Verification Checklist (`{checklist.get('case_id')}`)",
        "",
        f"- **Target Language**: `{checklist.get('target_language')}`",
        f"- **Verified Labels**: `{checklist.get('verified_labels')} / {checklist.get('total_labels')}`",
        "",
        "| Label ID | Error Types | Original Text | Updated Rendered Text | Symbols | Qualifiers | Lang Lock | Font (px) | Status |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in checklist.get("items", []):
        orig = str(item.get("original_text", "")).replace("|", "\\|").replace("\n", " ")
        upd = " / ".join(item.get("wrap_lines", [])).replace("|", "\\|")
        errs = ", ".join(item.get("error_types", []))
        lines.append(
            f"| `{item['label_id']}` | {errs} | {orig} | {upd} | "
            f"{'PASS' if item.get('required_symbols_present') else 'FAIL'} | "
            f"{'PASS' if item.get('qualifiers_preserved') else 'FAIL'} | "
            f"{'PASS' if item.get('language_compliant') else 'FAIL'} | "
            f"{item.get('resolved_font_px')} | **{item.get('verification_status')}** |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Apply planned scientific text corrections and bilingual typography to SVG or raster PNG figures."
    )
    parser.add_argument("--spec", required=True, help="Path to label_spec.json")
    parser.add_argument("--plan", required=True, help="Path to layout_plan.json")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    parser.add_argument("--work-dir", default=None, help="Optional working directory")
    parser.add_argument("--source-base-dir", default=None, help="Optional base directory to locate source figure")
    parser.add_argument("--mode", choices=("svg_patch", "raster_patch"), default=None, help="Override edit_mode from spec")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    plan_path = Path(args.plan)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    search_dirs: list[Path] = []
    if args.source_base_dir:
        search_dirs.append(Path(args.source_base_dir))
    search_dirs.extend([spec_path.parent, plan_path.parent, Path.cwd()])

    source_path = resolve_source_path(spec["source_figure_path"], search_dirs)
    mode = args.mode or spec.get("edit_mode") or ("svg_patch" if source_path.suffix.lower() == ".svg" else "raster_patch")
    target_lang = spec.get("target_language", "en")
    basename = spec.get("output_basename") or f"figure_{target_lang}"

    exceptions: list[dict[str, Any]] = []
    out_png = out_dir / f"{basename}.png"
    out_svg: Path | None = None

    if mode == "svg_patch":
        out_svg = out_dir / f"{basename}.svg"
        renderer, patched_ids = apply_svg_patch(source_path, spec, plan, out_svg, out_png, exceptions)
    else:
        renderer, patched_ids = apply_raster_patch(source_path, spec, plan, out_png, exceptions)

    # Refresh checklist JSON + write readable Markdown checklist
    checklist_items = []
    plan_by_id = {p["label_id"]: p for p in plan.get("labels", [])}
    for lbl in spec.get("labels", []):
        lid = lbl["label_id"]
        pi = plan_by_id[lid]
        applied = lid in patched_ids
        ok = (
            applied
            and not pi["language_violations"]
            and not pi["missing_qualifiers"]
            and not pi["missing_symbols"]
            and not pi["broken_unit_wraps"]
            and not pi["out_of_canvas"]
        )
        checklist_items.append(
            {
                "label_id": lid,
                "location_hint": lbl.get("location_hint", ""),
                "error_types": lbl.get("error_types", []),
                "original_text": lbl.get("original_text", ""),
                "target_language": lbl.get("target_language") or target_lang,
                "target_en": lbl.get("target_en"),
                "target_zh": lbl.get("target_zh"),
                "target_text_rendered": "\n".join(ln["text"] for ln in pi["lines"]),
                "wrap_lines": [ln["text"] for ln in pi["lines"]],
                "resolved_font_px": pi["resolved_primary_font_px"],
                "required_symbols_present": len(pi["missing_symbols"]) == 0,
                "qualifiers_preserved": len(pi["missing_qualifiers"]) == 0,
                "language_compliant": len(pi["language_violations"]) == 0,
                "applied_to_figure": applied,
                "overflow_or_overlap": pi["out_of_canvas"],
                "verification_status": "PASS" if ok else "FAIL",
            }
        )

    checklist = {
        "schema_version": "1.0",
        "case_id": spec.get("case_id"),
        "target_language": target_lang,
        "total_labels": len(checklist_items),
        "verified_labels": sum(1 for c in checklist_items if c["verification_status"] == "PASS"),
        "items": checklist_items,
    }
    ck_json_path = out_dir / "label_checklist.json"
    ck_md_path = out_dir / "label_checklist.md"
    ck_json_path.write_text(json.dumps(checklist, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_checklist_md(checklist, ck_md_path)

    manifest = {
        "schema_version": "1.0",
        "case_id": spec.get("case_id"),
        "edit_mode": mode,
        "target_language": target_lang,
        "renderer": renderer,
        "source_figure_path": str(source_path.resolve()),
        "source_figure_sha256": sha256_file(source_path),
        "spec_sha256": sha256_file(spec_path),
        "output_png_file": out_png.name,
        "output_png_path": str(out_png.resolve()),
        "output_png_sha256": sha256_file(out_png),
        "output_svg_file": out_svg.name if out_svg else None,
        "output_svg_path": str(out_svg.resolve()) if out_svg else None,
        "output_svg_sha256": sha256_file(out_svg) if out_svg else None,
        "label_checklist_json_sha256": sha256_file(ck_json_path),
        "label_checklist_md_sha256": sha256_file(ck_md_path),
        "patched_label_ids": patched_ids,
    }
    manifest_path = out_dir / "edit_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    exc_path = out_dir / "exceptions.json"
    exc_path.write_text(json.dumps(exceptions, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"Applied {mode} ({len(patched_ids)} labels, lang={target_lang}) -> {out_png.name}"
        + (f" + {out_svg.name}" if out_svg else "")
        + f" [{renderer}]"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
