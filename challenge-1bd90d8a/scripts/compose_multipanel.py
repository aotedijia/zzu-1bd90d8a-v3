#!/usr/bin/env python3
"""Multi-panel vector SVG composer (zero rasterization, ID-collision safe).

Combines 2-6 editable panel SVGs (e.g. Panel a schematic + Panel b data chart) into a
single publication-grade layered editable SVG scaled to exact journal width in millimeters,
with clean bold panel labels and namespace/ID prefixing so internal clipPaths/defs never collide.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape as _xml_escape


SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def escape(val: Any) -> str:
    return _xml_escape(str(val), {'"': "&quot;", "'": "&apos;"})


def load_preset_width(preset_name: str, presets_file: Path) -> float:
    if presets_file.exists():
        data = json.loads(presets_file.read_text(encoding="utf-8"))
        table = data.get("journal_presets") or data.get("presets") or {}
        p = table.get(preset_name)
        if p and p.get("width_mm"):
            return float(p["width_mm"])
    return 180.0


def parse_svg_dims(root: ET.Element) -> Tuple[float, float, str]:
    vb = root.attrib.get("viewBox", "").strip()
    if vb:
        parts = [float(x) for x in re.split(r"[\s,]+", vb) if x]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            return parts[2], parts[3], f"{parts[0]} {parts[1]} {parts[2]} {parts[3]}"
    wm = re.search(r"[-+]?\d*\.?\d+", root.attrib.get("width", "800"))
    hm = re.search(r"[-+]?\d*\.?\d+", root.attrib.get("height", "600"))
    w = float(wm.group(0)) if wm else 800.0
    h = float(hm.group(0)) if hm else 600.0
    return w, h, f"0 0 {w} {h}"


def prefix_internal_ids(raw_svg: str, prefix: str) -> str:
    """Prefix id="..." and internal #id references so multiple embedded SVGs never collide."""
    ids = set(re.findall(r'\bid="([^"]+)"', raw_svg))
    if not ids:
        return raw_svg
    # Sort longest first to avoid partial prefix replacements
    out = raw_svg
    for old_id in sorted(ids, key=len, reverse=True):
        new_id = f"{prefix}_{old_id}"
        out = out.replace(f'id="{old_id}"', f'id="{new_id}"')
        out = out.replace(f"url(#{old_id})", f"url(#{new_id})")
        out = out.replace(f'href="#{old_id}"', f'href="#{new_id}"')
        out = out.replace(f'xlink:href="#{old_id}"', f'xlink:href="#{new_id}"')
    return out


def strip_xml_prolog(raw_svg: str) -> str:
    s = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", raw_svg)
    s = re.sub(r"^\s*<!DOCTYPE[^>]*>\s*", "", s)
    return s.strip()


def strip_inner_panel_label(inner_svg: str) -> str:
    """Remove duplicate inner figure-panel-label <g>/<text> when master panel tags are rendered."""
    out = re.sub(
        r'<g\b[^>]*\bid="[^"]*figure-panel-label"[^>]*>.*?</g>\s*',
        "",
        inner_svg,
        flags=re.S,
    )
    return re.sub(
        r'<text\b[^>]*\bid="[^"]*figure-panel-label"[^>]*>.*?</text>\s*',
        "",
        out,
        flags=re.S,
    )


