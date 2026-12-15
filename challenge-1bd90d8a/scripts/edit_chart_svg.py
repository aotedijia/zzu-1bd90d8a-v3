#!/usr/bin/env python3
"""Source-preserving SVG DOM editor for scientific data charts & schematics.

Preserves untouched layers, element IDs, and external namespaces (xlink, inkscape,
sodipodi, rdf, cc, dc) while applying atomic edits and writing a verifiable change_log.json.

Supported operations:
  update_text, replace_text, recolor_series, add_significance_bracket, add_annotation,
  sync_legend, set_background, update_style, update_attr, translate_element,
  remove_element, update_viewbox.
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


SVG_NS = "http://www.w3.org/2000/svg"
KNOWN_NAMESPACES = {
    "": SVG_NS,
    "xlink": "http://www.w3.org/1999/xlink",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
    "dc": "http://purl.org/dc/elements/1.1/",
    "cc": "http://creativecommons.org/ns#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
}
for _pfx, _uri in KNOWN_NAMESPACES.items():
    ET.register_namespace(_pfx, _uri)


def _q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_by_id(root: ET.Element, target_id: str) -> Optional[ET.Element]:
    for elem in root.iter():
        if elem.attrib.get("id") == target_id:
            return elem
    return None


def _find_parent(root: ET.Element, child: ET.Element) -> Optional[ET.Element]:
    for elem in root.iter():
        if child in list(elem):
            return elem
    return None


def _get_text(elem: ET.Element) -> str:
    tspans = [c for c in elem if _local(c.tag) == "tspan"]
    if tspans:
        return "\n".join((t.text or "") for t in tspans)
    return "".join(elem.itertext())


def _set_text(elem: ET.Element, new_text: str) -> None:
    tspans = [c for c in elem if _local(c.tag) == "tspan"]
    lines = new_text.split("\n")
    if tspans and len(lines) == 1 and len(tspans) == 1:
        tspans[0].text = lines[0]
        return
    if tspans:
        first_attrib = dict(tspans[0].attrib)
        x_val = first_attrib.get("x") or elem.attrib.get("x", "0")
        y_val = first_attrib.get("y")
        style_val = first_attrib.get("style")
        for c in list(elem):
            if _local(c.tag) == "tspan":
                elem.remove(c)
        elem.text = None
        for i, ln in enumerate(lines):
            ts_attrs: Dict[str, str] = {"x": x_val}
            if i == 0 and y_val is not None:
                ts_attrs["y"] = y_val
            else:
                ts_attrs["dy"] = "0" if i == 0 else "14"
            if style_val:
                ts_attrs["style"] = style_val
            ts = ET.SubElement(elem, _q("tspan"), ts_attrs)
            ts.text = ln
    else:
        elem.text = new_text


def _nearest_id(root: ET.Element, elem: ET.Element) -> Optional[str]:
    if elem.attrib.get("id"):
        return elem.attrib["id"]
    parent_map = {c: p for p in root.iter() for c in p}
    cur = parent_map.get(elem)
    while cur is not None:
        if cur.attrib.get("id"):
            return cur.attrib["id"]
        cur = parent_map.get(cur)
    return None


def _set_svg_paint_attr(elem: ET.Element, key: str, val: str) -> None:
    """Update CSS inline style property AND presentation attribute consistently."""
    st = elem.attrib.get("style", "")
    if st:
        parts = [p.strip() for p in st.split(";") if ":" in p]
        smap = {p.split(":", 1)[0].strip(): p.split(":", 1)[1].strip() for p in parts}
        if key in smap or "style" in elem.attrib:
            smap[key] = val
            elem.attrib["style"] = "; ".join(f"{k}: {v}" for k, v in smap.items())
            if key in elem.attrib:
                elem.attrib[key] = val
            return
    elem.attrib[key] = val


def _elem_c14n(elem: ET.Element) -> str:
    raw = ET.tostring(elem, encoding="unicode")
    try:
        return ET.canonicalize(raw)
    except Exception:
        return raw


def _ensure_layer(root: ET.Element, layer_id: str) -> ET.Element:
    found = _find_by_id(root, layer_id)
    if found is not None:
        return found
    return ET.SubElement(root, _q("g"), {"id": layer_id, "data-layer": layer_id.replace("layer-", "")})


def _replace_color_in_elem(elem: ET.Element, old_hex: str, new_hex: str) -> bool:
    changed = False
    old_lo = old_hex.strip().lower()
    for attr in ("fill", "stroke"):
        v = elem.attrib.get(attr, "")
        if v.strip().lower() == old_lo:
            elem.attrib[attr] = new_hex
            changed = True
    st = elem.attrib.get("style", "")
    if st and old_lo in st.lower():
        new_st = re.sub(re.escape(old_hex), new_hex, st, flags=re.IGNORECASE)
        if new_st != st:
            elem.attrib["style"] = new_st
            changed = True
    return changed


def apply_edits(root: ET.Element, ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    initial_ids: Set[str] = {e.attrib["id"] for e in root.iter() if e.attrib.get("id")}
    initial_c14n: Dict[str, str] = {e.attrib["id"]: _elem_c14n(e) for e in root.iter() if e.attrib.get("id")}
    modified_ids: Set[str] = set()
    added_ids: Set[str] = set()
    removed_ids: Set[str] = set()
    records: List[Dict[str, Any]] = []

    for idx, op in enumerate(ops):
        action = str(op.get("op") or op.get("action") or "").strip().lower()
        rec: Dict[str, Any] = {"index": idx, "op": action, "status": "applied", "reason": op.get("reason", "")}

        if action == "update_text":
            tid = str(op.get("target_id") or "")
            target = _find_by_id(root, tid)
            if target is not None and _local(target.tag) != "text":
                inner = next((e for e in target.iter() if _local(e.tag) == "text"), None)
                target = inner if inner is not None else _find_by_id(root, f"{tid}-label")
            if target is None:
                target = _find_by_id(root, f"{tid}-label")
            if target is None or _local(target.tag) != "text":
                rec["status"] = "failed"
                rec["error"] = f"Text target '{tid}' not found."
            else:
                rec["target_id"] = target.attrib.get("id", tid)
                rec["before"] = _get_text(target)
                _set_text(target, str(op["new_text"]))
                rec["after"] = _get_text(target)
                if rec["target_id"]:
                    modified_ids.add(rec["target_id"])

        elif action == "replace_text":
            pat, repl = str(op.get("find", "")), str(op.get("replace", ""))
            if not pat:
                rec["status"] = "failed"
                rec["error"] = "replace_text requires a non-empty 'find' string."
                records.append(rec)
                continue
            use_regex = bool(op.get("regex", False))
            scope_id = str(op.get("scope_id") or "").strip()
            search_root = _find_by_id(root, scope_id) if scope_id else root
            if search_root is None:
                rec["status"] = "failed"
                rec["error"] = f"scope_id '{scope_id}' not found."
                records.append(rec)
                continue
            hits = []
            for elem in search_root.iter():
                if _local(elem.tag) == "text":
                    cur = _get_text(elem)
                    nxt = re.sub(pat, repl, cur) if use_regex else cur.replace(pat, repl)
                    if nxt != cur:
                        _set_text(elem, nxt)
                        nid = _nearest_id(root, elem)
                        hits.append({"id": nid, "before": cur, "after": nxt})
                        if nid:
                            modified_ids.add(nid)
            if not hits:
                rec["status"] = "failed"
                rec["error"] = f"No <text> matched find={pat!r}."
            else:
                rec["before"] = [h["before"] for h in hits]
                rec["after"] = [h["after"] for h in hits]
                rec["matched_count"] = len(hits)

        elif action == "recolor_series":
            old_col = str(op.get("old_color") or "").strip()
            new_col = str(op.get("new_color") or "").strip()
            if not old_col or not new_col:
                rec["status"] = "failed"
                rec["error"] = "recolor_series requires 'old_color' and 'new_color'."
            else:
                cnt = 0
                for elem in root.iter():
                    if _replace_color_in_elem(elem, old_col, new_col):
                        cnt += 1
                        nid = _nearest_id(root, elem)
                        if nid:
                            modified_ids.add(nid)
                if cnt == 0:
                    rec["status"] = "failed"
                    rec["error"] = f"No SVG element matched color '{old_col}'."
                else:
                    rec["before"] = old_col
                    rec["after"] = new_col
                    rec["matched_elements"] = cnt

        elif action == "add_significance_bracket":
            layer = _ensure_layer(root, op.get("layer_id", "layer-annotations"))
            bid = op.get("id") or f"sig-added-{idx + 1}"
            x1, x2, y = float(op.get("x1", 100)), float(op.get("x2", 200)), float(op.get("y", 40))
            leg = float(op.get("leg_height", 6.0))
            lbl = str(op.get("label", "***"))
            g = ET.SubElement(layer, _q("g"), {"id": bid, "data-source-ref": json.dumps(op.get("source_ref"), ensure_ascii=False) if op.get("source_ref") else ""})
            ET.SubElement(g, _q("path"), {"d": f"M {x1} {y + leg} L {x1} {y} L {x2} {y} L {x2} {y + leg}", "fill": "none", "stroke": "#0F172A", "stroke-width": "1.2"})
            t = ET.SubElement(g, _q("text"), {"id": f"{bid}-label", "x": str(round((x1 + x2) / 2.0, 1)), "y": str(round(y - 3.5, 1)), "text-anchor": "middle", "font-family": "Arial, Helvetica, sans-serif", "font-size": str(op.get("font_size", 9.5)), "font-weight": "700", "fill": "#0F172A"})
            t.text = lbl
            rec["target_id"] = bid
            rec["before"] = None
            rec["after"] = {"id": bid, "label": lbl}
            added_ids.add(bid)

        elif action == "set_background":
            bg_val = str(op.get("fill") or "none").strip()
            changed = 0
            for elem in root.iter():
                eid = elem.attrib.get("id") or ""
                if eid in {"canvas-bg", "patch_1"}:
                    if _local(elem.tag) in {"rect", "path"}:
                        elem.attrib["fill"] = bg_val
                        changed += 1
                        modified_ids.add(eid)
                    else:
                        for child in elem.iter():
                            if _local(child.tag) in {"rect", "path"}:
                                st = child.attrib.get("style", "")
                                if "fill:" in st:
                                    child.attrib["style"] = re.sub(r"fill:\s*[^;]+", f"fill: {bg_val}", st)
                                else:
                                    child.attrib["fill"] = bg_val
                                changed += 1
                                modified_ids.add(eid)
            rec["target_id"] = "background"
            rec["after"] = {"fill": bg_val, "elements_updated": changed}

        elif action == "update_style":
            target = _find_by_id(root, str(op.get("target_id") or ""))
            if target is None:
                rec["status"] = "failed"
                rec["error"] = f"Element '{op.get('target_id')}' not found."
            else:
                updates = op.get("style") or {}
                # If target is a semantic <g> wrapper, apply fill/stroke updates to its primary visual shape child too
                style_target = target
                if _local(target.tag) == "g":
                    prim = next((c for c in list(target) if _local(c.tag) in {"rect", "path", "circle", "ellipse", "polygon", "line"}), None)
                    if prim is not None:
                        style_target = prim
                rec["before"] = {k: style_target.attrib.get(k) for k in updates}
                for k, v in updates.items():
                    _set_svg_paint_attr(style_target, k, str(v))
                rec["target_id"] = op["target_id"]
                rec["after"] = updates
                modified_ids.add(op["target_id"])
                if style_target.attrib.get("id"):
                    modified_ids.add(style_target.attrib["id"])

        elif action == "update_attr":
            target = _find_by_id(root, str(op.get("target_id") or ""))
            if target is None:
                rec["status"] = "failed"
                rec["error"] = f"Element '{op.get('target_id')}' not found."
            else:
                attrs = op.get("attrs") or {}
                rec["target_id"] = op["target_id"]
                rec["before"] = {k: target.attrib.get(k) for k in attrs}
                for k, v in attrs.items():
                    if v is None:
                        target.attrib.pop(k, None)
                    else:
                        target.attrib[k] = str(v)
                rec["after"] = {k: target.attrib.get(k) for k in attrs}
                modified_ids.add(op["target_id"])

        elif action == "add_annotation":
            layer = _ensure_layer(root, op.get("layer_id", "layer-annotations"))
            aid = op.get("id") or f"ann-added-{idx + 1}"
            el = ET.SubElement(
                layer,
                _q("text"),
                {
                    "id": aid,
                    "x": str(op.get("x", 36)),
                    "y": str(op.get("y", 24)),
                    "font-family": "Arial, Helvetica, 'Liberation Sans', 'DejaVu Sans', sans-serif",
                    "font-size": str(op.get("font_size", 9.0)),
                    "fill": str(op.get("fill", "#334155")),
                    "data-source-ref": json.dumps(op.get("source_ref"), ensure_ascii=False) if op.get("source_ref") else "",
                },
            )
            el.text = str(op.get("text", ""))
            rec["target_id"] = aid
            rec["before"] = None
            rec["after"] = {"id": aid, "text": el.text}
            added_ids.add(aid)

        elif action == "sync_legend":
            items = op.get("items") or []
            before_l, after_l = [], []
            for iu in items:
                ml = iu.get("match_label")
                if not ml:
                    continue
                for te in root.iter():
                    if _local(te.tag) == "text" and _get_text(te).strip() == str(ml).strip():
                        before_l.append({"id": te.attrib.get("id"), "label": _get_text(te)})
                        if "new_label" in iu:
                            _set_text(te, str(iu["new_label"]))
                        after_l.append({"id": te.attrib.get("id"), "label": _get_text(te)})
                        if te.attrib.get("id"):
                            modified_ids.add(te.attrib["id"])
            rec["before"], rec["after"] = before_l, after_l
            if not after_l:
                rec["status"] = "failed"
                rec["error"] = "No legend label matched sync_legend items."

        elif action == "translate_element":
            target = _find_by_id(root, str(op.get("target_id") or ""))
            if target is None:
                rec["status"] = "failed"
                rec["error"] = f"Element '{op.get('target_id')}' not found."
            else:
                before = target.attrib.get("transform", "")
                new_t = f"{before} translate({float(op.get('dx', 0))},{float(op.get('dy', 0))})".strip()
                target.attrib["transform"] = new_t
                rec["target_id"] = op["target_id"]
                rec["before"], rec["after"] = before, new_t
                modified_ids.add(op["target_id"])

        elif action == "remove_element":
            target = _find_by_id(root, str(op.get("target_id") or ""))
            parent = _find_parent(root, target) if target is not None else None
            if target is None or parent is None:
                rec["status"] = "failed"
                rec["error"] = f"Cannot remove '{op.get('target_id')}'."
            else:
                rec["target_id"] = op["target_id"]
                rec["before"] = ET.tostring(target, encoding="unicode")[:400]
                rec["after"] = None
                parent.remove(target)
                removed_ids.add(op["target_id"])

        elif action == "update_viewbox":
            rec["target_id"] = "svg-root"
            rec["before"] = {k: root.attrib.get(k) for k in ("viewBox", "width", "height")}
            for k in ("viewBox", "width", "height"):
                if op.get(k):
                    root.attrib[k] = str(op[k])
            rec["after"] = {k: root.attrib.get(k) for k in ("viewBox", "width", "height")}
        else:
            rec["status"] = "failed"
            rec["error"] = f"Unsupported op '{action}'."

        records.append(rec)

    final_by_id = {e.attrib["id"]: e for e in root.iter() if e.attrib.get("id")}
    final_ids = set(final_by_id.keys())
    # Exclude ancestors of modified/added/removed elements from untouched invariant check
    parent_map = {c: p for p in root.iter() for c in p}
    touched_ancestors: Set[str] = set(modified_ids) | set(added_ids) | set(removed_ids)
    for tid in list(touched_ancestors):
        el = final_by_id.get(tid)
        cur = parent_map.get(el) if el is not None else None
        while cur is not None:
            if cur.attrib.get("id"):
                touched_ancestors.add(cur.attrib["id"])
            cur = parent_map.get(cur)
    preserved = sorted((initial_ids & final_ids) - touched_ancestors)
    untouched_changed = [pid for pid in preserved if _elem_c14n(final_by_id[pid]) != initial_c14n.get(pid)]
    return {
        "schema_version": "1.1.0",
        "source_preserving": True,
        "untouched_xml_invariant": len(untouched_changed) == 0,
        "untouched_changed_ids": untouched_changed[:10],
        "summary": {
            "total_operations": len(ops),
            "applied": sum(1 for r in records if r["status"] == "applied"),
            "failed": sum(1 for r in records if r["status"] == "failed"),
            "preserved_id_count": len(preserved),
            "modified_id_count": len(modified_ids),
            "added_id_count": len(added_ids),
            "removed_id_count": len(removed_ids),
        },
        "modified_ids": sorted(modified_ids),
        "added_ids": sorted(added_ids),
        "removed_ids": sorted(removed_ids),
        "operations": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply source-preserving edits to a scientific chart or figure SVG.")
    parser.add_argument("--input-svg", required=True)
    parser.add_argument("--ops", required=True)
    parser.add_argument("--out-svg", required=True)
    parser.add_argument("--out-changelog", required=True)
    args = parser.parse_args()

    tree = ET.parse(args.input_svg)
    root = tree.getroot()
    raw_ops = json.loads(Path(args.ops).read_text(encoding="utf-8-sig"))
    ops = raw_ops["operations"] if isinstance(raw_ops, dict) and "operations" in raw_ops else raw_ops
    changelog = apply_edits(root, ops)
    changelog["input_svg"] = args.input_svg
    changelog["output_svg"] = args.out_svg

    Path(args.out_svg).parent.mkdir(parents=True, exist_ok=True)
    tree.write(args.out_svg, encoding="utf-8", xml_declaration=True)
    Path(args.out_changelog).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_changelog).write_text(json.dumps(changelog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(changelog["summary"], ensure_ascii=False, indent=2))
    return 0 if changelog["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
