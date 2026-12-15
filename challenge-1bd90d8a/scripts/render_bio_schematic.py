#!/usr/bin/env python3
"""Layered Graphical Abstract SVG 1.1 Compiler (zero-dependency pure Python stdlib).

Compiles a source-bound ga_spec.json into a clean 9-layer editable vector SVG 1.1:
  1. layer-background      : Clean white canvas
  2. layer-panels          : Narrative panels (Problem->Method->Results->Conclusion) or
                             biological/spatial compartments + stage progression chevrons
  3. layer-edges           : Causal/biological/feedback paths + explicit geometric markers
  4. layer-nodes           : Entity-typed glyphs (molecule, protein, receptor, gene, cell,
                             material, device, sample, KPI metric card, etc.)
  5. layer-data-visuals    : Source-bound embedded horizontal bar charts w/ value & error bars
  6. layer-edge-labels     : Unobstructed edge label pills rendered above nodes
  7. layer-insets          : Local zoom detail callouts + optional calibrated scale bar
  8. layer-annotations     : Caption-level conditions, scope caveats & notes
  9. layer-legend / titles : Colorblind/grayscale-safe legend + headline + panel label

Layout modes supported natively:
  - four_stage  : Horizontal 4-panel Problem -> Method -> Results -> Conclusion narrative
  - three_stage : Horizontal 3-panel Input/Problem -> Mechanism -> Outcome strip (ACS/Elsevier)
  - compartment : Vertical stacked biological/spatial zones (extracellular->membrane->cytoplasm->nucleus)
  - grid / free : Custom multi-column grid or explicit (x, y) coordinates
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape


DEFAULT_FONT_STACK = "Arial, Helvetica, 'Liberation Sans', 'DejaVu Sans', sans-serif"
OKABE_ITO = ["#0072B2", "#009E73", "#D55E00", "#E69F00", "#6D28D9", "#56B4E9", "#334155"]


def escape(val: Any) -> str:
    return _xml_escape(str(val), {'"': "&quot;", "'": "&apos;"})


def sanitize_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw).strip())
    return cleaned if cleaned and cleaned[0].isalpha() else f"el_{cleaned}"


def has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" for ch in text)


def discover_cjk_font() -> Optional[str]:
    if not shutil.which("fc-list"):
        return None
    try:
        proc = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=6, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            fams = [ln.split(",")[0].strip() for ln in proc.stdout.splitlines() if ln.strip()]
            for pref in ("Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", "Source Han Sans SC", "Droid Sans Fallback"):
                if pref in fams:
                    return pref
            return fams[0]
    except Exception:
        pass
    return None


def estimate_text_width(text: str, font_size: float) -> float:
    w = 0.0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            w += font_size * 1.02
        elif ch in "MW@#%&":
            w += font_size * 0.80
        elif ch in "ijlI1.,;:'|!()[] ":
            w += font_size * 0.34
        else:
            w += font_size * 0.58
    return w


def wrap_text(text: str, max_width: float, font_size: float) -> List[str]:
    text = str(text or "").strip()
    if not text:
        return []
    lines: List[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        if has_cjk(para) and " " not in para:
            cur = ""
            for ch in para:
                if cur and estimate_text_width(cur + ch, font_size) > max_width:
                    lines.append(cur)
                    cur = ch
                else:
                    cur += ch
            if cur:
                lines.append(cur)
        else:
            words = para.split(" ")
            cur = ""
            for w in words:
                cand = f"{cur} {w}".strip() if cur else w
                if cur and estimate_text_width(cand, font_size) > max_width:
                    lines.append(cur)
                    cur = w
                else:
                    cur = cand
            if cur:
                lines.append(cur)
    return lines


def load_presets() -> Dict[str, Any]:
    refs_dir = Path(__file__).resolve().parent.parent / "references"
    for fn in ("chart_presets.json", "ga_presets.json"):
        p = refs_dir / fn
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


def boxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 2.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw + pad <= bx or bx + bw + pad <= ax or ay + ah + pad <= by or by + bh + pad <= ay)


def detect_overlaps(node_boxes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = list(node_boxes.items())
    out = []
    for i in range(len(items)):
        id1, b1 = items[i]
        r1 = (b1["x"], b1["y"], b1["w"], b1["h"])
        for j in range(i + 1, len(items)):
            id2, b2 = items[j]
            r2 = (b2["x"], b2["y"], b2["w"], b2["h"])
            if boxes_overlap(r1, r2, pad=0.0):
                out.append({"a": id1, "b": id2})
    return out


def render_explicit_marker(marker_type: str, tip_x: float, tip_y: float, dx: float, dy: float, color: str, mid: str) -> str:
    mag = math.hypot(dx, dy) or 1.0
    ux, uy = dx / mag, dy / mag
    px, py = -uy, ux
    if marker_type == "arrow":
        bx, by = tip_x - ux * 10.0, tip_y - uy * 10.0
        p1 = f"{round(tip_x, 1)},{round(tip_y, 1)}"
        p2 = f"{round(bx + px * 4.4, 1)},{round(by + py * 4.4, 1)}"
        p3 = f"{round(bx - px * 4.4, 1)},{round(by - py * 4.4, 1)}"
        return f'<polygon id="{mid}" points="{p1} {p2} {p3}" fill="{escape(color)}"/>'
    if marker_type == "open_arrow":
        bx, by = tip_x - ux * 10.0, tip_y - uy * 10.0
        p1 = f"{round(tip_x, 1)},{round(tip_y, 1)}"
        p2 = f"{round(bx + px * 4.4, 1)},{round(by + py * 4.4, 1)}"
        p3 = f"{round(bx - px * 4.4, 1)},{round(by - py * 4.4, 1)}"
        return f'<polygon id="{mid}" points="{p1} {p2} {p3}" fill="#FFFFFF" stroke="{escape(color)}" stroke-width="1.5"/>'
    if marker_type == "tbar":
        x1, y1 = round(tip_x + px * 7.2, 1), round(tip_y + py * 7.2, 1)
        x2, y2 = round(tip_x - px * 7.2, 1), round(tip_y - py * 7.2, 1)
        return f'<line id="{mid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{escape(color)}" stroke-width="2.6" stroke-linecap="round"/>'
    if marker_type == "circle":
        cx, cy = round(tip_x - ux * 3.5, 1), round(tip_y - uy * 3.5, 1)
        return f'<circle id="{mid}" cx="{cx}" cy="{cy}" r="4.0" fill="{escape(color)}"/>'
    return ""


def render_entity_shape(shape: str, x: float, y: float, w: float, h: float, fill: str, stroke: str, sw: float) -> str:
    if shape == "pill":
        r = round(h / 2.0, 1)
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" ry="{r}" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
    if shape == "ellipse":
        cx, cy = round(x + w / 2.0, 1), round(y + h / 2.0, 1)
        return f'<ellipse cx="{cx}" cy="{cy}" rx="{round(w / 2.0, 1)}" ry="{round(h / 2.0, 1)}" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
    if shape == "hexagon":
        cut = min(14.0, w * 0.14)
        pts = [
            (x + cut, y), (x + w - cut, y), (x + w, y + h / 2.0),
            (x + w - cut, y + h), (x + cut, y + h), (x, y + h / 2.0),
        ]
        pstr = " ".join(f"{round(px, 1)},{round(py, 1)}" for px, py in pts)
        return f'<polygon points="{pstr}" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
    if shape == "double_rect":
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" ry="7" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
            f'<rect x="{round(x + 3.5, 1)}" y="{round(y + 3.5, 1)}" width="{round(w - 7.0, 1)}" height="{round(h - 7.0, 1)}" '
            f'rx="4.5" ry="4.5" fill="none" stroke="{escape(stroke)}" stroke-width="0.9" stroke-opacity="0.7"/>'
        )
    if shape == "kpi_card":
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" ry="8" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
            f'<rect x="{x}" y="{y}" width="6" height="{h}" rx="3" ry="3" fill="{escape(stroke)}" stroke="none"/>'
        )
    if shape == "cylinder":
        ry = 6.5
        cx = round(x + w / 2.0, 1)
        return (
            f'<path d="M {x} {round(y + ry, 1)} L {x} {round(y + h - ry, 1)} '
            f'A {round(w/2, 1)} {ry} 0 0 0 {round(x + w, 1)} {round(y + h - ry, 1)} '
            f'L {round(x + w, 1)} {round(y + ry, 1)} Z" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
            f'<ellipse cx="{cx}" cy="{round(y + ry, 1)}" rx="{round(w/2, 1)}" ry="{ry}" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
        )
    if shape == "receptor":
        # Transmembrane Y-cup notch at top
        cx = x + w / 2.0
        d = (
            f"M {x + 8} {y} L {round(cx - 10, 1)} {y} L {round(cx, 1)} {round(y + 8, 1)} "
            f"L {round(cx + 10, 1)} {y} L {round(x + w - 8, 1)} {y} "
            f"Q {round(x + w, 1)} {y} {round(x + w, 1)} {round(y + 8, 1)} "
            f"L {round(x + w, 1)} {round(y + h - 8, 1)} Q {round(x + w, 1)} {round(y + h, 1)} {round(x + w - 8, 1)} {round(y + h, 1)} "
            f"L {round(x + 8, 1)} {round(y + h, 1)} Q {x} {round(y + h, 1)} {x} {round(y + h - 8, 1)} "
            f"L {x} {round(y + 8, 1)} Q {x} {y} {round(x + 8, 1)} {y} Z"
        )
        return f'<path d="{d}" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
    if shape == "gene":
        px0, py0 = round(x + 10, 1), round(y + 2, 1)
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" ry="4" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'
            f'<path d="M {px0} {py0} L {px0} {round(y - 7, 1)} L {round(px0 + 18, 1)} {round(y - 7, 1)}" fill="none" stroke="{escape(stroke)}" stroke-width="1.6"/>'
            f'<polygon points="{round(px0 + 21, 1)},{round(y - 7, 1)} {round(px0 + 15, 1)},{round(y - 10, 1)} {round(px0 + 15, 1)},{round(y - 4, 1)}" fill="{escape(stroke)}"/>'
        )
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" ry="8" fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="{sw}"/>'


def measure_node(node: Dict[str, Any], font_size: float, sub_font_size: float, target_w: float) -> Tuple[float, float, List[str], List[str]]:
    lbl = str(node.get("label") or node.get("id") or "")
    sub = str(node.get("sublabel") or "")
    w = float(node.get("width") or target_w)
    inner_w = max(84.0, w - 20.0)
    ll = wrap_text(lbl, inner_w, font_size) or [lbl]
    sl = wrap_text(sub, inner_w, sub_font_size) if sub else []
    lh = font_size * 1.30
    sh = sub_font_size * 1.25
    h = float(node.get("height") or max(44.0, 16.0 + len(ll) * lh + (len(sl) * sh + 4.0 if sl else 0.0)))
    if str(node.get("entity_type") or "").lower() == "cylinder":
        h = max(h, 54.0)
    return round(w, 1), round(h, 1), ll, sl


def measure_bar_group_height(bg: Dict[str, Any]) -> float:
    items = bg.get("items") or []
    title_h = 20.0 if bg.get("title") else 6.0
    return round(title_h + len(items) * 26.0 + 16.0, 1)


def compute_layout(spec: Dict[str, Any], font_size: float, sub_font_size: float) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, float]]:
    layout_cfg = spec.get("layout") or {}
    mode = str(layout_cfg.get("mode") or "four_stage").lower()
    h_gap = float(layout_cfg.get("h_gap", 36.0))
    v_gap = float(layout_cfg.get("v_gap", 28.0))
    margin_x = 34.0
    top_y = 74.0 if spec.get("subtitle") else (54.0 if spec.get("title") else 28.0)

    panels = spec.get("panels") or spec.get("stages") or spec.get("compartments") or []
    nodes = spec.get("nodes") or spec.get("entities") or []
    bars = spec.get("embedded_bars") or []

    panel_boxes: Dict[str, Dict[str, Any]] = {}
    node_boxes: Dict[str, Dict[str, Any]] = {}
    bar_boxes: Dict[str, Dict[str, Any]] = {}

    bars_by_panel: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for idx, bg in enumerate(bars):
        bg_copy = dict(bg)
        bg_copy["_id"] = bg.get("id") or f"bars_{idx + 1}"
        bars_by_panel[str(bg.get("panel") or "_unassigned")].append(bg_copy)

    if mode in {"four_stage", "three_stage"} and panels:
        n_panels = len(panels)
        col_w = float(layout_cfg.get("panel_width", 220.0 if n_panels <= 3 else 196.0))
        pad_x = 14.0
        header_h = 34.0
        takeaway_h = 30.0
        node_target_w = col_w - 2 * pad_x

        by_panel: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for n in nodes:
            pid = str(n.get("panel") or n.get("stage") or panels[0]["id"])
            by_panel[pid].append(n)

        # Pass 1: measure height of each panel column
        col_heights: Dict[str, float] = {}
        measured_nodes: Dict[str, List[Tuple[Dict[str, Any], float, float, List[str], List[str]]]] = {}
        for p in panels:
            pid = p["id"]
            pnodes = sorted(by_panel.get(pid, []), key=lambda x: (x.get("rank", 999), x.get("id", "")))
            y_cur = header_h + 14.0
            mlist = []
            for n in pnodes:
                nw, nh, ll, sl = measure_node(n, font_size, sub_font_size, node_target_w)
                mlist.append((n, nw, nh, ll, sl))
                y_cur += nh + v_gap
            for bg in bars_by_panel.get(pid, []):
                y_cur += measure_bar_group_height(bg) + 12.0
            if not pnodes and not bars_by_panel.get(pid):
                y_cur += 60.0
            if p.get("takeaway"):
                y_cur += takeaway_h + 8.0
            else:
                y_cur += 6.0
            col_heights[pid] = round(max(190.0, y_cur), 1)
            measured_nodes[pid] = mlist

        uniform_h = max(col_heights.values()) if col_heights else 220.0
        x_cur = margin_x
        for p in panels:
            pid = p["id"]
            px, py = round(x_cur, 1), round(top_y, 1)
            panel_boxes[pid] = {"x": px, "y": py, "w": col_w, "h": uniform_h, "panel": p}
            y_in = py + header_h + 14.0
            for n, nw, nh, ll, sl in measured_nodes[pid]:
                nx = round(px + (col_w - nw) / 2.0, 1)
                node_boxes[n["id"]] = {"x": nx, "y": round(y_in, 1), "w": nw, "h": nh, "label_lines": ll, "sub_lines": sl, "node": n}
                y_in += nh + v_gap
            for bg in bars_by_panel.get(pid, []):
                bh = measure_bar_group_height(bg)
                bar_boxes[bg["_id"]] = {"x": round(px + pad_x, 1), "y": round(y_in, 1), "w": round(col_w - 2 * pad_x, 1), "h": bh, "bar_group": bg}
                y_in += bh + 12.0
            x_cur += col_w + h_gap

    elif mode == "compartment" and panels:
        # Stacked horizontal biological/spatial compartments
        by_panel: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for n in nodes:
            pid = str(n.get("panel") or n.get("compartment") or panels[0]["id"])
            by_panel[pid].append(n)

        node_w_default = float(layout_cfg.get("node_width", 160.0))
        inner_h_gap = float(layout_cfg.get("inner_h_gap", 96.0))
        comp_gap = float(layout_cfg.get("panel_gap", 22.0))

        # Compute max row width across all compartments
        max_row_w = 800.0
        measured_by_p: Dict[str, List[Tuple[Dict[str, Any], float, float, List[str], List[str]]]] = {}
        for p in panels:
            pid = p["id"]
            pnodes = sorted(by_panel.get(pid, []), key=lambda x: (x.get("rank", 999), x.get("id", "")))
            mlist = [(n, *measure_node(n, font_size, sub_font_size, node_w_default)) for n in pnodes]
            measured_by_p[pid] = mlist
            row_w = sum(m[1] for m in mlist) + max(0, len(mlist) - 1) * inner_h_gap + 56.0
            if bars_by_panel.get(pid):
                row_w = max(row_w, 460.0)
            max_row_w = max(max_row_w, row_w)

        y_cur = top_y
        for p in panels:
            pid = p["id"]
            mlist = measured_by_p[pid]
            max_nh = max((m[2] for m in mlist), default=48.0)
            b_extra = sum(measure_bar_group_height(bg) + 10.0 for bg in bars_by_panel.get(pid, []))
            takeaway_extra = 26.0 if p.get("takeaway") else 0.0
            ch = round(38.0 + max_nh + 22.0 + b_extra + takeaway_extra, 1)
            panel_boxes[pid] = {"x": margin_x, "y": round(y_cur, 1), "w": round(max_row_w, 1), "h": ch, "panel": p}

            tot_nw = sum(m[1] for m in mlist) + max(0, len(mlist) - 1) * inner_h_gap
            nx_cur = margin_x + (max_row_w - tot_nw) / 2.0
            ny = y_cur + 40.0
            for n, nw, nh, ll, sl in mlist:
                node_boxes[n["id"]] = {"x": round(nx_cur, 1), "y": round(ny + (max_nh - nh) / 2.0, 1), "w": nw, "h": nh, "label_lines": ll, "sub_lines": sl, "node": n}
                nx_cur += nw + inner_h_gap
            by_cur = ny + max_nh + 12.0
            for bg in bars_by_panel.get(pid, []):
                bh = measure_bar_group_height(bg)
                bar_boxes[bg["_id"]] = {"x": round(margin_x + 22.0, 1), "y": round(by_cur, 1), "w": round(max_row_w - 44.0, 1), "h": bh, "bar_group": bg}
                by_cur += bh + 10.0
            y_cur += ch + comp_gap

    else:
        # Grid or explicit free coordinates
        cols = int(layout_cfg.get("cols", 4))
        nw_def = float(layout_cfg.get("node_width", 168.0))
        for idx, n in enumerate(nodes):
            nw, nh, ll, sl = measure_node(n, font_size, sub_font_size, nw_def)
            if n.get("x") is not None and n.get("y") is not None:
                nx, ny = float(n["x"]), float(n["y"])
            else:
                r, c = divmod(idx, cols)
                nx = margin_x + c * (nw_def + h_gap)
                ny = top_y + r * (76.0 + v_gap)
            node_boxes[n["id"]] = {"x": round(nx, 1), "y": round(ny, 1), "w": nw, "h": nh, "label_lines": ll, "sub_lines": sl, "node": n}

    all_x2 = [b["x"] + b["w"] for b in list(panel_boxes.values()) + list(node_boxes.values()) + list(bar_boxes.values())]
    all_y2 = [b["y"] + b["h"] for b in list(panel_boxes.values()) + list(node_boxes.values()) + list(bar_boxes.values())]
    bounds = {
        "margin_x": margin_x,
        "content_max_x": max(all_x2) if all_x2 else 800.0,
        "content_max_y": max(all_y2) if all_y2 else 300.0,
    }
    return node_boxes, panel_boxes, bar_boxes, bounds


def anchor_point(box: Dict[str, Any], target_cx: float, target_cy: float, port: str = "", pad: float = 2.5) -> Tuple[float, float]:
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    cx, cy = x + w / 2.0, y + h / 2.0
    p = str(port or "").strip().lower()
    if p == "top":
        return round(cx, 1), round(y - pad, 1)
    if p == "bottom":
        return round(cx, 1), round(y + h + pad, 1)
    if p == "left":
        return round(x - pad, 1), round(cy, 1)
    if p == "right":
        return round(x + w + pad, 1), round(cy, 1)

    dx, dy = target_cx - cx, target_cy - cy
    if abs(dx) < 1e-3 and abs(dy) < 1e-3:
        return round(cx, 1), round(cy, 1)
    scale = min((w / 2.0 + pad) / max(abs(dx), 1e-6), (h / 2.0 + pad) / max(abs(dy), 1e-6))
    return round(cx + dx * scale, 1), round(cy + dy * scale, 1)


def compile_ga_svg(spec: Dict[str, Any], presets: Dict[str, Any], font_override: str = "") -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    j_presets = presets.get("journal_presets") or {}
    preset_name = str(spec.get("journal_preset") or "elsevier_ga")
    preset = j_presets.get(preset_name, j_presets.get("elsevier_ga", {"width_mm": 180.0, "max_height_mm": 135.0}))

    panel_themes = presets.get("panel_themes") or {}
    entity_styles = presets.get("entity_styles") or {}
    relation_styles = presets.get("relation_styles") or {}

    raw_text_blob = json.dumps(spec, ensure_ascii=False)
    font_family = font_override or spec.get("font_family") or DEFAULT_FONT_STACK
    if has_cjk(raw_text_blob) and not font_override:
        cjk = discover_cjk_font()
        if cjk and cjk not in font_family:
            font_family = f"'{cjk}', {font_family}"

    font_size = float(spec.get("font_size", 11.4))
    sub_font_size = float(spec.get("sub_font_size", max(9.2, font_size - 2.0)))

    node_boxes, panel_boxes, bar_boxes, bounds = compute_layout(spec, font_size, sub_font_size)
    edges = spec.get("edges") or spec.get("relations") or []
    insets = list(spec.get("insets") or [])
    annotations = list(spec.get("annotations") or [])
    ann_footer = [a for a in annotations if a.get("x") is None or a.get("y") is None]
    scale_bar = spec.get("scale_bar")

    legend_items: List[Dict[str, Any]] = list(spec.get("legend") or [])
    if not legend_items and edges:
        seen_rt: List[str] = []
        for e in edges:
            rt = str(e.get("relation_type") or e.get("flow_type") or "causal").lower()
            if rt not in seen_rt:
                seen_rt.append(rt)
        for rt in seen_rt:
            rs = relation_styles.get(rt, {})
            legend_items.append({"kind": "edge", "label": rs.get("label_hint", rt.replace("_", " ").title()), "relation_type": rt})

    inset_band_h = 0.0
    if insets:
        max_ins_lines = max(len(ins.get("details") or []) for ins in insets)
        inset_band_h = 30.0 + max(1, max_ins_lines) * 15.5 + 14.0

    legend_cols = 4 if len(legend_items) >= 4 else max(1, len(legend_items))
    legend_rows = math.ceil(len(legend_items) / legend_cols) if legend_items else 0
    legend_h = (26.0 + legend_rows * 23.0 + 10.0) if legend_items else 0.0

    extra_bottom = (
        28.0
        + (inset_band_h + 16.0 if inset_band_h else 0.0)
        + (26.0 if scale_bar else 0.0)
        + (len(ann_footer) * 16.5 + 12.0 if ann_footer else 0.0)
        + (legend_h + 16.0 if legend_h else 0.0)
    )

    canvas_w = round(max(float((spec.get("canvas") or {}).get("min_width", 860.0)), bounds["content_max_x"] + bounds["margin_x"]), 1)
    canvas_h = round(max(float((spec.get("canvas") or {}).get("min_height", 340.0)), bounds["content_max_y"] + extra_bottom), 1)

    target_w_mm = float((spec.get("canvas") or {}).get("width_mm") or preset.get("width_mm", 180.0))
    max_h_mm = float((spec.get("canvas") or {}).get("max_height_mm") or preset.get("max_height_mm", 135.0))
    target_h_mm = round(target_w_mm * (canvas_h / canvas_w), 1)
    if target_h_mm > max_h_mm:
        sc = max_h_mm / target_h_mm
        target_h_mm = round(max_h_mm, 1)
        target_w_mm = round(target_w_mm * sc, 1)

    provenance_elements: List[Dict[str, Any]] = []
    layout_mode = str((spec.get("layout") or {}).get("mode") or "four_stage").lower()
    show_chevrons = bool((spec.get("layout") or {}).get("show_stage_arrows", True)) and layout_mode in {"four_stage", "three_stage"}

    # Layer 1: Background
    l1 = [
        '  <g id="layer-background" data-layer="background">',
        f'    <rect id="canvas-bg" x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#FFFFFF"/>',
        "  </g>",
    ]

    # Layer 2: Panels / Stages / Compartments
    l2 = ['  <g id="layer-panels" data-layer="panels">']
    panel_list = list(panel_boxes.items())
    for idx_p, (pid, pb) in enumerate(panel_list):
        p = pb["panel"]
        role = str(p.get("role") or "default").lower()
        th = panel_themes.get(role, panel_themes.get("default", {}))
        fill = p.get("fill") or th.get("fill", "#F8FAFC")
        stroke = p.get("stroke") or th.get("stroke", "#64748B")
        hdr_bg = p.get("header_bg") or th.get("header_bg", "#E2E8F0")
        tcol = p.get("text_color") or th.get("text", "#1E293B")
        svg_id = f"panel-{sanitize_id(pid)}"
        sref = json.dumps(p.get("source_ref"), ensure_ascii=False) if p.get("source_ref") else ""
        title_txt = str(p.get("title") or p.get("label") or pid)

        l2.append(f'    <g id="{svg_id}" data-panel-id="{escape(pid)}" data-panel-role="{escape(role)}" data-source-ref="{escape(sref)}">')
        l2.append(f"      <title>{escape(title_txt)}</title>")
        l2.append(
            f'      <rect x="{pb["x"]}" y="{pb["y"]}" width="{pb["w"]}" height="{pb["h"]}" rx="10" ry="10" '
            f'fill="{escape(fill)}" stroke="{escape(stroke)}" stroke-width="1.5"/>'
        )
        l2.append(
            f'      <rect x="{pb["x"]}" y="{pb["y"]}" width="{pb["w"]}" height="30" rx="10" ry="10" '
            f'fill="{escape(hdr_bg)}" stroke="{escape(stroke)}" stroke-width="1.0"/>'
        )
        if layout_mode == "compartment":
            l2.append(
                f'      <text id="{svg_id}-title" x="{round(pb["x"] + 14.0, 1)}" y="{round(pb["y"] + 20.0, 1)}" '
                f'text-anchor="start" font-family="{escape(font_family)}" font-size="{round(font_size + 0.2, 1)}" '
                f'font-weight="700" fill="{escape(tcol)}">{escape(title_txt)}</text>'
            )
        else:
            l2.append(
                f'      <text id="{svg_id}-title" x="{round(pb["x"] + pb["w"] / 2.0, 1)}" y="{round(pb["y"] + 20.0, 1)}" '
                f'text-anchor="middle" font-family="{escape(font_family)}" font-size="{round(font_size + 0.2, 1)}" '
                f'font-weight="700" fill="{escape(tcol)}">{escape(title_txt)}</text>'
            )
        if p.get("takeaway"):
            tk_lines = wrap_text(str(p["takeaway"]), pb["w"] - 24.0, sub_font_size - 0.3)
            tk_y = round(pb["y"] + pb["h"] - 9.0 - (len(tk_lines) - 1) * 11.5, 1)
            tk_anchor = "end" if layout_mode == "compartment" else "middle"
            tk_x = round(pb["x"] + pb["w"] - 14.0, 1) if layout_mode == "compartment" else round(pb["x"] + pb["w"] / 2.0, 1)
            l2.append(
                f'      <line x1="{round(pb["x"] + 10, 1)}" y1="{round(tk_y - 12, 1)}" x2="{round(pb["x"] + pb["w"] - 10, 1)}" '
                f'y2="{round(tk_y - 12, 1)}" stroke="{escape(stroke)}" stroke-opacity="0.35" stroke-width="0.9"/>'
            )
            l2.append(
                f'      <text id="{svg_id}-takeaway" x="{tk_x}" y="{tk_y}" text-anchor="{tk_anchor}" '
                f'font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" font-weight="600" fill="{escape(tcol)}">'
            )
            for li, ln in enumerate(tk_lines):
                l2.append(f'        <tspan x="{tk_x}" dy="{"0" if li == 0 else "11.5"}">{escape(ln)}</tspan>')
            l2.append("      </text>")
        l2.append("    </g>")

        # Narrative stage progression chevron between adjacent panels
        if show_chevrons and idx_p < len(panel_list) - 1:
            nxt_pb = panel_list[idx_p + 1][1]
            gx1 = pb["x"] + pb["w"]
            gx2 = nxt_pb["x"]
            mid_x = round((gx1 + gx2) / 2.0, 1)
            mid_y = round(pb["y"] + 15.0, 1)
            l2.append(
                f'    <polygon id="stage-chevron-{idx_p + 1}" '
                f'points="{round(mid_x - 6, 1)},{round(mid_y - 6, 1)} {round(mid_x + 7, 1)},{mid_y} {round(mid_x - 6, 1)},{round(mid_y + 6, 1)}" '
                f'fill="{escape(stroke)}" fill-opacity="0.85"/>'
            )

        provenance_elements.append({"id": pid, "svg_id": svg_id, "kind": "panel", "role": role, "title": title_txt, "source_ref": p.get("source_ref")})
    l2.append("  </g>")

    # Layer 3: Edges / Causal & Biological Arrows
    l3 = ['  <g id="layer-edges" data-layer="edges">']
    l3_labels = ['  <g id="layer-edge-labels" data-layer="edge-labels">']
    all_boxes: Dict[str, Dict[str, Any]] = {**panel_boxes, **node_boxes}
    node_rects = [(b["x"], b["y"], b["w"], b["h"]) for b in list(node_boxes.values()) + list(bar_boxes.values())]
    placed_labels: List[Tuple[float, float, float, float]] = []

    pair_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    pair_seen: Dict[Tuple[str, str], int] = defaultdict(int)
    for e in edges:
        pair_counts[tuple(sorted([str(e.get("source")), str(e.get("target"))]))] += 1

    for idx, e in enumerate(edges):
        eid = str(e.get("id") or f"e{idx + 1}")
        src_id, tgt_id = e.get("source"), e.get("target")
        if src_id not in all_boxes or tgt_id not in all_boxes:
            continue
        sb, tb = all_boxes[src_id], all_boxes[tgt_id]
        scx, scy = sb["x"] + sb["w"] / 2.0, sb["y"] + sb["h"] / 2.0
        tcx, tcy = tb["x"] + tb["w"] / 2.0, tb["y"] + tb["h"] / 2.0

        rt = str(e.get("relation_type") or e.get("flow_type") or "causal").lower()
        rstyle = relation_styles.get(rt, {"stroke": "#0072B2", "marker_end": "arrow", "dasharray": "none", "width": 2.0})
        stroke = e.get("stroke") or rstyle.get("stroke", "#0072B2")
        sw = float(e.get("stroke_width", rstyle.get("width", 2.0)))
        dash = e.get("stroke_dasharray") or rstyle.get("dasharray", "none")
        m_end = e.get("marker_end", rstyle.get("marker_end", "arrow"))

        x1, y1 = anchor_point(sb, tcx, tcy, e.get("source_port", ""), pad=2.0)
        x2, y2 = anchor_point(tb, scx, scy, e.get("target_port", ""), pad=3.0)

        pkey = tuple(sorted([str(src_id), str(tgt_id)]))
        occ = pair_seen[pkey]
        pair_seen[pkey] += 1
        coff = float(e.get("curve_offset", 0.0))
        if coff == 0.0 and pair_counts[pkey] > 1:
            coff = (26.0 if occ % 2 == 0 else -26.0) * (1 + occ // 2)

        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / dist, dx / dist
        shorten = 8.0 if m_end in {"arrow", "open_arrow"} else (2.5 if m_end == "tbar" else 0.0)

        if abs(coff) > 1e-3:
            cpx, cpy = round(mx + nx * coff, 1), round(my + ny * coff, 1)
            edx, edy = x2 - cpx, y2 - cpy
            emag = math.hypot(edx, edy) or 1.0
            px2, py2 = round(x2 - (edx / emag) * shorten, 1), round(y2 - (edy / emag) * shorten, 1)
            path_d = f"M {x1} {y1} Q {cpx} {cpy} {px2} {py2}"

            def curve_pt(t: float) -> Tuple[float, float]:
                mt = 1.0 - t
                return (mt * mt * x1 + 2 * mt * t * cpx + t * t * x2, mt * mt * y1 + 2 * mt * t * cpy + t * t * y2)
        else:
            edx, edy = dx, dy
            px2, py2 = round(x2 - (dx / dist) * shorten, 1), round(y2 - (dy / dist) * shorten, 1)
            path_d = f"M {x1} {y1} L {px2} {py2}"

            def curve_pt(t: float) -> Tuple[float, float]:
                return (x1 + dx * t, y1 + dy * t)

        dash_attr = f' stroke-dasharray="{escape(str(dash))}"' if dash and dash != "none" else ""
        sref = json.dumps(e.get("source_ref"), ensure_ascii=False) if e.get("source_ref") else ""
        sid = f"edge-{sanitize_id(eid)}"

        l3.append(
            f'    <g id="{sid}" data-edge-id="{escape(eid)}" data-source="{escape(str(src_id))}" '
            f'data-target="{escape(str(tgt_id))}" data-relation-type="{escape(rt)}" data-source-ref="{escape(sref)}">'
        )
        l3.append(f"      <title>{escape(f'{src_id} --[{rt}]--> {tgt_id}')}</title>")
        l3.append(
            f'      <path id="{sid}-path" d="{path_d}" fill="none" stroke="{escape(stroke)}" '
            f'stroke-width="{sw}" stroke-linecap="round"{dash_attr}/>'
        )
        if m_end and m_end != "none":
            mk = render_explicit_marker(m_end, x2, y2, edx, edy, stroke, f"{sid}-marker-end")
            if mk:
                l3.append(f"      {mk}")
        l3.append("    </g>")

        raw_lbl = str(e.get("label") or "").strip()
        if rt == "unconfirmed" and "[?]" not in raw_lbl:
            raw_lbl = f"[?] {raw_lbl}".strip()
        if raw_lbl:
            efsize = max(8.8, round(font_size - 2.3, 1))
            ew = round(estimate_text_width(raw_lbl, efsize) + 10.0, 1)
            eh = round(efsize + 6.0, 1)
            cands: List[Tuple[float, float]] = []
            if abs(dy) < 22.0 and abs(coff) < 1e-3:
                ptx, pty = curve_pt(0.5)
                cands.extend([(ptx, pty - 14.0), (ptx, pty + 15.0), (ptx, pty - 24.0), (ptx, pty + 25.0), (ptx, pty)])
            for tv in (0.5, 0.38, 0.62, 0.28, 0.72):
                ptx, pty = curve_pt(tv)
                cands.extend([(ptx, pty - 12.0), (ptx, pty + 12.0), (ptx, pty), (ptx + nx * 18, pty + ny * 18), (ptx - nx * 18, pty - ny * 18)])
            cx_c, cy_c = cands[0]
            for px_c, py_c in cands:
                cbox = (px_c - ew / 2.0, py_c - eh / 2.0, ew, eh)
                if cbox[0] < 6 or cbox[0] + ew > canvas_w - 6:
                    continue
                if any(boxes_overlap(cbox, nr, 2.5) for nr in node_rects):
                    continue
                if any(boxes_overlap(cbox, pl, 3.5) for pl in placed_labels):
                    continue
                cx_c, cy_c = px_c, py_c
                break
            lx, ly = round(cx_c, 1), round(cy_c, 1)
            placed_labels.append((lx - ew / 2.0, ly - eh / 2.0, ew, eh))
            l3_labels.append(
                f'    <g id="{sid}-label-group">'
                f'<rect x="{round(lx - ew/2, 1)}" y="{round(ly - eh/2, 1)}" width="{ew}" height="{eh}" '
                f'rx="3.5" ry="3.5" fill="#FFFFFF" fill-opacity="0.96" stroke="{escape(stroke)}" stroke-opacity="0.4" stroke-width="0.75"/>'
                f'<text id="{sid}-label" x="{lx}" y="{round(ly + efsize * 0.34, 1)}" text-anchor="middle" '
                f'font-family="{escape(font_family)}" font-size="{efsize}" fill="#1E293B">{escape(raw_lbl)}</text></g>'
            )

        provenance_elements.append({"id": eid, "svg_id": sid, "kind": "relation", "source": src_id, "target": tgt_id, "relation_type": rt, "label": raw_lbl, "source_ref": e.get("source_ref")})
    l3.append("  </g>")
    l3_labels.append("  </g>")

    # Layer 4: Scientific Entities / Nodes
    l4 = ['  <g id="layer-nodes" data-layer="nodes">']
    for nid, b in node_boxes.items():
        n = b["node"]
        etype = str(n.get("entity_type") or n.get("role") or "default").lower()
        estyle = entity_styles.get(etype, entity_styles.get("default", {}))
        shape = str(n.get("shape") or estyle.get("shape", "rounded_rect"))
        fill = n.get("fill") or estyle.get("fill", "#F8FAFC")
        stroke = n.get("stroke") or estyle.get("stroke", "#475569")
        tcol = n.get("text_color") or estyle.get("text", "#0F172A")
        sw = float(n.get("stroke_width", 1.6))
        sref = json.dumps(n.get("source_ref"), ensure_ascii=False) if n.get("source_ref") else ""
        sid = f"node-{sanitize_id(nid)}"

        l4.append(f'    <g id="{sid}" data-entity-id="{escape(nid)}" data-entity-type="{escape(etype)}" data-source-ref="{escape(sref)}">')
        l4.append(f"      <title>{escape(str(n.get('label', nid)))}</title>")
        l4.append("      " + render_entity_shape(shape, b["x"], b["y"], b["w"], b["h"], fill, stroke, sw))

        ll, sl = b["label_lines"], b["sub_lines"]
        lh, sh = font_size * 1.30, sub_font_size * 1.24
        tot_h = len(ll) * lh + (len(sl) * sh + 3.0 if sl else 0.0)
        sy = b["y"] + (b["h"] - tot_h) / 2.0 + font_size * 0.85
        cx = round(b["x"] + b["w"] / 2.0 + (2.0 if shape == "kpi_card" else 0.0), 1)

        l4.append(
            f'      <text id="{sid}-label" x="{cx}" y="{round(sy, 1)}" text-anchor="middle" '
            f'font-family="{escape(font_family)}" font-size="{font_size}" font-weight="700" fill="{escape(tcol)}">'
        )
        for li, ln in enumerate(ll):
            l4.append(f'        <tspan x="{cx}" dy="{"0" if li == 0 else round(lh, 1)}">{escape(ln)}</tspan>')
        l4.append("      </text>")

        if sl:
            sub_y = sy + (len(ll) - 1) * lh + sh + 2.0
            l4.append(
                f'      <text id="{sid}-sublabel" x="{cx}" y="{round(sub_y, 1)}" text-anchor="middle" '
                f'font-family="{escape(font_family)}" font-size="{sub_font_size}" fill="#475569">'
            )
            for si, sln in enumerate(sl):
                l4.append(f'        <tspan x="{cx}" dy="{"0" if si == 0 else round(sh, 1)}">{escape(sln)}</tspan>')
            l4.append("      </text>")

        # Optional badge (e.g. "+P", "n=6", "2.8x")
        if n.get("badge"):
            btxt = str(n["badge"]).strip()
            bw = max(24.0, round(estimate_text_width(btxt, 8.5) + 10.0, 1))
            bx_b, by_b = round(b["x"] + b["w"] - bw + 4.0, 1), round(b["y"] - 8.0, 1)
            l4.append(
                f'      <g id="{sid}-badge">'
                f'<rect x="{bx_b}" y="{by_b}" width="{bw}" height="15" rx="4" ry="4" fill="{escape(stroke)}"/>'
                f'<text x="{round(bx_b + bw/2, 1)}" y="{round(by_b + 10.8, 1)}" text-anchor="middle" '
                f'font-family="{escape(font_family)}" font-size="8.5" font-weight="700" fill="#FFFFFF">{escape(btxt)}</text></g>'
            )

        l4.append("    </g>")
        provenance_elements.append({"id": nid, "svg_id": sid, "kind": "entity", "entity_type": etype, "label": n.get("label"), "sublabel": n.get("sublabel"), "source_ref": n.get("source_ref")})
    l4.append("  </g>")

    # Layer 5: Embedded Source-Bound Quantitative Mini-Bars
    l_data = ['  <g id="layer-data-visuals" data-layer="data-visuals">']
    for bid, bb in bar_boxes.items():
        bg = bb["bar_group"]
        sid = f"data-{sanitize_id(bid)}"
        sref = json.dumps(bg.get("source_ref"), ensure_ascii=False) if bg.get("source_ref") else ""
        items = bg.get("items") or []
        unit = str(bg.get("unit") or "")
        has_neg = any(float(it["value"]) < 0.0 for it in items)
        max_abs = float(bg.get("max_value") or max((abs(float(it["value"])) + float(it.get("error") or 0.0) for it in items), default=1.0) or 1.0)

        l_data.append(f'    <g id="{sid}" data-bar-group="{escape(bid)}" data-source-ref="{escape(sref)}">')
        l_data.append(
            f'      <rect x="{bb["x"]}" y="{bb["y"]}" width="{bb["w"]}" height="{bb["h"]}" rx="7" ry="7" '
            f'fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.1"/>'
        )
        y_row = bb["y"] + 15.0
        if bg.get("title"):
            l_data.append(
                f'      <text x="{round(bb["x"] + 9, 1)}" y="{round(y_row, 1)}" font-family="{escape(font_family)}" '
                f'font-size="{round(sub_font_size, 1)}" font-weight="700" fill="#0F172A">{escape(str(bg["title"]))}</text>'
            )
            y_row += 12.0

        bar_x0 = bb["x"] + 9.0
        bar_max_w = max(50.0, bb["w"] - 64.0)
        x_zero = round(bar_x0 + bar_max_w / 2.0, 1) if has_neg else bar_x0
        if has_neg:
            l_data.append(
                f'      <line x1="{x_zero}" y1="{round(y_row + 2, 1)}" x2="{x_zero}" y2="{round(y_row + len(items) * 26.0 - 4, 1)}" '
                f'stroke="#64748B" stroke-width="1.0"/>'
            )
        for ii, it in enumerate(items):
            ilbl = str(it.get("label") or f"S{ii + 1}")
            val = float(it["value"])
            err = float(it.get("error") or 0.0)
            col = str(it.get("color") or ("#D55E00" if val < 0 else OKABE_ITO[ii % len(OKABE_ITO)]))
            val_txt = f"{val:g}{(' ' + unit) if unit and not unit.startswith('%') else unit}"
            if err > 0:
                val_txt = f"{val:g}±{err:g}{unit}"
            l_data.append(
                f'      <text x="{round(bar_x0, 1)}" y="{round(y_row + 8.5, 1)}" font-family="{escape(font_family)}" '
                f'font-size="8.6" font-weight="600" fill="#334155">{escape(ilbl)}</text>'
            )
            l_data.append(
                f'      <rect x="{round(bar_x0, 1)}" y="{round(y_row + 11.5, 1)}" width="{round(bar_max_w, 1)}" height="8.5" '
                f'rx="2.5" ry="2.5" fill="#F1F5F9" stroke="none"/>'
            )
            if has_neg:
                half_w = bar_max_w / 2.0
                bw = round(max(3.0, (abs(val) / max_abs) * half_w), 1)
                bx_bar = round(x_zero - bw, 1) if val < 0 else x_zero
                l_data.append(
                    f'      <rect id="{sid}-bar-{ii + 1}" x="{bx_bar}" y="{round(y_row + 11.5, 1)}" width="{bw}" height="8.5" '
                    f'rx="2.0" ry="2.0" fill="{escape(col)}"/>'
                )
            else:
                bw = round(max(4.0, (val / max_abs) * bar_max_w), 1)
                l_data.append(
                    f'      <rect id="{sid}-bar-{ii + 1}" x="{round(bar_x0, 1)}" y="{round(y_row + 11.5, 1)}" width="{bw}" height="8.5" '
                    f'rx="2.5" ry="2.5" fill="{escape(col)}"/>'
                )
                if err > 0:
                    ex1 = round(bar_x0 + max(0.0, ((val - err) / max_abs) * bar_max_w), 1)
                    ex2 = round(bar_x0 + min(bar_max_w, ((val + err) / max_abs) * bar_max_w), 1)
                    ey = round(y_row + 15.7, 1)
                    l_data.append(f'      <line x1="{ex1}" y1="{ey}" x2="{ex2}" y2="{ey}" stroke="#0F172A" stroke-width="1.2"/>')
                    l_data.append(f'      <line x1="{ex1}" y1="{ey - 2.5}" x2="{ex1}" y2="{ey + 2.5}" stroke="#0F172A" stroke-width="1.1"/>')
                    l_data.append(f'      <line x1="{ex2}" y1="{ey - 2.5}" x2="{ex2}" y2="{ey + 2.5}" stroke="#0F172A" stroke-width="1.1"/>')
            l_data.append(
                f'      <text x="{round(bar_x0 + bar_max_w + 5.0, 1)}" y="{round(y_row + 18.8, 1)}" font-family="{escape(font_family)}" '
                f'font-size="8.6" font-weight="700" fill="#0F172A">{escape(val_txt)}</text>'
            )
            y_row += 26.0
        l_data.append("    </g>")
        provenance_elements.append({"id": bid, "svg_id": sid, "kind": "embedded_bars", "title": bg.get("title"), "items": items, "unit": unit, "source_ref": bg.get("source_ref")})
    l_data.append("  </g>")

    # Layer 7: Local Zoom Insets & Calibrated Scale Bar
    l_insets = ['  <g id="layer-insets" data-layer="insets">']
    cur_y = bounds["content_max_y"] + 20.0
    if insets:
        n_ins = len(insets)
        avail_w = canvas_w - 2 * bounds["margin_x"]
        ins_gap = 18.0
        ins_w = round((avail_w - ins_gap * (n_ins - 1)) / n_ins, 1)
        for ii, ins in enumerate(insets):
            iid = ins.get("id") or f"inset_{ii + 1}"
            sid = f"inset-{sanitize_id(iid)}"
            ix, iy, ih = round(bounds["margin_x"] + ii * (ins_w + ins_gap), 1), round(cur_y, 1), round(inset_band_h, 1)
            tgt_id = ins.get("target_node")
            sref = json.dumps(ins.get("source_ref"), ensure_ascii=False) if ins.get("source_ref") else ""
            l_insets.append(f'    <g id="{sid}" data-inset-id="{escape(iid)}" data-source-ref="{escape(sref)}">')
            if tgt_id and tgt_id in node_boxes:
                tb = node_boxes[tgt_id]
                ty_b = round(tb["y"] + tb["h"], 1)
                l_insets.append(f'      <line x1="{round(tb["x"] + tb["w"] * 0.35, 1)}" y1="{ty_b}" x2="{round(ix + 16, 1)}" y2="{iy}" stroke="#B45309" stroke-width="1.2" stroke-dasharray="4,3"/>')
                l_insets.append(f'      <line x1="{round(tb["x"] + tb["w"] * 0.65, 1)}" y1="{ty_b}" x2="{round(ix + ins_w - 16, 1)}" y2="{iy}" stroke="#B45309" stroke-width="1.2" stroke-dasharray="4,3"/>')
            l_insets.append(f'      <rect x="{ix}" y="{iy}" width="{ins_w}" height="{ih}" rx="7" ry="7" fill="#FFFBEB" stroke="#B45309" stroke-width="1.3" stroke-dasharray="5,3"/>')
            l_insets.append(f'      <text x="{ix + 12}" y="{iy + 17}" font-family="{escape(font_family)}" font-size="{round(sub_font_size + 0.4, 1)}" font-weight="700" fill="#78350F">{escape(str(ins.get("title", "Detail")))}</text>')
            for di, dline in enumerate(ins.get("details") or []):
                l_insets.append(f'      <text x="{ix + 16}" y="{round(iy + 33 + di * 15.5, 1)}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.2, 1)}" fill="#334155">• {escape(str(dline))}</text>')
            l_insets.append("    </g>")
            provenance_elements.append({"id": iid, "svg_id": sid, "kind": "inset", "target_node": tgt_id, "source_ref": ins.get("source_ref")})
        cur_y += inset_band_h + 16.0

    if isinstance(scale_bar, dict) and scale_bar.get("label"):
        sb_w = float(scale_bar.get("width_px", 68.0))
        sb_x = round(canvas_w - bounds["margin_x"] - sb_w, 1)
        sb_y = round(cur_y + 10.0, 1)
        sref = json.dumps(scale_bar.get("source_ref"), ensure_ascii=False) if scale_bar.get("source_ref") else ""
        l_insets.append(f'    <g id="scale-bar" data-source-ref="{escape(sref)}">')
        l_insets.append(f'      <line id="scale-bar-line" x1="{sb_x}" y1="{sb_y}" x2="{round(sb_x + sb_w, 1)}" y2="{sb_y}" stroke="#0F172A" stroke-width="2.6"/>')
        l_insets.append(f'      <line x1="{sb_x}" y1="{sb_y - 3.5}" x2="{sb_x}" y2="{sb_y + 3.5}" stroke="#0F172A" stroke-width="1.4"/>')
        l_insets.append(f'      <line x1="{round(sb_x + sb_w, 1)}" y1="{sb_y - 3.5}" x2="{round(sb_x + sb_w, 1)}" y2="{sb_y + 3.5}" stroke="#0F172A" stroke-width="1.4"/>')
        l_insets.append(
            f'      <text id="scale-bar-label" x="{round(sb_x + sb_w / 2.0, 1)}" y="{round(sb_y - 6.0, 1)}" text-anchor="middle" '
            f'font-family="{escape(font_family)}" font-size="9.0" font-weight="700" fill="#0F172A">{escape(str(scale_bar["label"]))}</text>'
        )
        l_insets.append("    </g>")
        provenance_elements.append({"id": "scale_bar", "svg_id": "scale-bar", "kind": "scale_bar", "label": scale_bar["label"], "source_ref": scale_bar.get("source_ref")})
        cur_y += 22.0
    l_insets.append("  </g>")

    # Layer 8: Caption-Level Annotations & Conditions
    l5 = ['  <g id="layer-annotations" data-layer="annotations">']
    for ai, ann in enumerate(annotations):
        aid = ann.get("id") or f"ann_{ai + 1}"
        txt = str(ann.get("text") or "").strip()
        if not txt:
            continue
        sid = f"ann-{sanitize_id(aid)}"
        sref = json.dumps(ann.get("source_ref"), ensure_ascii=False) if ann.get("source_ref") else ""
        if ann.get("x") is not None and ann.get("y") is not None:
            l5.append(f'    <text id="{sid}" x="{ann["x"]}" y="{ann["y"]}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" fill="#334155" data-source-ref="{escape(sref)}">{escape(txt)}</text>')
        else:
            l5.append(f'    <text id="{sid}" x="{bounds["margin_x"]}" y="{round(cur_y + 4.0, 1)}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" font-style="italic" fill="#475569" data-source-ref="{escape(sref)}">{escape(txt)}</text>')
            cur_y += 16.5
        provenance_elements.append({"id": aid, "svg_id": sid, "kind": "annotation", "text": txt, "source_ref": ann.get("source_ref")})
    l5.append("  </g>")

    # Layer 9a: Legend
    l6 = ['  <g id="layer-legend" data-layer="legend">']
    if legend_items:
        lx0, ly0 = bounds["margin_x"], round(cur_y + 8.0, 1)
        lw = round(canvas_w - 2 * bounds["margin_x"], 1)
        l6.append(f'    <rect id="legend-frame" x="{lx0}" y="{ly0}" width="{lw}" height="{legend_h}" rx="6" ry="6" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1"/>')
        l6.append(f'    <text x="{lx0 + 12}" y="{ly0 + 17}" font-family="{escape(font_family)}" font-size="{round(sub_font_size + 0.2, 1)}" font-weight="700" fill="#1E293B">Legend</text>')
        col_w = (lw - 24.0) / legend_cols
        for li, item in enumerate(legend_items):
            col, row = li % legend_cols, li // legend_cols
            ix, iy = round(lx0 + 12.0 + col * col_w, 1), round(ly0 + 36.0 + row * 23.0, 1)
            kind = str(item.get("kind", "edge")).lower()
            lbl = str(item.get("label", ""))
            lid = f"legend-item-{li + 1}"
            if kind == "edge":
                rt = str(item.get("relation_type") or item.get("flow_type") or "causal").lower()
                rs = relation_styles.get(rt, {})
                st = item.get("stroke") or rs.get("stroke", "#334155")
                me = item.get("marker_end", rs.get("marker_end", "arrow"))
                da = item.get("dasharray") or rs.get("dasharray", "none")
                da_attr = f' stroke-dasharray="{escape(str(da))}"' if da and da != "none" else ""
                x_end = ix + 30.0
                line_end = x_end - (7.5 if me in {"arrow", "open_arrow"} else 1.5)
                mk = render_explicit_marker(me, x_end, iy - 3.5, 1.0, 0.0, st, f"{lid}-marker") if me and me != "none" else ""
                l6.append(
                    f'    <g id="{lid}" data-legend-kind="edge">'
                    f'<line x1="{ix}" y1="{iy - 3.5}" x2="{line_end}" y2="{iy - 3.5}" stroke="{escape(st)}" stroke-width="2.0"{da_attr}/>'
                    f'{mk}<text x="{ix + 38}" y="{iy}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" fill="#1E293B">{escape(lbl)}</text></g>'
                )
            elif kind == "colorbar":
                stops = item.get("colors") or ["#440154", "#3B528B", "#21918C", "#5EC962", "#FDE725"]
                seg_w = round(50.0 / max(1, len(stops)), 1)
                rects = "".join(
                    f'<rect x="{round(ix + si * seg_w, 1)}" y="{iy - 10}" width="{seg_w}" height="10" fill="{escape(sc)}" stroke="none"/>'
                    for si, sc in enumerate(stops)
                )
                lo_t, hi_t = str(item.get("min_label", "Low")), str(item.get("max_label", "High"))
                cb_lbl = f"{lbl} ({lo_t}–{hi_t})" if lbl else f"{lo_t}–{hi_t}"
                l6.append(
                    f'    <g id="{lid}" data-legend-kind="colorbar">'
                    f'{rects}<rect x="{ix}" y="{iy - 10}" width="{round(seg_w * len(stops), 1)}" height="10" fill="none" stroke="#475569" stroke-width="0.8"/>'
                    f'<text x="{round(ix + seg_w * len(stops) + 7, 1)}" y="{iy}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" fill="#1E293B">{escape(cb_lbl)}</text></g>'
                )
            else:
                et = str(item.get("entity_type") or "default").lower()
                es = entity_styles.get(et, {})
                fl = item.get("color") or item.get("fill") or es.get("fill", "#0072B2")
                st = item.get("stroke") or es.get("stroke", fl)
                l6.append(
                    f'    <g id="{lid}" data-legend-kind="{escape(kind)}">'
                    f'<rect x="{ix}" y="{iy - 10}" width="18" height="11" rx="3" ry="3" fill="{escape(fl)}" stroke="{escape(st)}" stroke-width="1.2"/>'
                    f'<text x="{ix + 25}" y="{iy}" font-family="{escape(font_family)}" font-size="{round(sub_font_size - 0.3, 1)}" fill="#1E293B">{escape(lbl)}</text></g>'
                )
    l6.append("  </g>")

    # Layer 9b: Titles & Panel Labels
    l7 = ['  <g id="layer-titles-panels" data-layer="titles-panels">']
    if spec.get("panel_label"):
        l7.append(f'    <text id="figure-panel-label" x="16" y="28" font-family="{escape(font_family)}" font-size="{round(font_size + 5.5, 1)}" font-weight="700" fill="#0F172A">{escape(str(spec["panel_label"]))}</text>')
    if spec.get("title"):
        l7.append(f'    <text id="figure-title" x="{round(canvas_w / 2.0, 1)}" y="28" text-anchor="middle" font-family="{escape(font_family)}" font-size="{round(font_size + 3.4, 1)}" font-weight="700" fill="#0F172A">{escape(str(spec["title"]))}</text>')
    if spec.get("subtitle"):
        l7.append(f'    <text id="figure-subtitle" x="{round(canvas_w / 2.0, 1)}" y="48" text-anchor="middle" font-family="{escape(font_family)}" font-size="{round(sub_font_size + 0.4, 1)}" fill="#475569">{escape(str(spec["subtitle"]))}</text>')
    l7.append("  </g>")

    prov_meta = {
        "schema_version": "1.0.0",
        "case_id": spec.get("case_id"),
        "diagram_type": "graphical_abstract",
        "layout_mode": layout_mode,
        "title": spec.get("title"),
        "element_count": len(provenance_elements),
        "uncertainties": spec.get("uncertainties", []),
    }
    metadata_block = f'  <metadata id="scientific-provenance">\n    <![CDATA[{json.dumps(prov_meta, ensure_ascii=False)}]]>\n  </metadata>'

    svg_doc = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{target_w_mm}mm" height="{target_h_mm}mm" viewBox="0 0 {canvas_w} {canvas_h}" version="1.1">',
            metadata_block,
            *l1, *l2, *l3, *l4, *l_data, *l3_labels, *l_insets, *l5, *l6, *l7,
            "</svg>",
            "",
        ]
    )

    overlaps = detect_overlaps(node_boxes)
    layout_report = {
        "canvas": {"width": canvas_w, "height": canvas_h, "width_mm": target_w_mm, "height_mm": target_h_mm, "journal_preset": preset_name},
        "layout_mode": layout_mode,
        "font_family": font_family,
        "panel_count": len(panel_boxes),
        "node_count": len(node_boxes),
        "edge_count": len(edges),
        "embedded_bar_groups": len(bar_boxes),
        "overlaps": overlaps,
        "overlap_free": len(overlaps) == 0,
    }
    prov_map = {
        "schema_version": "1.0.0",
        "case_id": spec.get("case_id"),
        "diagram_type": "graphical_abstract",
        "sources": spec.get("sources", []),
        "elements": provenance_elements,
        "uncertainties": spec.get("uncertainties", []),
    }
    return svg_doc, prov_map, layout_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile ga_spec.json to a 9-layer editable Graphical Abstract SVG.")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out-svg", required=True)
    parser.add_argument("--out-provenance", default="")
    parser.add_argument("--out-layout", default="")
    parser.add_argument("--font-family", default="")
    args = parser.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    svg_doc, prov_map, layout_report = compile_ga_svg(spec, load_presets(), font_override=args.font_family)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_doc, encoding="utf-8")
    if args.out_provenance:
        p = Path(args.out_provenance)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(prov_map, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.out_layout:
        p = Path(args.out_layout)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(layout_report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({"status": "ok", "svg": str(out_svg), "canvas": layout_report["canvas"], "overlap_free": layout_report["overlap_free"], "provenance_elements": len(prov_map["elements"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