def compose_panels(
    panels: List[Tuple[str, Path]],
    cols: int,
    width_mm: float,
    title: str = "",
    gap: float = 28.0,
    margin: float = 28.0,
    strip_inner_labels: bool = True,
) -> Tuple[str, Dict[str, Any]]:
    parsed: List[Dict[str, Any]] = []
    extra_ns: Dict[str, str] = {}
    for idx, (label, path) in enumerate(panels):
        raw = path.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
        w, h, vb = parse_svg_dims(root)
        pref = f"p{idx + 1}"
        cleaned = strip_xml_prolog(prefix_internal_ids(raw, pref))
        # Extract inner content of <svg ...>...</svg> and inherit any extra xmlns:* declarations (e.g. inkscape/sodipodi/dc)
        m_open = re.search(r"<svg\b([^>]*)>", cleaned, re.S)
        if m_open:
            for ns_pfx, ns_uri in re.findall(r'xmlns:([A-Za-z0-9_.-]+)="([^"]+)"', m_open.group(1)):
                if ns_pfx != "xlink" and ns_pfx not in extra_ns:
                    extra_ns[ns_pfx] = ns_uri
        m_close = cleaned.rfind("</svg>")
        inner = cleaned[m_open.end() : m_close] if (m_open and m_close != -1) else cleaned
        if strip_inner_labels:
            inner = strip_inner_panel_label(inner)
        parsed.append(
            {
                "index": idx + 1,
                "panel_label": label,
                "source_svg": str(path),
                "orig_w": w,
                "orig_h": h,
                "viewBox": vb,
                "inner": inner,
            }
        )

    cols = max(1, min(cols, len(parsed)))
    rows = math.ceil(len(parsed) / cols)
    title_h = 44.0 if title else 8.0
    label_h = 24.0

    # Normalize each panel to a consistent logical column width
    col_unit_w = 560.0
    master_w = round(2 * margin + cols * col_unit_w + (cols - 1) * gap, 1)

    row_heights: List[float] = []
    for r in range(rows):
        row_items = parsed[r * cols : (r + 1) * cols]
        rh = max(col_unit_w * (it["orig_h"] / it["orig_w"]) for it in row_items)
        row_heights.append(round(rh + label_h, 1))

    master_h = round(margin + title_h + sum(row_heights) + max(0, rows - 1) * gap + margin, 1)
    height_mm = round(width_mm * (master_h / master_w), 1)

    font_family = "Arial, Helvetica, 'Liberation Sans', 'DejaVu Sans', 'Noto Sans CJK SC', sans-serif"

    ns_attrs = "".join(f' xmlns:{pfx}="{escape(uri)}"' for pfx, uri in sorted(extra_ns.items()))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}"{ns_attrs} '
        f'width="{width_mm}mm" height="{height_mm}mm" '
        f'viewBox="0 0 {master_w} {master_h}" version="1.1">',
        '  <g id="layer-background" data-layer="background">',
        f'    <rect id="canvas-bg" x="0" y="0" width="{master_w}" height="{master_h}" fill="#FFFFFF"/>',
        "  </g>",
    ]

    if title:
        lines.append('  <g id="layer-master-title" data-layer="titles-panels">')
        lines.append(
            f'    <text id="master-title" x="{round(master_w / 2.0, 1)}" y="{round(margin + 20, 1)}" '
            f'text-anchor="middle" font-family="{escape(font_family)}" font-size="18" font-weight="700" '
            f'fill="#0F172A">{escape(title)}</text>'
        )
        lines.append("  </g>")

    manifest_panels: List[Dict[str, Any]] = []
    cur_y = margin + title_h
    for r in range(rows):
        rh = row_heights[r]
        for c in range(cols):
            idx = r * cols + c
            if idx >= len(parsed):
                break
            it = parsed[idx]
            px = round(margin + c * (col_unit_w + gap), 1)
            py = round(cur_y + label_h, 1)
            scale = col_unit_w / it["orig_w"]
            ph = round(it["orig_h"] * scale, 1)
            vb_nums = [float(v) for v in it["viewBox"].split()]
            vbx, vby = (vb_nums[0], vb_nums[1]) if len(vb_nums) == 4 else (0.0, 0.0)
            pid = f"panel-{re.sub(r'[^A-Za-z0-9]+', '_', it['panel_label']) or idx + 1}"

            lines.append(
                f'  <g id="{pid}" data-layer="panel" data-panel-label="{escape(it["panel_label"])}" '
                f'data-source-ref="{escape(it["source_svg"])}">'
            )
            lines.append(
                f'    <text id="{pid}-tag" x="{px}" y="{round(cur_y + 16, 1)}" '
                f'font-family="{escape(font_family)}" font-size="18" font-weight="700" '
                f'fill="#0F172A">{escape(it["panel_label"])}</text>'
            )
            inner_tf = f"translate({px},{py}) scale({scale:.6f})" + (f" translate({-vbx},{-vby})" if (vbx or vby) else "")
            lines.append(f'    <g id="{pid}-content" transform="{inner_tf}">')
            lines.append(it["inner"])
            lines.append("    </g>")
            lines.append("  </g>")

            manifest_panels.append(
                {
                    "panel_label": it["panel_label"],
                    "panel_id": pid,
                    "source_svg": it["source_svg"],
                    "placement": {"x": px, "y": py, "width": col_unit_w, "height": ph},
                }
            )
        cur_y += rh + gap

    lines.append("</svg>")
    manifest = {
        "schema_version": "1.0.0",
        "width_mm": width_mm,
        "height_mm": height_mm,
        "viewBox": [0, 0, master_w, master_h],
        "cols": cols,
        "rows": rows,
        "panels": manifest_panels,
    }
    return "\n".join(lines) + "\n", manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Compose multiple editable SVGs into one multi-panel figure.")
    parser.add_argument(
        "--panel",
        action="append",
        required=True,
        help="Panel entry in 'LABEL:PATH' format (e.g. 'a:/app/output/schematic.svg'), repeatable",
    )
    parser.add_argument("--cols", type=int, default=2, help="Number of columns (default: 2)")
    parser.add_argument("--preset", default="nature_double", help="Journal preset for physical width_mm")
    parser.add_argument("--width-mm", type=float, default=0.0, help="Explicit width in mm (overrides preset)")
    parser.add_argument("--title", default="", help="Optional overall figure title")
    parser.add_argument("--out-svg", required=True, help="Output combined editable SVG path")
    parser.add_argument("--out-manifest", default="", help="Optional manifest JSON output path")
    args = parser.parse_args()

    panels: List[Tuple[str, Path]] = []
    for raw in args.panel:
        if ":" not in raw:
            raise ValueError(f"Expected 'LABEL:PATH' format, got: {raw}")
        lbl, pth = raw.split(":", 1)
        p = Path(pth)
        if not p.exists():
            raise FileNotFoundError(f"Panel SVG not found: {p}")
        panels.append((lbl.strip(), p))

    refs_dir = Path(__file__).resolve().parent.parent / "references"
    presets_file = (
        next((refs_dir / fn for fn in ("chart_presets.json", "ga_presets.json", "apparatus_presets.json", "pathway_presets.json", "journal_presets.json") if (refs_dir / fn).exists()), refs_dir / "chart_presets.json")
    )
    width_mm = args.width_mm if args.width_mm > 0 else load_preset_width(args.preset, presets_file)

    svg_doc, manifest = compose_panels(panels, cols=args.cols, width_mm=width_mm, title=args.title)
    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_doc, encoding="utf-8")

    if args.out_manifest:
        mp = Path(args.out_manifest)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({"status": "ok", "svg": str(out_svg), **manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
