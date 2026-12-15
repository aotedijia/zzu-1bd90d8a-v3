#!/usr/bin/env python3
"""Publication-grade Scientific Data Chart Renderer with Bidirectional Source Provenance.

Supports 10 chart types bound directly to real tabular data (CSV/TSV/XLSX/JSON):
  bar, grouped_bar, stacked_bar, line, scatter, box, violin, heatmap (long & wide),
  volcano, dotplot.

Key guarantees:
  - Bidirectional traceability: every plotted graphic artist is tagged with an explicit
    SVG `id` via Matplotlib `set_gid(...)` and recorded in `data_mapping.json`
    (`svg_to_data` AND `data_to_svg` with 1-based source row index, columns, raw values,
    source SHA256, and exact reproducibility command).
  - Journal presets (`nature_single`, `nature_onehalf`, `nature_double`, `science_double`,
    `cell_double`, `elsevier_double`, `slide_16x9`) with editable text (`svg.fonttype="none"`,
    `pdf.fonttype=42`), Okabe-Ito colorblind/grayscale-safe palettes, automatic CJK font
    discovery (`fc-list`), error-bar meaning footnotes, significance brackets with auto-headroom,
    and optional transparent background export.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#56B4E9", "#334155", "#000000"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sanitize_gid(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw).strip())
    return cleaned if cleaned and cleaned[0].isalpha() else f"el_{cleaned}"


def has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" for ch in text)


def discover_cjk_fonts() -> List[str]:
    found: List[str] = []
    if shutil.which("fc-list"):
        try:
            proc = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=6, check=False)
            if proc.returncode == 0:
                fams = [ln.split(",")[0].strip() for ln in proc.stdout.splitlines() if ln.strip()]
                for pref in ("Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", "Source Han Sans SC", "Microsoft YaHei", "SimHei"):
                    if pref in fams and pref not in found:
                        found.append(pref)
                if not found and fams:
                    found.append(fams[0])
        except Exception:
            pass
    for fallback in ("Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "WenQuanYi Micro Hei"):
        if fallback not in found:
            found.append(fallback)
    return found


def load_presets() -> Dict[str, Any]:
    p = Path(__file__).resolve().parent.parent / "references" / "chart_presets.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_rows(data_path: Path, sheet: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    suf = data_path.suffix.lower()
    if suf in {".csv", ".tsv"}:
        delim = "\t" if suf == ".tsv" else ","
        with data_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            return list(reader.fieldnames or []), list(reader)
    if suf == ".json":
        obj = json.loads(data_path.read_text(encoding="utf-8-sig"))
        rows = obj if isinstance(obj, list) else obj.get("rows", obj.get("data", []))
        cols: List[str] = []
        for r in rows:
            if isinstance(r, dict):
                for k in r.keys():
                    if k not in cols:
                        cols.append(k)
        return cols, [r for r in rows if isinstance(r, dict)]
    if suf in {".xlsx", ".xls"}:
        import pandas as pd  # type: ignore

        df = pd.read_excel(str(data_path), sheet_name=sheet or 0)
        return [str(c) for c in df.columns], df.to_dict(orient="records")
    raise RuntimeError(f"Unsupported data format: {suf}")


def to_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in {"na", "nan", "null", "none", "n/a", "-"}:
        return None
    try:
        fv = float(s)
        return fv if math.isfinite(fv) else None
    except ValueError:
        return None


def parse_pvalue(v: Any) -> Tuple[Optional[float], bool]:
    """Parse exact or censored p-values such as '<0.001', '<= 1e-4', 'p < 0.01'."""
    fv = to_float(v)
    if fv is not None:
        return fv, False
    if v is None:
        return None, False
    s = str(v).strip()
    m = re.match(r"^(?:[pP]\s*)?(?:<=|>=|<|>|≤|≥)\s*([0-9]*\.?[0-9]+(?:[eE][+-]?\d+)?)$", s)
    if m:
        try:
            pv = float(m.group(1))
            if math.isfinite(pv) and pv > 0:
                return pv, True
        except ValueError:
            pass
    return None, False


def place_non_overlapping_labels(ax: Any, items: List[Tuple[float, float, str]], fontsize: float) -> None:
    """Deterministic greedy 2D label placement in data-normalized coords to eliminate volcano/scatter label collisions."""
    if not items:
        return
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    dx_span = max(1e-9, x1 - x0)
    dy_span = max(1e-9, y1 - y0)
    # Add breathing margin so edge labels never clip against axes boundaries
    ax.set_xlim(x0 - dx_span * 0.08, x1 + dx_span * 0.14)
    ax.set_ylim(y0 - dy_span * 0.04, y1 + dy_span * 0.12)
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    dx_span = max(1e-9, x1 - x0)
    dy_span = max(1e-9, y1 - y0)

    placed_boxes: List[Tuple[float, float, float, float]] = []
    # Sort highest-y first so top significant genes get cleanest slots
    ordered = sorted(items, key=lambda it: (-it[1], -abs(it[0])))
    candidates = [
        (5, 4, "left", "bottom"),
        (-5, 4, "right", "bottom"),
        (5, -10, "left", "top"),
        (-5, -10, "right", "top"),
        (0, 12, "center", "bottom"),
        (0, -14, "center", "top"),
        (14, 12, "left", "bottom"),
        (-14, 12, "right", "bottom"),
        (14, -14, "left", "top"),
        (-14, -14, "right", "top"),
        (0, 22, "center", "bottom"),
        (0, -24, "center", "top"),
    ]
    for xv, yv, txt in ordered:
        nx = (xv - x0) / dx_span
        ny = (yv - y0) / dy_span
        w_n = max(0.06, len(txt) * 0.022 * (fontsize / 7.2))
        h_n = 0.062 * (fontsize / 7.2)
        best = candidates[0]
        best_pen = 1e9
        best_box = (0.0, 0.0, 0.0, 0.0)
        for ox_pt, oy_pt, ha, va in candidates:
            ox_n = ox_pt / 240.0
            oy_n = oy_pt / 180.0
            bx0 = nx + ox_n - (w_n if ha == "right" else (w_n * 0.5 if ha == "center" else 0.0))
            by0 = ny + oy_n - (h_n if va == "top" else 0.0)
            bx1, by1 = bx0 + w_n, by0 + h_n
            pen = 0.0
            if bx0 < 0.01 or bx1 > 0.99 or by0 < 0.02 or by1 > 0.98:
                pen += 4.0
            for px0, py0, px1, py1 in placed_boxes:
                ovx = min(bx1, px1) - max(bx0, px0)
                ovy = min(by1, py1) - max(by0, py0)
                if ovx > 0 and ovy > 0:
                    pen += 10.0 + (ovx * ovy) * 100.0
            pen += (abs(ox_pt) + abs(oy_pt)) * 0.01
            if pen < best_pen:
                best_pen = pen
                best = (ox_pt, oy_pt, ha, va)
                best_box = (bx0, by0, bx1, by1)
            if pen < 0.25:
                break
        placed_boxes.append(best_box)
        ox_pt, oy_pt, ha, va = best
        need_leader = (abs(ox_pt) >= 12 or abs(oy_pt) >= 12)
        ax.annotate(
            txt,
            (xv, yv),
            xytext=(ox_pt, oy_pt),
            textcoords="offset points",
            ha=ha,
            va=va,
            fontsize=fontsize,
            color="#0F172A",
            arrowprops={"arrowstyle": "-", "color": "#64748B", "lw": 0.6} if need_leader else None,
        )


def inject_svg_metadata(svg_path: Path, prov_meta: Dict[str, Any]) -> None:
    txt = svg_path.read_text(encoding="utf-8")
    if 'id="scientific-provenance"' in txt:
        return
    meta_xml = f'\n <metadata id="scientific-provenance">\n  <![CDATA[{json.dumps(prov_meta, ensure_ascii=False)}]]>\n </metadata>\n'
    m = re.search(r"<svg\b[^>]*>", txt)
    if m:
        pos = m.end()
        svg_path.write_text(txt[:pos] + meta_xml + txt[pos:], encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render publication-grade scientific chart with bidirectional source mapping.")
    parser.add_argument("--data", required=True, help="Source data table (CSV/TSV/XLSX/JSON)")
    parser.add_argument("--chart-spec", required=True, help="Chart specification JSON")
    parser.add_argument("--out-prefix", required=True, help="Output file prefix (creates .svg, .pdf, .png)")
    parser.add_argument("--out-mapping", required=True, help="Output bidirectional data_mapping.json")
    parser.add_argument("--dpi", type=int, default=300, help="PNG DPI (default: 300)")
    parser.add_argument("--transparent", action="store_true", help="Export with transparent figure/axes background")
    args = parser.parse_args()

    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore

    data_path = Path(args.data)
    spec = json.loads(Path(args.chart_spec).read_text(encoding="utf-8-sig"))
    presets = load_presets()
    j_table = presets.get("journal_presets") or {}
    preset_name = str(spec.get("journal_preset") or "nature_double")
    jp = j_table.get(preset_name, j_table.get("nature_double", {}))

    columns, rows = load_rows(data_path, sheet=spec.get("sheet"))
    src_sha = sha256_file(data_path)
    chart_type = str(spec.get("chart_type") or "grouped_bar").strip().lower()

    x_col = spec.get("x_col") or spec.get("x")
    y_col = spec.get("y_col") or spec.get("y")
    group_col = spec.get("group_col") or spec.get("group") or spec.get("hue")
    err_col = spec.get("err_col") or spec.get("yerr") or spec.get("error_col")
    val_col = spec.get("value_col") or spec.get("z_col")
    row_col = spec.get("row_col")
    size_col = spec.get("size_col")
    color_col = spec.get("color_col")
    label_col = spec.get("label_col")
    n_col = spec.get("n_col")

    # Configure editable vector typography + CJK discovery
    base_pt = float(spec.get("base_font_pt") or jp.get("base_font_pt", 8.8))
    title_pt = float(spec.get("title_font_pt") or jp.get("title_font_pt", 10.2))
    tick_pt = float(spec.get("tick_font_pt") or jp.get("tick_font_pt", 7.8))
    lw_pt = float(spec.get("line_width_pt") or jp.get("line_width_pt", 1.4))
    ax_lw = float(spec.get("axis_width_pt") or jp.get("axis_width_pt", 0.85))

    raw_blob = json.dumps(spec, ensure_ascii=False) + json.dumps(rows[:50], ensure_ascii=False)
    font_list = list(spec.get("font_sans") or jp.get("font_stack") or ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"])
    if has_cjk(raw_blob):
        cjk_f = discover_cjk_fonts()
        font_list = cjk_f + [f for f in font_list if f not in cjk_f]

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["font.sans-serif"] = font_list
    plt.rcParams["font.size"] = base_pt
    plt.rcParams["axes.linewidth"] = ax_lw

    pal_name = str(spec.get("palette") or "okabe_ito")
    pal_dict = presets.get("palettes") or {}
    palette = list(spec.get("colors") or pal_dict.get(pal_name) or DEFAULT_OKABE_ITO)
    markers = presets.get("markers") or ["o", "s", "^", "D", "v", "P", "X"]
    linestyles = presets.get("linestyles") or ["-", "--", "-.", ":"]

    width_mm = float(spec.get("width_mm") or jp.get("width_mm", 183.0))
    height_mm = float(spec.get("height_mm") or jp.get("default_height_mm", 108.0))
    transparent = bool(args.transparent or spec.get("transparent", False))

    fig, ax = plt.subplots(figsize=(width_mm / 25.4, height_mm / 25.4), constrained_layout=True)
    if transparent:
        fig.patch.set_alpha(0.0)
        ax.patch.set_alpha(0.0)

    svg_to_data: Dict[str, Dict[str, Any]] = {}
    data_to_svg: Dict[str, List[str]] = {}
    skipped_rows: List[Dict[str, Any]] = []
    legend_alignment: List[Dict[str, Any]] = []

    auto_sd_used = False

    def bind_element(gid: str, row_idx: Any, payload: Dict[str, Any]) -> str:
        clean_id = sanitize_gid(gid)
        if clean_id in svg_to_data:
            k = 2
            while f"{clean_id}_{k}" in svg_to_data:
                k += 1
            clean_id = f"{clean_id}_{k}"
        if isinstance(row_idx, list):
            svg_to_data[clean_id] = {"source_file": data_path.name, "row_indices": row_idx, **payload}
            for ri_item in row_idx:
                data_to_svg.setdefault(str(ri_item), []).append(clean_id)
        else:
            svg_to_data[clean_id] = {"source_file": data_path.name, "row_index": row_idx, **payload}
            data_to_svg.setdefault(str(row_idx), []).append(clean_id)
        return clean_id

    def ordered_unique(col_name: str, explicit_order: Optional[List[str]] = None) -> List[str]:
        if explicit_order:
            return [str(v) for v in explicit_order]
        out: List[str] = []
        for r in rows:
            sv = str(r.get(col_name, "")).strip()
            if sv and sv not in out:
                out.append(sv)
        return out

    # ---------------- CHART RENDERERS ----------------
    if chart_type in {"bar", "grouped_bar", "stacked_bar"}:
        if not x_col or not y_col:
            raise KeyError(f"{chart_type} requires x_col and y_col. Available: {columns}")
        x_cats = ordered_unique(x_col, spec.get("category_order"))
        g_cats = ordered_unique(group_col, spec.get("series_order")) if group_col else [spec.get("series_label") or y_col]
        horizontal = bool(spec.get("horizontal", False))

        # Collect ALL rows per (x, g) so raw replicate observations aggregate cleanly (mean ± SD) instead of overwriting
        agg_mode = str(spec.get("agg") or "mean").strip().lower()
        cell_rows: Dict[Tuple[str, str], List[Tuple[int, float, Optional[float], Optional[str]]]] = {}
        for ridx, r in enumerate(rows, start=1):
            xv = str(r.get(x_col, "")).strip()
            gv = str(r.get(group_col, "")).strip() if group_col else g_cats[0]
            yv = to_float(r.get(y_col))
            if not xv or yv is None:
                skipped_rows.append({"row_index": ridx, "reason": f"Missing/non-numeric {y_col}"})
                continue
            ev = to_float(r.get(err_col)) if err_col else None
            nv = str(r.get(n_col)).strip() if n_col and r.get(n_col) not in (None, "") else None
            cell_rows.setdefault((xv, gv), []).append((ridx, yv, ev, nv))

        x_pos = np.arange(len(x_cats), dtype=float)
        n_g = len(g_cats)
        bar_w = (0.76 / max(1, n_g)) if chart_type == "grouped_bar" else 0.58
        bottoms = np.zeros(len(x_cats), dtype=float)
        neg_bottoms = np.zeros(len(x_cats), dtype=float)
        y_top_seen = 0.0
        y_bot_seen = 0.0
        has_neg_bar = False
        has_pos_bar = False
        pending_val_labels: List[Tuple[float, float, float, str]] = []
        rng_bar = np.random.default_rng(42)

        for gi, gv in enumerate(g_cats):
            col = palette[gi % len(palette)]
            legend_alignment.append({"series": gv, "color": col})
            offs = (gi - (n_g - 1) / 2.0) * bar_w if chart_type == "grouped_bar" else 0.0
            for xi, xv in enumerate(x_cats):
                entries = cell_rows.get((xv, gv))
                if not entries:
                    continue
                if len(entries) == 1:
                    ridx, yv, ev, nv = entries[0]
                    row_ref: Any = ridx
                    raw_vals = [yv]
                    gid_seed = f"bar-r{ridx}-{xv}-{gv}"
                else:
                    raw_vals = [e[1] for e in entries]
                    row_ref = [e[0] for e in entries]
                    arr_v = np.asarray(raw_vals, dtype=float)
                    if agg_mode == "median":
                        yv = float(np.median(arr_v))
                    elif agg_mode == "sum":
                        yv = float(np.sum(arr_v))
                    else:
                        yv = float(np.mean(arr_v))
                    if err_col and any(e[2] is not None for e in entries):
                        ev = float(np.mean([e[2] for e in entries if e[2] is not None]))
                    elif agg_mode != "sum" and len(raw_vals) >= 2:
                        ev = float(np.std(arr_v, ddof=1))
                        auto_sd_used = True
                    else:
                        ev = None
                    nv = str(len(raw_vals))
                    gid_seed = f"bar-r{row_ref[0]}_{row_ref[-1]}-{xv}-{gv}"

                pos = x_pos[xi] + offs
                lbl_for_leg = gv if xi == 0 else "_nolegend_"
                gid = bind_element(
                    gid_seed,
                    row_ref,
                    {
                        "x_col": x_col, "y_col": y_col, "group_col": group_col, "err_col": err_col,
                        "x": xv, "group": gv, "y": round(yv, 6), "err": round(ev, 6) if ev is not None else None,
                        "n": len(raw_vals), "agg": agg_mode if len(raw_vals) > 1 else "raw", "raw_values": raw_vals,
                    },
                )
                if yv < 0:
                    has_neg_bar = True
                elif yv > 0:
                    has_pos_bar = True
                base_off = (neg_bottoms[xi] if yv < 0 else bottoms[xi]) if chart_type == "stacked_bar" else 0.0
                if horizontal:
                    rects = ax.barh(
                        pos, yv, height=bar_w * 0.92, left=base_off,
                        xerr=ev if ev is not None else None, capsize=3, color=col, edgecolor="#1E293B", linewidth=0.65,
                        label=lbl_for_leg, error_kw={"ecolor": "#0F172A", "elinewidth": 1.0, "capthick": 1.0},
                    )
                else:
                    rects = ax.bar(
                        pos, yv, width=bar_w * 0.92, bottom=base_off,
                        yerr=ev if ev is not None else None, capsize=3, color=col, edgecolor="#1E293B", linewidth=0.65,
                        label=lbl_for_leg, error_kw={"ecolor": "#0F172A", "elinewidth": 1.0, "capthick": 1.0},
                    )
                for rect in rects:
                    rect.set_gid(gid)
                if len(entries) > 1 and spec.get("show_points", True) and not horizontal and chart_type != "stacked_bar":
                    for r_e, y_e, _, _ in entries:
                        jx = pos + float(rng_bar.uniform(-bar_w * 0.18, bar_w * 0.18))
                        ax.scatter([jx], [y_e], color="#0F172A", s=14, alpha=0.7, zorder=4)
                top_val = base_off + max(yv + (ev or 0.0), max(raw_vals) if (len(entries) > 1 and spec.get("show_points", True)) else yv)
                bot_val = base_off + min(yv - (ev or 0.0), min(raw_vals) if (len(entries) > 1 and spec.get("show_points", True)) else yv)
                y_top_seen = max(y_top_seen, top_val)
                y_bot_seen = min(y_bot_seen, bot_val)
                if chart_type == "stacked_bar":
                    if yv < 0:
                        neg_bottoms[xi] += yv
                    else:
                        bottoms[xi] += yv
                if spec.get("show_values", False) and not horizontal:
                    num_fmt = (f"{yv:.3g}" if (0 < abs(yv) < 0.05) else (f"{yv:.2f}".rstrip("0").rstrip(".") or "0"))
                    val_str = num_fmt + (f"\n(n={nv})" if (nv and n_col) else "")
                    pending_val_labels.append((pos, yv, bot_val if yv < 0 else top_val, val_str))

        if has_neg_bar and has_pos_bar:
            if horizontal:
                ax.axvline(0.0, color="#1E293B", linewidth=0.95, zorder=2)
            else:
                ax.axhline(0.0, color="#1E293B", linewidth=0.95, zorder=2)

        y_span_est = max(1e-6, y_top_seen - y_bot_seen)
        if pending_val_labels:
            pad_lbl = max(y_span_est * 0.028, 0.08)
            val_lines_max = max(lbl.count("\n") + 1 for _, _, _, lbl in pending_val_labels)
            extra_lbl_h = y_span_est * (0.11 * val_lines_max)
            for pos, yv, tip_v, val_str in pending_val_labels:
                if yv < 0:
                    ax.text(pos, tip_v - pad_lbl, val_str, ha="center", va="top", fontsize=max(6.2, tick_pt - 0.6), color="#1E293B")
                    y_bot_seen = min(y_bot_seen, tip_v - pad_lbl - extra_lbl_h)
                else:
                    ax.text(pos, tip_v + pad_lbl, val_str, ha="center", va="bottom", fontsize=max(6.2, tick_pt - 0.6), color="#1E293B")
                    y_top_seen = max(y_top_seen, tip_v + pad_lbl + extra_lbl_h)
            cur_lo, cur_hi = ax.get_ylim()
            ax.set_ylim(min(cur_lo, y_bot_seen - y_span_est * 0.05), max(cur_hi, y_top_seen + y_span_est * 0.06))

        if horizontal:
            ax.set_yticks(x_pos)
            ax.set_yticklabels(x_cats, fontsize=tick_pt)
            ax.set_xlabel(spec.get("y_label") or y_col, fontsize=base_pt, fontweight="bold")
            ax.set_ylabel(spec.get("x_label") or x_col, fontsize=base_pt, fontweight="bold")
            ax.xaxis.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")
        else:
            ax.set_xticks(x_pos)
            rot = int(spec.get("x_rotation", 28 if (len(x_cats) >= 6 or any(len(c) > 14 for c in x_cats)) else 0))
            ax.set_xticklabels(x_cats, fontsize=tick_pt, rotation=rot, ha="right" if rot else "center")
            ax.set_xlabel(spec.get("x_label") or x_col, fontsize=base_pt, fontweight="bold")
            ax.set_ylabel(spec.get("y_label") or y_col, fontsize=base_pt, fontweight="bold")
            ax.yaxis.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")
            ax.set_axisbelow(True)

        # Significance brackets with automatic headroom (strictly above both error bars AND show_values labels!)
        sigs = spec.get("significance") or []
        if sigs and not horizontal:
            y_lo, y_hi = ax.get_ylim()
            base_h = max(y_hi, y_top_seen)
            step_h = max((y_hi - y_lo) * 0.10, 0.35)
            for si, sg in enumerate(sigs):
                x1_raw, x2_raw = sg.get("x1", 0), sg.get("x2", 1)
                x1_v = float(x_cats.index(x1_raw)) if isinstance(x1_raw, str) and x1_raw in x_cats else float(x1_raw)
                x2_v = float(x_cats.index(x2_raw)) if isinstance(x2_raw, str) and x2_raw in x_cats else float(x2_raw)
                yb = base_h + step_h * (0.42 + si * 0.95)
                h_leg = step_h * 0.22
                b_line = ax.plot([x1_v, x1_v, x2_v, x2_v], [yb - h_leg, yb, yb, yb - h_leg], color="#0F172A", linewidth=1.0)[0]
                b_line.set_gid(f"sig-bracket-{si + 1}")
                ax.text((x1_v + x2_v) / 2.0, yb + step_h * 0.08, str(sg.get("label", "*")), ha="center", va="bottom", fontsize=max(7.0, tick_pt), fontweight="bold", color="#0F172A")
            ax.set_ylim(y_lo, base_h + step_h * (len(sigs) + 0.95))

        if group_col and len(g_cats) > 1:
            if not horizontal and len(g_cats) <= 5:
                ax.legend(
                    frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt,
                    title=spec.get("legend_title") or group_col, title_fontsize=tick_pt,
                    loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=min(len(g_cats), 4),
                )
            else:
                ax.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt, title=spec.get("legend_title") or group_col, title_fontsize=tick_pt)

    elif chart_type == "line":
        g_cats = ordered_unique(group_col, spec.get("series_order")) if group_col else [spec.get("series_label") or y_col]
        for gi, gv in enumerate(g_cats):
            col = palette[gi % len(palette)]
            mk = markers[gi % len(markers)]
            ls = linestyles[gi % len(linestyles)]
            legend_alignment.append({"series": gv, "color": col, "marker": mk, "linestyle": ls})
            pts = []
            for ridx, r in enumerate(rows, start=1):
                if group_col and str(r.get(group_col, "")).strip() != gv:
                    continue
                xv = to_float(r.get(x_col))
                yv = to_float(r.get(y_col))
                if yv is None:
                    skipped_rows.append({"row_index": ridx, "reason": f"Non-numeric {y_col}"})
                    continue
                ev = to_float(r.get(err_col)) if err_col else None
                pts.append((ridx, xv if xv is not None else str(r.get(x_col, "")).strip(), yv, ev))
            if not pts:
                continue
            xs = [p[1] for p in pts]
            ys = [p[2] for p in pts]
            es = [p[3] for p in pts]
            line_obj = ax.plot(xs, ys, color=col, marker=mk, linestyle=ls, linewidth=lw_pt, markersize=5.2, label=gv)[0]
            line_obj.set_gid(sanitize_gid(f"series-{gv}"))
            if err_col and any(e is not None for e in es):
                y_is_log = str(spec.get("y_scale") or "linear").lower() == "log"
                if y_is_log:
                    lows = [min(e or 0.0, max(0.0, y_i * 0.82)) for y_i, e in zip(ys, es)]
                    highs = [e or 0.0 for e in es]
                    ax.errorbar(xs, ys, yerr=[lows, highs], fmt="none", ecolor=col, elinewidth=1.0, capsize=2.8, alpha=0.85)
                else:
                    ax.errorbar(xs, ys, yerr=[e or 0.0 for e in es], fmt="none", ecolor=col, elinewidth=1.0, capsize=2.8, alpha=0.85)
            for ridx, xv_i, yv_i, ev_i in pts:
                sc = ax.scatter([xv_i], [yv_i], color=col, marker=mk, s=22, zorder=4)
                gid = bind_element(f"pt-r{ridx}-{gv}", ridx, {"x_col": x_col, "y_col": y_col, "group": gv, "x": xv_i, "y": yv_i, "err": ev_i})
                sc.set_gid(gid)
        ax.set_xlabel(spec.get("x_label") or x_col, fontsize=base_pt, fontweight="bold")
        ax.set_ylabel(spec.get("y_label") or y_col, fontsize=base_pt, fontweight="bold")
        ax.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")
        if len(g_cats) > 1 or group_col:
            ax.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt)

    elif chart_type in {"scatter", "volcano", "dotplot"}:
        if chart_type == "volcano":
            fc_thr = float(spec.get("fc_threshold", 1.0))
            p_thr = float(spec.get("p_threshold", 0.05))
            neglog_thr = -math.log10(max(p_thr, 1e-300))
            is_raw_p = bool(spec.get("y_is_pvalue", False))
            ax.axvline(-fc_thr, color="#64748B", linestyle="--", linewidth=0.9)
            ax.axvline(fc_thr, color="#64748B", linestyle="--", linewidth=0.9)
            ax.axhline(neglog_thr, color="#64748B", linestyle="--", linewidth=0.9)
            cat_colors = {"Up": "#D55E00", "Down": "#0072B2", "NS": "#94A3B8"}
            for k, v in cat_colors.items():
                legend_alignment.append({"series": k, "color": v})
            seen_leg = set()
            volc_labels: List[Tuple[float, float, str]] = []
            for ridx, r in enumerate(rows, start=1):
                xv = to_float(r.get(x_col))
                yv_raw, p_censored = parse_pvalue(r.get(y_col)) if is_raw_p else (to_float(r.get(y_col)), False)
                if xv is None or yv_raw is None:
                    skipped_rows.append({"row_index": ridx, "reason": "Missing x/y"})
                    continue
                yv = (-math.log10(max(yv_raw, 1e-300))) if is_raw_p else yv_raw
                state = "Up" if (xv >= fc_thr and yv >= neglog_thr) else ("Down" if (xv <= -fc_thr and yv >= neglog_thr) else "NS")
                lbl_l = state if state not in seen_leg else "_nolegend_"
                seen_leg.add(state)
                sc = ax.scatter([xv], [yv], color=cat_colors[state], s=26 if state != "NS" else 16, alpha=0.88, edgecolors="#FFFFFF", linewidths=0.35, label=lbl_l)
                gid = bind_element(
                    f"volcano-r{ridx}", ridx,
                    {"x_col": x_col, "y_col": y_col, "x": xv, "y": yv, "raw_y": r.get(y_col), "p_censored": p_censored, "state": state, "label": r.get(label_col) if label_col else None},
                )
                sc.set_gid(gid)
                if label_col and state != "NS" and r.get(label_col):
                    volc_labels.append((xv, yv, str(r[label_col])))
            if volc_labels:
                place_non_overlapping_labels(ax, volc_labels, max(6.2, tick_pt - 0.8))
            ax.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt, loc="best")
        elif chart_type == "dotplot":
            from matplotlib.colors import Normalize, TwoSlopeNorm  # type: ignore

            x_cats = ordered_unique(x_col, spec.get("category_order"))
            y_cats = ordered_unique(y_col)
            s_vals = [to_float(r.get(size_col)) for r in rows] if size_col else []
            s_nonnull = [v for v in s_vals if v is not None]
            s_min = min(s_nonnull, default=0.0)
            s_max = max(s_nonnull, default=1.0) or 1.0
            c_vals = [to_float(r.get(color_col)) for r in rows] if color_col else []
            c_min = min((v for v in c_vals if v is not None), default=0.0)
            c_max = max((v for v in c_vals if v is not None), default=1.0)
            cmap_name = str(spec.get("cmap") or ("RdBu_r" if c_min < 0 < c_max else "viridis"))
            cmap = plt.get_cmap(cmap_name)
            div_cmaps = {"rdbu", "rdbu_r", "coolwarm", "coolwarm_r", "bwr", "bwr_r", "seismic", "seismic_r", "piyg", "piyg_r", "prgn", "prgn_r", "brbg", "brbg_r", "puor", "puor_r"}
            c_norm = TwoSlopeNorm(vmin=c_min, vcenter=0.0, vmax=c_max) if (cmap_name.lower() in div_cmaps and c_min < 0 < c_max) else Normalize(vmin=c_min, vmax=c_max if c_max > c_min else c_min + 1.0)
            mappable = None
            for ridx, r in enumerate(rows, start=1):
                xs, ys = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip()
                if xs not in x_cats or ys not in y_cats:
                    continue
                sv = to_float(r.get(size_col)) if size_col else 1.0
                cv = to_float(r.get(color_col)) if color_col else 0.5
                if sv is None or cv is None:
                    skipped_rows.append({"row_index": ridx, "reason": "Non-numeric size/color"})
                    continue
                sz = 32.0 + 180.0 * (sv / s_max)
                sc = ax.scatter([x_cats.index(xs)], [y_cats.index(ys)], s=[sz], c=[cv], cmap=cmap, norm=c_norm, edgecolors="#1E293B", linewidths=0.65, zorder=3)
                mappable = sc
                gid = bind_element(f"dot-r{ridx}", ridx, {"x": xs, "y": ys, "size": sv, "color": cv})
                sc.set_gid(gid)
            ax.set_xlim(-0.55, len(x_cats) - 0.45)
            ax.set_ylim(-0.55, len(y_cats) - 0.45)
            ax.set_xticks(range(len(x_cats)))
            ax.set_xticklabels(x_cats, fontsize=tick_pt, rotation=24 if len(x_cats) > 5 else 0)
            ax.set_yticks(range(len(y_cats)))
            ax.set_yticklabels(y_cats, fontsize=tick_pt)
            if size_col and s_nonnull:
                ref_vals = sorted({round(s_min, 2), round((s_min + s_max) / 2.0, 2), round(s_max, 2)})
                handles = [
                    ax.scatter([], [], s=32.0 + 180.0 * (rv / s_max), color="#94A3B8", edgecolors="#1E293B", linewidths=0.6, label=f"{rv:g}")
                    for rv in ref_vals
                ]
                ax.legend(handles=handles, title=spec.get("size_label") or size_col, loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=len(handles), frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=max(6.2, tick_pt - 0.6), title_fontsize=max(6.5, tick_pt - 0.4), handletextpad=0.4, columnspacing=1.0)
            if mappable is not None and color_col:
                cb = fig.colorbar(mappable, ax=ax, pad=0.02)
                if cb.solids is not None:
                    cb.solids.set_rasterized(False)
                cb.set_label(spec.get("color_label") or color_col, fontsize=tick_pt)
        else:
            g_cats = ordered_unique(group_col, spec.get("series_order")) if group_col else [spec.get("series_label") or y_col]
            x_is_cat = not any(to_float(r.get(x_col)) is not None for r in rows)
            x_cat_list = ordered_unique(x_col, spec.get("category_order")) if x_is_cat else []
            sc_labels: List[Tuple[float, float, str]] = []
            for gi, gv in enumerate(g_cats):
                col = palette[gi % len(palette)]
                mk = markers[gi % len(markers)]
                legend_alignment.append({"series": gv, "color": col, "marker": mk})
                first = True
                for ridx, r in enumerate(rows, start=1):
                    if group_col and str(r.get(group_col, "")).strip() != gv:
                        continue
                    yv = to_float(r.get(y_col))
                    if x_is_cat:
                        xs_raw = str(r.get(x_col, "")).strip()
                        xv = float(x_cat_list.index(xs_raw)) if xs_raw in x_cat_list else None
                    else:
                        xv = to_float(r.get(x_col))
                    if xv is None or yv is None:
                        skipped_rows.append({"row_index": ridx, "reason": "Non-numeric x/y"})
                        continue
                    sc = ax.scatter([xv], [yv], color=col, marker=mk, s=36, alpha=0.88, edgecolors="#1E293B", linewidths=0.45, label=gv if first else "_nolegend_")
                    first = False
                    gid = bind_element(f"pt-r{ridx}-{gv}", ridx, {"x_col": x_col, "y_col": y_col, "group": gv, "x": r.get(x_col) if x_is_cat else xv, "y": yv})
                    sc.set_gid(gid)
                    if label_col and r.get(label_col):
                        sc_labels.append((xv, yv, str(r[label_col])))
            if x_is_cat and x_cat_list:
                ax.set_xticks(range(len(x_cat_list)))
                ax.set_xticklabels(x_cat_list, fontsize=tick_pt, rotation=24 if len(x_cat_list) > 5 else 0)
            if sc_labels:
                place_non_overlapping_labels(ax, sc_labels, max(6.2, tick_pt - 0.8))
            if len(g_cats) > 1 or group_col:
                ax.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt)
        ax.set_xlabel(spec.get("x_label") or x_col, fontsize=base_pt, fontweight="bold")
        ax.set_ylabel(spec.get("y_label") or y_col, fontsize=base_pt, fontweight="bold")
        ax.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")

    elif chart_type in {"box", "violin"}:
        x_cats = ordered_unique(x_col, spec.get("category_order"))
        grouped_vals: List[List[float]] = []
        grouped_rows: List[List[Tuple[int, float]]] = []
        for xc in x_cats:
            vals, rlist = [], []
            for ridx, r in enumerate(rows, start=1):
                if str(r.get(x_col, "")).strip() == xc:
                    fv = to_float(r.get(y_col))
                    if fv is not None:
                        vals.append(fv)
                        rlist.append((ridx, fv))
                    else:
                        skipped_rows.append({"row_index": ridx, "reason": f"Non-numeric {y_col}"})
            grouped_vals.append(vals)
            grouped_rows.append(rlist)

        positions = list(range(1, len(x_cats) + 1))
        if chart_type == "box":
            bp = ax.boxplot(grouped_vals, positions=positions, patch_artist=True, widths=0.55, medianprops={"color": "#0F172A", "linewidth": 1.6})
            for bi, patch in enumerate(bp["boxes"]):
                col = palette[bi % len(palette)]
                patch.set_facecolor(col)
                patch.set_alpha(0.75)
                patch.set_edgecolor("#1E293B")
                patch.set_gid(sanitize_gid(f"box-{x_cats[bi]}"))
                legend_alignment.append({"series": x_cats[bi], "color": col})
        else:
            vp = ax.violinplot(grouped_vals, positions=positions, showmeans=True, showmedians=True)
            for bi, body in enumerate(vp["bodies"]):
                col = palette[bi % len(palette)]
                body.set_facecolor(col)
                body.set_alpha(0.72)
                body.set_edgecolor("#1E293B")
                body.set_gid(sanitize_gid(f"violin-{x_cats[bi]}"))
                legend_alignment.append({"series": x_cats[bi], "color": col})

        # Overlay jittered source points with exact per-row GIDs
        rng = np.random.default_rng(42)
        for bi, rlist in enumerate(grouped_rows):
            for ridx, fv in rlist:
                jx = positions[bi] + float(rng.uniform(-0.12, 0.12))
                sc = ax.scatter([jx], [fv], color="#0F172A", s=16, alpha=0.72, zorder=4)
                gid = bind_element(f"obs-r{ridx}-{x_cats[bi]}", ridx, {"x_col": x_col, "y_col": y_col, "x": x_cats[bi], "y": fv})
                sc.set_gid(gid)
        ax.set_xticks(positions)
        ax.set_xticklabels(x_cats, fontsize=tick_pt)
        ax.set_xlabel(spec.get("x_label") or x_col, fontsize=base_pt, fontweight="bold")
        ax.set_ylabel(spec.get("y_label") or y_col, fontsize=base_pt, fontweight="bold")
        ax.yaxis.grid(True, linestyle="--", alpha=0.35, color="#94A3B8")

    elif chart_type == "heatmap":
        if row_col:
            r_labels = [str(r.get(row_col, "")).strip() for r in rows]
            c_labels = list(spec.get("value_cols") or [c for c in columns if c != row_col])
            mat = np.full((len(r_labels), len(c_labels)), np.nan, dtype=float)
            row_idx_grid: Dict[Tuple[int, int], int] = {}
            for ri, r in enumerate(rows):
                for ci, cn in enumerate(c_labels):
                    fv = to_float(r.get(cn))
                    if fv is not None:
                        mat[ri, ci] = fv
                        row_idx_grid[(ri, ci)] = ri + 1
                    else:
                        skipped_rows.append({"row_index": ri + 1, "column": cn, "reason": "Non-numeric"})
        else:
            c_labels = ordered_unique(x_col, spec.get("category_order"))
            r_labels = ordered_unique(y_col)
            vcol = val_col or y_col
            mat = np.full((len(r_labels), len(c_labels)), np.nan, dtype=float)
            row_idx_grid = {}
            for ridx, r in enumerate(rows, start=1):
                cx, ry = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip()
                fv = to_float(r.get(vcol))
                if cx in c_labels and ry in r_labels and fv is not None:
                    ri, ci = r_labels.index(ry), c_labels.index(cx)
                    mat[ri, ci] = fv
                    row_idx_grid[(ri, ci)] = ridx
                else:
                    skipped_rows.append({"row_index": ridx, "reason": "Missing/non-numeric heatmap cell"})

        from matplotlib.cm import ScalarMappable  # type: ignore
        from matplotlib.colors import Normalize, TwoSlopeNorm  # type: ignore
        from matplotlib.patches import Rectangle  # type: ignore

        vmin, vmax = float(np.nanmin(mat)), float(np.nanmax(mat))
        if abs(vmax - vmin) < 1e-12:
            vmax = vmin + 1.0
        diverging_cmaps = {"rdbu", "rdbu_r", "coolwarm", "coolwarm_r", "bwr", "bwr_r", "seismic", "seismic_r", "piyg", "piyg_r", "prgn", "prgn_r", "brbg", "brbg_r", "puor", "puor_r", "rdylbu", "rdylbu_r"}
        cmap_name = str(spec.get("cmap") or ("RdBu_r" if vmin < 0 < vmax else "viridis"))
        cmap = plt.get_cmap(cmap_name)
        vcenter = spec.get("vcenter", 0.0 if (cmap_name.lower() in diverging_cmaps and vmin < 0 < vmax) else None)
        if vcenter is not None and vmin < float(vcenter) < vmax:
            norm = TwoSlopeNorm(vmin=vmin, vcenter=float(vcenter), vmax=vmax)
        else:
            norm = Normalize(vmin=vmin, vmax=vmax)

        # Pure vector heatmap cells (zero embedded raster <image>, every cell individually selectable & GID-tagged!)
        n_rows_m, n_cols_m = len(r_labels), len(c_labels)
        for ri in range(n_rows_m):
            for ci in range(n_cols_m):
                val = mat[ri, ci]
                if not math.isnan(val):
                    ridx = row_idx_grid.get((ri, ci), ri + 1)
                    rgba = cmap(norm(val))
                    rect = Rectangle((ci - 0.5, ri - 0.5), 1.0, 1.0, facecolor=rgba, edgecolor="#FFFFFF", linewidth=0.8)
                    gid = bind_element(f"cell-r{ridx}-c{ci + 1}", ridx, {"row_label": r_labels[ri], "col_label": c_labels[ci], "value": float(val)})
                    rect.set_gid(gid)
                    ax.add_patch(rect)
                    # Luminance-aware text contrast inside each vector cell
                    luma_cell = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
                    txt_col = "#FFFFFF" if luma_cell < 0.52 else "#0F172A"
                    ax.text(ci, ri, f"{val:.2f}".rstrip("0").rstrip("."), ha="center", va="center", fontsize=max(6.2, tick_pt - 0.5), color=txt_col, fontweight="bold")
                else:
                    # Explicitly hatch NA cells so missing values are never confused with zero!
                    na_rect = Rectangle((ci - 0.5, ri - 0.5), 1.0, 1.0, facecolor="#E2E8F0", edgecolor="#94A3B8", linewidth=0.8, hatch="///")
                    ax.add_patch(na_rect)
                    ax.text(ci, ri, "NA", ha="center", va="center", fontsize=max(6.0, tick_pt - 0.8), color="#475569", style="italic")
        ax.set_xlim(-0.5, n_cols_m - 0.5)
        ax.set_ylim(n_rows_m - 0.5, -0.5)
        sm = ScalarMappable(norm=norm, cmap=cmap)
        sm.set_array([])
        cb = fig.colorbar(sm, ax=ax, pad=0.02)
        if cb.solids is not None:
            cb.solids.set_rasterized(False)
        cb.ax.set_gid("colorbar-axis")
        cb.set_label(spec.get("cbar_label") or spec.get("y_label") or val_col or "Value", fontsize=tick_pt, fontweight="bold")
        ax.set_xticks(range(n_cols_m))
        ax.set_xticklabels(c_labels, fontsize=tick_pt, rotation=24 if n_cols_m > 5 else 0)
        ax.set_yticks(range(n_rows_m))
        ax.set_yticklabels(r_labels, fontsize=tick_pt)
        ax.set_xlabel(spec.get("x_label") or ("" if row_col else x_col), fontsize=base_pt, fontweight="bold")
        ax.set_ylabel(spec.get("y_label") or (row_col or y_col), fontsize=base_pt, fontweight="bold")
    elif chart_type in {"pie", "donut"}:
        if not x_col or not y_col:
            raise KeyError(f"{chart_type} requires x_col and y_col. Available: {columns}")
        labels_p, vals_p, ridxs_p = [], [], []
        for ridx, r in enumerate(rows, start=1):
            xv = str(r.get(x_col, "")).strip()
            yv = to_float(r.get(y_col))
            if not xv or yv is None or yv < 0:
                skipped_rows.append({"row_index": ridx, "reason": f"Missing/negative {y_col}"})
                continue
            labels_p.append(xv)
            vals_p.append(yv)
            ridxs_p.append(ridx)
        pie_pal = palette if (spec.get("colors") or spec.get("palette")) else list(pal_dict.get("grayscale_safe") or ["#0F172A", "#0072B2", "#E69F00", "#009E73", "#CC79A7", "#94A3B8"])
        cols_p = [pie_pal[i % len(pie_pal)] for i in range(len(labels_p))]
        w_props = {"edgecolor": "#FFFFFF", "linewidth": 1.4}
        if chart_type == "donut":
            w_props["width"] = 0.45
        wedges, _, autotexts = ax.pie(
            vals_p, colors=cols_p, autopct="%1.1f%%", startangle=90,
            pctdistance=0.76 if chart_type == "donut" else 0.64,
            wedgeprops=w_props, textprops={"fontsize": max(6.8, tick_pt), "fontweight": "bold"},
        )
        for i, w in enumerate(wedges):
            gid = bind_element(f"wedge-r{ridxs_p[i]}-{labels_p[i]}", ridxs_p[i], {"x_col": x_col, "y_col": y_col, "label": labels_p[i], "value": vals_p[i]})
            w.set_gid(gid)
            legend_alignment.append({"series": labels_p[i], "color": cols_p[i], "value": vals_p[i]})
            hx = cols_p[i].lstrip("#")
            if len(hx) == 6:
                lum = 0.299 * int(hx[0:2], 16) + 0.587 * int(hx[2:4], 16) + 0.114 * int(hx[4:6], 16)
                autotexts[i].set_color("#0F172A" if lum > 145 else "#FFFFFF")
            else:
                autotexts[i].set_color("#FFFFFF")
        ax.legend(wedges, [f"{l} ({v:g})" for l, v in zip(labels_p, vals_p)], title=spec.get("legend_title") or x_col, loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1", fontsize=tick_pt, title_fontsize=tick_pt)
        ax.set_aspect("equal")

    else:
        raise ValueError(f"Unsupported chart_type: {chart_type}")

    # Axis scales & styling
    if chart_type not in {"heatmap", "pie", "donut"}:
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        if spec.get("y_scale") and str(spec["y_scale"]).lower() != "linear":
            ax.set_yscale(str(spec["y_scale"]).lower())
        if spec.get("x_scale") and str(spec["x_scale"]).lower() != "linear":
            ax.set_xscale(str(spec["x_scale"]).lower())
        if spec.get("y_lim") and len(spec["y_lim"]) == 2:
            ax.set_ylim(spec["y_lim"][0], spec["y_lim"][1])

    # Titles, panel label & scientific footnote (constrained_layout-safe!)
    if spec.get("title"):
        has_top_leg = (
            (chart_type in {"bar", "grouped_bar", "stacked_bar"} and not bool(spec.get("horizontal", False)) and bool(group_col))
            or (chart_type == "dotplot" and bool(size_col))
        )
        if has_top_leg:
            fig.suptitle(str(spec["title"]), fontsize=title_pt, fontweight="bold", color="#0F172A")
        else:
            ax.set_title(str(spec["title"]), fontsize=title_pt, fontweight="bold", pad=10, color="#0F172A")
    if spec.get("panel_label"):
        pl_el = fig.text(0.01, 0.985, str(spec["panel_label"]), fontsize=title_pt + 2.5, fontweight="bold", ha="left", va="top", color="#0F172A")
        pl_el.set_gid("figure-panel-label")

    foot_parts: List[str] = []
    if spec.get("subtitle"):
        foot_parts.append(str(spec["subtitle"]))
    if err_col and spec.get("error_bar_type"):
        foot_parts.append(f"Error bars: mean ± {spec['error_bar_type']}")
    elif auto_sd_used:
        foot_parts.append("Error bars: mean ± SD (aggregated from replicate rows)")
    if spec.get("sample_size"):
        foot_parts.append(str(spec["sample_size"]))
    if spec.get("footnote"):
        foot_parts.append(str(spec["footnote"]))
    if foot_parts:
        fig.supxlabel(" | ".join(foot_parts), fontsize=max(6.2, tick_pt - 0.8), style="italic", color="#475569")

    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    svg_out = out_prefix.with_suffix(".svg")
    pdf_out = out_prefix.with_suffix(".pdf")
    png_out = out_prefix.with_suffix(".png")

    fig.savefig(str(svg_out), format="svg", transparent=transparent)
    fig.savefig(str(pdf_out), format="pdf", transparent=transparent)
    fig.savefig(str(png_out), format="png", dpi=args.dpi, transparent=transparent)
    plt.close(fig)

    prov_meta = {
        "schema_version": "1.1.0",
        "chart_type": chart_type,
        "journal_preset": preset_name,
        "source_file": data_path.name,
        "source_sha256": src_sha,
        "mapped_elements": len(svg_to_data),
        "skipped_rows": len(skipped_rows),
    }
    inject_svg_metadata(svg_out, prov_meta)

    mapping_doc = {
        "schema_version": "1.1.0",
        "source_file": str(data_path),
        "source_sha256": src_sha,
        "chart_type": chart_type,
        "journal_preset": preset_name,
        "dimensions_mm": {"width_mm": width_mm, "height_mm": height_mm},
        "repro_command": f"python3 scripts/render_data_chart.py --data {data_path.name} --chart-spec {Path(args.chart_spec).name} --out-prefix {out_prefix.name} --out-mapping {Path(args.out_mapping).name} --dpi {args.dpi}",
        "columns": columns,
        "row_count": len(rows),
        "mapped_element_count": len(svg_to_data),
        "skipped_rows": skipped_rows,
        "legend_series_alignment": legend_alignment,
        "svg_to_data": svg_to_data,
        "data_to_svg": data_to_svg,
        "outputs": {"svg": str(svg_out), "pdf": str(pdf_out), "png": str(png_out)},
    }
    mp = Path(args.out_mapping)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(mapping_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({"status": "ok", "svg": str(svg_out), "pdf": str(pdf_out), "png": str(png_out), "mapped_elements": len(svg_to_data), "skipped_rows": len(skipped_rows)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
