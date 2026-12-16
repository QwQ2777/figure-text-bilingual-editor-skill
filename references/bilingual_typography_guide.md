# Scientific Text Correction & Bilingual Typesetting Specification (G04)

This guide defines the typography, scientific symbol integrity, language-locking,
and non-target preservation standards enforced by `figure-text-bilingual-editor`.

---

## 1. Scientific Symbols, Units & Formula Integrity

1. **Exact Unicode Scientific Glyphs (Never ASCII Approximations unless specified)**:
   - Micro: `μ` (`U+03BC`), NOT `u` (e.g., `50 μm`, `10 μM`, `2.5 μL`).
   - Temperature degree: `°C` (`U+00B0` + `C`), NOT `degC` or `oC`.
   - Plus-minus: `±` (`U+00B1`), NOT `+/-`.
   - Multiplication & middle dot: `×` (`U+00D7`), `·` (`U+00B7`) (e.g., `1.2 × 10⁻⁶`, `m²·s⁻¹`).
   - Greek letters: `α`, `β`, `γ`, `δ`, `Δ`, `λ`, `σ`, `Ω` rendered as exact Unicode.
   - Inequality & minus: `≤`, `≥`, `−` (`U+2212` or `-` matching exact case specification).
   - Subscripts & superscripts: Use exact case-given Unicode (`CO₂`, `H₂O`, `Fe₃O₄`, `10⁻⁶`, `cm⁻²`) or SVG `<tspan baseline-shift="sub/super" font-size="75%">` when vector rendering.
2. **Atomic Non-Breaking Units & Expressions**:
   - NEVER insert a line break between:
     - a numeric value and its unit (`37 °C`, `450 nm`, `0.5 mg/mL`, `50 μm`, `24 h`)
     - a statistical operator and value (`p < 0.01`, `R² = 0.96`, `n = 48`)
     - a chemical formula token (`CO₂`, `H₂SO₄`, `Ca²⁺`)
   - Use non-breaking space (`\u00A0`) or atomic token grouping inside the line wrapper.
3. **Zero Qualifier Deletion**:
   - Never drop experimental modifiers such as `(pH 7.4, 37 °C)`, `in vivo`, `wild-type`, `n = 3 replicates`, or `± SD` to make text shorter.

---

## 2. Language Version Lock Rules

| `target_language` | Allowed Label Composition | Strictly Forbidden |
|---|---|---|
| `"en"` | Exact case-given English text only | Any Chinese characters (even if `task.md` is written in Chinese!) |
| `"zh"` | Exact case-given Chinese text (plus standard SI/chemical symbols like `nm`, `μm`, `pH`, `CO₂`) | Unrequested English full-sentence duplicates |
| `"bilingual_zh_en"` | Chinese primary line(s) stacked cleanly above English secondary line(s) | Missing either language, inconsistent order across labels, or inline collision |
| `"bilingual_en_zh"` | English primary line(s) stacked cleanly above Chinese secondary line(s) | Missing either language or swapped hierarchy |

- Output **ONLY** the language version(s) specified by the case in `/app/output/`. Never leave extra unrequested language variants in `/app/output/`.

---

## 3. Bilingual Stacking, Wrapping & Anti-Collision Rules

1. **Bilingual Visual Hierarchy**:
   - Primary language line(s): base font size (`1.0x`), bold/semibold (`#111827` or matching original text color).
   - Secondary language line(s): `0.85x` of primary font size (never below `8.0 px`), regular weight, slightly softer neutral ink (`#374151` or matching original label ink).
   - Vertical spacing: intra-language line leading `1.22x`; gap between primary and secondary language block `0.25x` of primary size; minimum `6 px` breathing clearance from borders, arrows, and neighboring labels.
2. **Balanced Multi-Line Wrapping**:
   - When a label requires `k >= 2` lines, prefer balanced line widths (avoiding a 90%-width first line followed by a 1-word orphan second line).
3. **Font Pairing & CJK Safety**:
   - Match the original figure's sans-serif / serif style (default sans-serif: `DejaVu Sans` / `Arial` / `Helvetica` paired with `Noto Sans CJK SC` / `Source Han Sans SC` / `WenQuanYi Micro Hei` / `Microsoft YaHei`).
   - Verify font glyph coverage before rendering CJK text so zero tofu boxes (`□□□`) occur.

---

## 4. Non-Target Graphics Freeze Contract (Image-Edit & Surgical Patch)

- **Image-Editing Prompt Freeze (Track A)**: Explicitly enumerate (a) every target label to replace (`old -> new` + exact anchor + line breaks) and (b) every non-target element to freeze (curves, axes, colorbar, icons, arrows, node colors, unedited annotations).
- **SVG Patch Freeze (Track B1)**: Mutate ONLY target `<text>` nodes (`data-label-id` / matched text); preserve 100% of `<path>`, `<rect>`, `<circle>`, `<line>`, `<polygon>`, `<defs>`, and non-target `<text>` byte-for-byte.
- **Raster Surgical Patch Freeze (Track B2)**: Compute an explicit binary mask of target label bounding boxes; sample seamless local background per box; composite razor-sharp Unicode text strictly inside target boxes while leaving 100% of pixels outside the target boxes untouched (`MAE = 0.0`).
