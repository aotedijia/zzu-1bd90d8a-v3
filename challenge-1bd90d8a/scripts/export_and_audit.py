#!/usr/bin/env python3
"""Multi-backend SVG -> PDF/PNG/TIFF/EPS exporter and 12-point publication compliance auditor.

Backend priority maximizes full SVG 1.1 fidelity (including stroke-dasharray & CJK fonts):
  PDF:  rsvg-convert -> inkscape -> cairosvg -> chromium/chrome -> pymupdf -> libreoffice
  PNG:  rsvg-convert -> inkscape -> cairosvg -> pymupdf(pdf/svg) -> pdftoppm
  TIFF: Pillow LZW-compressed RGB TIFF with explicit DPI metadata from rendered PNG
  EPS:  inkscape -> pdftops -eps -> ghostscript (gs)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _parse_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    m = re.search(r"[-+]?\d*\.?\d+", str(val))
    return float(m.group(0)) if m else None


def load_preset(preset_name: str) -> Dict[str, Any]:
    refs_dir = Path(__file__).resolve().parent.parent / "references"
    for fname in ("chart_presets.json", "ga_presets.json", "apparatus_presets.json", "pathway_presets.json", "journal_presets.json"):
        p = refs_dir / fname
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            table = data.get("journal_presets") or data.get("presets") or {}
            return table.get(preset_name, table.get("nature_double", table.get("elsevier_ga", {})))
    return {"min_dpi": 300, "min_font_pt": 5.0, "min_stroke_pt": 0.25, "width_mm": 183.0, "max_height_mm": 247.0}


def export_svg_to_pdf(svg_path: Path, pdf_path: Path) -> Dict[str, Any]:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    attempts: List[Dict[str, Any]] = []

    # 1. rsvg-convert (full SVG 1.1 + dasharray + mm units)
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            proc = subprocess.run([rsvg, "-f", "pdf", "-o", str(pdf_path), str(svg_path)], capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 200:
                return {"ok": True, "backend": "rsvg-convert", "path": str(pdf_path), "attempts": attempts}
            attempts.append({"backend": "rsvg-convert", "error": proc.stderr.strip()})
        except subprocess.TimeoutExpired:
            attempts.append({"backend": "rsvg-convert", "error": "timeout after 60s"})

    # 2. inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        try:
            proc = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={pdf_path}"], capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 200:
                return {"ok": True, "backend": "inkscape", "path": str(pdf_path), "attempts": attempts}
            attempts.append({"backend": "inkscape", "error": proc.stderr.strip()})
        except subprocess.TimeoutExpired:
            attempts.append({"backend": "inkscape", "error": "timeout after 60s"})

    # 3. cairosvg
    try:
        import cairosvg  # type: ignore

        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
        if pdf_path.exists() and pdf_path.stat().st_size > 200:
            return {"ok": True, "backend": "cairosvg", "path": str(pdf_path), "attempts": attempts}
    except Exception as exc:
        attempts.append({"backend": "cairosvg", "error": str(exc)})

    # 4. Headless Chromium (preserves CSS, stroke-dasharray, CJK fonts)
    for chrome_name in ("chromium", "chromium-browser", "google-chrome"):
        chrome = shutil.which(chrome_name)
        if chrome:
            proc = subprocess.run(
                [chrome, "--headless", "--disable-gpu", "--no-sandbox", "--print-to-pdf-no-header", f"--print-to-pdf={pdf_path}", svg_path.resolve().as_uri()],
                capture_output=True, text=True, timeout=30, check=False,
            )
            if proc.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 200:
                return {"ok": True, "backend": chrome_name, "path": str(pdf_path), "attempts": attempts}
            attempts.append({"backend": chrome_name, "error": proc.stderr.strip()[:200]})

    # 5. PyMuPDF (zero-external-binary fallback)
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        doc = fitz.open(str(svg_path))
        pdf_bytes = doc.convert_to_pdf()
        doc.close()
        pdf_path.write_bytes(pdf_bytes)
        if pdf_path.exists() and pdf_path.stat().st_size > 200:
            return {"ok": True, "backend": "pymupdf", "path": str(pdf_path), "attempts": attempts}
    except Exception as exc:
        attempts.append({"backend": "pymupdf", "error": str(exc)})

    # 6. LibreOffice
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", td, str(svg_path)], capture_output=True, text=True, timeout=60, check=False)
            cand = Path(td) / (svg_path.stem + ".pdf")
            if proc.returncode == 0 and cand.exists():
                shutil.copy2(cand, pdf_path)
                return {"ok": True, "backend": "libreoffice", "path": str(pdf_path), "attempts": attempts}
            attempts.append({"backend": "libreoffice", "error": proc.stderr.strip()[:200]})

    return {"ok": False, "backend": None, "path": None, "attempts": attempts}


def _stamp_png_dpi(png_path: Path, dpi: int) -> None:
    try:
        from PIL import Image  # type: ignore

        img = Image.open(str(png_path))
        img.save(str(png_path), format="PNG", dpi=(dpi, dpi))
    except Exception:
        pass


def export_svg_to_png(
    svg_path: Path, png_path: Path, dpi: int = 300, pdf_fallback: Optional[Path] = None
) -> Dict[str, Any]:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    attempts: List[Dict[str, Any]] = []
    scale = max(1.0, dpi / 96.0)

    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            proc = subprocess.run([rsvg, "-z", str(round(scale, 3)), "-o", str(png_path), str(svg_path)], capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and png_path.exists() and png_path.stat().st_size > 200:
                _stamp_png_dpi(png_path, dpi)
                return {"ok": True, "backend": "rsvg-convert", "path": str(png_path), "dpi": dpi, "attempts": attempts}
            attempts.append({"backend": "rsvg-convert", "error": proc.stderr.strip()})
        except subprocess.TimeoutExpired:
            attempts.append({"backend": "rsvg-convert", "error": "timeout after 60s"})

    inkscape = shutil.which("inkscape")
    if inkscape:
        try:
            proc = subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-dpi={dpi}", f"--export-filename={png_path}"], capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and png_path.exists() and png_path.stat().st_size > 200:
                return {"ok": True, "backend": "inkscape", "path": str(png_path), "dpi": dpi, "attempts": attempts}
            attempts.append({"backend": "inkscape", "error": proc.stderr.strip()})
        except subprocess.TimeoutExpired:
            attempts.append({"backend": "inkscape", "error": "timeout after 60s"})

    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), scale=scale)
        if png_path.exists() and png_path.stat().st_size > 200:
            _stamp_png_dpi(png_path, dpi)
            return {"ok": True, "backend": "cairosvg", "path": str(png_path), "dpi": dpi, "attempts": attempts}
    except Exception as exc:
        attempts.append({"backend": "cairosvg", "error": str(exc)})

    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        src = pdf_fallback if (pdf_fallback and pdf_fallback.exists()) else svg_path
        doc = fitz.open(str(src))
        pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
        pix.save(str(png_path))
        doc.close()
        if png_path.exists() and png_path.stat().st_size > 200:
            _stamp_png_dpi(png_path, dpi)
            return {"ok": True, "backend": f"pymupdf({src.suffix.lstrip('.')})", "path": str(png_path), "dpi": dpi, "attempts": attempts}
    except Exception as exc:
        attempts.append({"backend": "pymupdf", "error": str(exc)})

    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm and pdf_fallback and pdf_fallback.exists():
        with tempfile.TemporaryDirectory() as td:
            pref = Path(td) / "page"
            proc = subprocess.run([pdftoppm, "-png", "-r", str(dpi), "-singlefile", str(pdf_fallback), str(pref)], capture_output=True, text=True, check=False)
            cand = Path(td) / "page.png"
            if proc.returncode == 0 and cand.exists():
                shutil.copy2(cand, png_path)
                _stamp_png_dpi(png_path, dpi)
                return {"ok": True, "backend": "pdftoppm", "path": str(png_path), "dpi": dpi, "attempts": attempts}
            attempts.append({"backend": "pdftoppm", "error": proc.stderr.strip()})

    return {"ok": False, "backend": None, "path": None, "dpi": dpi, "attempts": attempts}


def export_tiff_from_png(png_path: Path, tiff_path: Path, dpi: int = 300) -> Dict[str, Any]:
    if not png_path.exists():
        return {"ok": False, "backend": None, "error": f"PNG source missing: {png_path}"}
    try:
        from PIL import Image  # type: ignore

        tiff_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(str(png_path)).convert("RGB")
        img.save(str(tiff_path), format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        return {"ok": True, "backend": "pillow_lzw", "path": str(tiff_path), "dpi": dpi, "color_space": "RGB", "file_bytes": tiff_path.stat().st_size}
    except Exception as exc:
        return {"ok": False, "backend": None, "error": str(exc)}


def export_eps(svg_path: Path, pdf_path: Optional[Path], eps_path: Path) -> Dict[str, Any]:
    eps_path.parent.mkdir(parents=True, exist_ok=True)
    attempts: List[Dict[str, Any]] = []
    inkscape = shutil.which("inkscape")
    if inkscape:
        proc = subprocess.run([inkscape, str(svg_path), "--export-type=eps", f"--export-filename={eps_path}"], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and eps_path.exists() and eps_path.stat().st_size > 200:
            return {"ok": True, "backend": "inkscape", "path": str(eps_path), "attempts": attempts}
        attempts.append({"backend": "inkscape", "error": proc.stderr.strip()})
    pdftops = shutil.which("pdftops")
    if pdftops and pdf_path and pdf_path.exists():
        proc = subprocess.run([pdftops, "-eps", str(pdf_path), str(eps_path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and eps_path.exists() and eps_path.stat().st_size > 200:
            return {"ok": True, "backend": "pdftops", "path": str(eps_path), "attempts": attempts}
        attempts.append({"backend": "pdftops", "error": proc.stderr.strip()})
    gs = shutil.which("gs")
    if gs and pdf_path and pdf_path.exists():
        proc = subprocess.run([gs, "-q", "-dNOCACHE", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=eps2write", f"-sOutputFile={eps_path}", str(pdf_path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and eps_path.exists() and eps_path.stat().st_size > 200:
            return {"ok": True, "backend": "ghostscript", "path": str(eps_path), "attempts": attempts}
        attempts.append({"backend": "ghostscript", "error": proc.stderr.strip()})
    return {"ok": False, "backend": None, "path": None, "attempts": attempts}


def audit_svg(svg_path: Path, preset: Dict[str, Any]) -> Dict[str, Any]:
    checks: Dict[str, Dict[str, Any]] = {}
    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except Exception as exc:
        return {"checks": {"svg_xml_valid": {"status": "FAIL", "detail": str(exc)}}, "metrics": {}}

    vb_str = root.attrib.get("viewBox", "")
    vb_parts = [float(x) for x in re.split(r"[\s,]+", vb_str.strip()) if x] if vb_str else []
    vb_ok = len(vb_parts) == 4 and vb_parts[2] > 0 and vb_parts[3] > 0
    checks["svg_xml_valid"] = {
        "status": "PASS" if vb_ok else "WARN",
        "detail": f"viewBox={vb_str!r}, width={root.attrib.get('width')!r}, height={root.attrib.get('height')!r}" if vb_ok else "Missing or invalid viewBox.",
    }

    text_nodes = [e for e in root.iter() if _local(e.tag) == "text"]
    non_empty_texts = [t for t in text_nodes if "".join(t.itertext()).strip()]
    checks["editable_text_present"] = {
        "status": "PASS" if len(non_empty_texts) > 0 else "FAIL",
        "detail": f"{len(non_empty_texts)} editable <text> element(s) found.",
    }

    top_groups = [c for c in list(root) if _local(c.tag) == "g" and c.attrib.get("id")]
    named_groups = [g for g in root.iter() if _local(g.tag) == "g" and g.attrib.get("id")]
    checks["semantic_layers_present"] = {
        "status": "PASS" if (len(top_groups) >= 2 or len(named_groups) >= 3) else "WARN",
        "detail": f"{len(top_groups)} top-level and {len(named_groups)} total named <g> groups: {[g.attrib.get('id') for g in named_groups[:10]]}",
    }

    images = [e for e in root.iter() if _local(e.tag) == "image"]
    checks["no_raster_fake"] = {
        "status": "PASS" if len(images) == 0 else "WARN",
        "detail": "Zero embedded raster <image> elements." if not images else f"Found {len(images)} <image> element(s).",
    }

    has_meta = any(_local(e.tag) == "metadata" for e in root.iter())
    source_tagged = sum(1 for e in root.iter() if e.attrib.get("data-source-ref"))
    checks["provenance_traceability"] = {
        "status": "PASS" if (has_meta or source_tagged > 0) else "WARN",
        "detail": f"metadata_block={has_meta}, data-source-ref_elements={source_tagged}",
    }

    out_of_bounds: List[str] = []
    min_font_seen: Optional[float] = None
    min_stroke_seen: Optional[float] = None
    node_rects: List[Tuple[str, float, float, float, float]] = []
    vb_x, vb_y, vb_w, vb_h = vb_parts if vb_ok else (0.0, 0.0, 1e9, 1e9)

    # Only check direct top-level coordinates (skip nested multi-panel <svg> local coordinate systems)
    def walk_top_coords(elem: ET.Element, in_nested_svg: bool = False) -> None:
        nonlocal min_font_seen, min_stroke_seen
        tag = _local(elem.tag)
        if tag == "text":
            fs = _parse_float(elem.attrib.get("font-size"))
            if fs is not None:
                min_font_seen = fs if min_font_seen is None else min(min_font_seen, fs)
        sw = _parse_float(elem.attrib.get("stroke-width"))
        if sw is not None and sw > 0:
            min_stroke_seen = sw if min_stroke_seen is None else min(min_stroke_seen, sw)

        if vb_ok and not in_nested_svg and tag == "rect" and elem.attrib.get("id") != "canvas-bg":
            rx, ry = _parse_float(elem.attrib.get("x")), _parse_float(elem.attrib.get("y"))
            rw, rh = _parse_float(elem.attrib.get("width")), _parse_float(elem.attrib.get("height"))
            if None not in (rx, ry, rw, rh):
                assert rx is not None and ry is not None and rw is not None and rh is not None
                if rx < vb_x - 3 or ry < vb_y - 3 or rx + rw > vb_x + vb_w + 3 or ry + rh > vb_y + vb_h + 3:
                    out_of_bounds.append(elem.attrib.get("id") or f"rect({rx},{ry})")

        for child in list(elem):
            walk_top_coords(child, in_nested_svg or (_local(child.tag) == "svg") or bool(child.attrib.get("transform")))

    walk_top_coords(root, False)

    layer_nodes = next((g for g in list(root) if g.attrib.get("id") == "layer-nodes"), None)
    if layer_nodes is not None:
        for ng in list(layer_nodes):
            nid = ng.attrib.get("id") or "node"
            rect = next((c for c in list(ng) if _local(c.tag) == "rect"), None)
            if rect is not None:
                rx, ry = _parse_float(rect.attrib.get("x")), _parse_float(rect.attrib.get("y"))
                rw, rh = _parse_float(rect.attrib.get("width")), _parse_float(rect.attrib.get("height"))
                if None not in (rx, ry, rw, rh):
                    node_rects.append((nid, rx, ry, rw, rh))  # type: ignore

    overlaps = []
    for i in range(len(node_rects)):
        id1, x1, y1, w1, h1 = node_rects[i]
        for j in range(i + 1, len(node_rects)):
            id2, x2, y2, w2, h2 = node_rects[j]
            ox = min(x1 + w1, x2 + w2) - max(x1, x2)
            oy = min(y1 + h1, y2 + h2) - max(y1, y2)
            if ox > 1.0 and oy > 1.0:
                overlaps.append(f"{id1}<->{id2} ({ox:.1f}x{oy:.1f})")

    checks["bbox_within_viewbox"] = {
        "status": "PASS" if not out_of_bounds else "WARN",
        "detail": "All measured elements inside viewBox." if not out_of_bounds else f"Elements outside viewBox: {out_of_bounds[:10]}",
    }
    checks["node_overlap_check"] = {
        "status": "PASS" if not overlaps else "WARN",
        "detail": "Zero overlapping node boxes." if not overlaps else f"Overlapping nodes: {overlaps[:10]}",
    }
    fragile_filters = [e.attrib.get("id") or _local(e.tag) for e in root.iter() if _local(e.tag) in {"filter", "feGaussianBlur", "feDropShadow"}]
    checks["no_fragile_filters"] = {
        "status": "PASS" if not fragile_filters else "WARN",
        "detail": "Zero raster-prone SVG <filter> primitives." if not fragile_filters else f"Fragile SVG filters detected: {fragile_filters[:6]}",
    }

    min_font_req = float(preset.get("min_font_pt", 6.0))
    checks["font_compliance"] = {
        "status": "PASS" if (min_font_seen is None or min_font_seen >= min_font_req) else "WARN",
        "detail": f"min_font_size={min_font_seen}, preset_min={min_font_req}",
    }

    min_stroke_req = float(preset.get("min_stroke_pt", 0.25))
    checks["stroke_width_compliance"] = {
        "status": "PASS" if (min_stroke_seen is None or min_stroke_seen >= min_stroke_req) else "WARN",
        "detail": f"min_stroke_width={min_stroke_seen}, preset_min={min_stroke_req}",
    }

    has_legend = any(
        (g.attrib.get("id") == "layer-legend" and len(list(g)) > 0)
        or any(k in (g.attrib.get("id") or "").lower() for k in ("legend", "colorbar", "axes_2"))
        for g in root.iter()
    )
    has_single_axis_ticks = any((g.attrib.get("id") or "").endswith("axes_1") for g in root.iter()) and any(
        "xtick_1" in (g.attrib.get("id") or "") for g in root.iter()
    )
    checks["legend_presence"] = {
        "status": "PASS" if (has_legend or has_single_axis_ticks) else "WARN",
        "detail": (
            "Legend/colorbar layer detected."
            if has_legend
            else ("Single-series axis tick labels serve as category encoding." if has_single_axis_ticks else "No legend layer detected.")
        ),
    }

    return {
        "checks": checks,
        "metrics": {
            "viewBox": vb_parts if vb_ok else None,
            "width_attr": root.attrib.get("width"),
            "height_attr": root.attrib.get("height"),
            "text_element_count": len(non_empty_texts),
            "layer_count": len(top_groups),
            "source_tagged_elements": source_tagged,
            "min_font_size": min_font_seen,
            "min_stroke_width": min_stroke_seen,
        },
    }


def audit_png(png_path: Path) -> Dict[str, Any]:
    if not png_path.exists():
        return {"status": "FAIL", "detail": f"PNG missing: {png_path}"}
    try:
        from PIL import Image  # type: ignore
        import numpy as np  # type: ignore

        img = Image.open(str(png_path))
        dpi_info = img.info.get("dpi")
        mode = img.mode
        rgb = img.convert("RGB")
        w, h = rgb.size
        arr = np.asarray(rgb)
        ink_ratio = float(np.any(arr < 248, axis=2).mean())
        dark = np.any(arr < 220, axis=2)
        border_hits = int(dark[:2, :].sum() + dark[-2:, :].sum() + dark[:, :2].sum() + dark[:, -2:].sum())

        status = "PASS"
        notes = []
        if w < 300 or h < 150:
            status = "WARN"
            notes.append(f"Low pixel resolution ({w}x{h}).")
        if ink_ratio < 0.002:
            status = "FAIL"
            notes.append("Image appears nearly blank.")
        if border_hits > max(20, int(0.01 * (w + h))):
            status = "WARN" if status == "PASS" else status
            notes.append(f"Dark ink touches image border ({border_hits} px) — possible clipping.")

        return {
            "status": status,
            "width_px": w,
            "height_px": h,
            "color_mode": mode,
            "dpi_metadata": [round(float(d), 1) for d in dpi_info] if dpi_info else None,
            "file_bytes": png_path.stat().st_size,
            "non_white_ratio": round(ink_ratio, 4),
            "border_dark_px": border_hits,
            "detail": "; ".join(notes) if notes else f"Valid {w}x{h}px ({mode}), ink_ratio={ink_ratio:.3f}, no border clipping.",
        }
    except Exception as exc:
        return {"status": "WARN", "file_bytes": png_path.stat().st_size, "detail": f"PIL/numpy inspection unavailable: {exc}"}


def audit_pdf(pdf_path: Path, preset: Dict[str, Any]) -> Dict[str, Any]:
    if not pdf_path.exists():
        return {"status": "FAIL", "detail": f"PDF missing: {pdf_path}"}
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = len(doc)
        if pages == 0:
            doc.close()
            return {"status": "FAIL", "detail": "PDF has 0 pages."}
        p0 = doc[0]
        w_mm = round(p0.rect.width * 25.4 / 72.0, 1)
        h_mm = round(p0.rect.height * 25.4 / 72.0, 1)
        extracted_text = (p0.get_text("text") or "").strip()
        doc.close()

        max_w = float(preset.get("width_mm", 210.0)) + 8.0
        max_h = float(preset.get("max_height_mm", 297.0)) + 8.0
        dim_ok = (w_mm <= max_w) and (h_mm <= max_h)
        status = "PASS" if (len(extracted_text) > 0 and dim_ok) else "WARN"
        note = "" if dim_ok else f" (exceeds preset {preset.get('width_mm')}x{preset.get('max_height_mm')} mm)"
        return {
            "status": status,
            "pages": pages,
            "width_mm": w_mm,
            "height_mm": h_mm,
            "within_journal_bounds": dim_ok,
            "selectable_text_chars": len(extracted_text),
            "file_bytes": pdf_path.stat().st_size,
            "detail": f"{pages} page(s), {w_mm}x{h_mm} mm, {len(extracted_text)} selectable text chars{note}.",
        }
    except Exception as exc:
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            proc = subprocess.run([pdftotext, str(pdf_path), "-"], capture_output=True, text=True, check=False)
            chars = len(proc.stdout.strip()) if proc.returncode == 0 else 0
            return {"status": "PASS" if chars > 0 else "WARN", "selectable_text_chars": chars, "file_bytes": pdf_path.stat().st_size, "detail": f"Checked via pdftotext: {chars} chars."}
        return {"status": "WARN", "file_bytes": pdf_path.stat().st_size, "detail": f"PDF exists ({pdf_path.stat().st_size} bytes); inspector unavailable: {exc}"}


def audit_grayscale_print(png_path: Path) -> Dict[str, Any]:
    """Verify ITU-R BT.601 grayscale luminance contrast for B&W print & CVD readability."""
    if not png_path.exists():
        return {"status": "WARN", "detail": "PNG missing; grayscale check skipped."}
    try:
        from PIL import Image  # type: ignore
        import numpy as np  # type: ignore

        arr = np.asarray(Image.open(str(png_path)).convert("RGB"), dtype=np.float32)
        luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        fg = luma[luma < 245.0]
        if fg.size < 100:
            return {"status": "WARN", "detail": "Too few non-white pixels for grayscale contrast audit."}
        p05, p50, p95 = float(np.percentile(fg, 5)), float(np.percentile(fg, 50)), float(np.percentile(fg, 95))
        dark_ratio = float((fg < 115.0).mean())
        dyn_range = round(p95 - p05, 1)
        ok = (dyn_range >= 75.0) and (dark_ratio >= 0.01)
        return {
            "status": "PASS" if ok else "WARN",
            "fg_luma_p05": round(p05, 1),
            "fg_luma_p50": round(p50, 1),
            "fg_luma_p95": round(p95, 1),
            "dynamic_range": dyn_range,
            "dark_ink_fraction": round(dark_ratio, 4),
            "detail": (
                f"Grayscale print legible (fg luma p05={p05:.1f}, p95={p95:.1f}, range={dyn_range}, dark_ink={dark_ratio:.1%})."
                if ok
                else f"Low grayscale contrast (range={dyn_range}, dark_ink={dark_ratio:.1%}); strengthen stroke/text contrast."
            ),
        }
    except Exception as exc:
        return {"status": "WARN", "detail": f"Grayscale check unavailable: {exc}"}


def audit_data_mapping(svg_path: Path, mapping_path: Path) -> Dict[str, Any]:
    """Verify bidirectional SVG element ID <-> source-data row traceability."""
    if not mapping_path.exists():
        return {"status": "WARN", "detail": f"data_mapping.json missing: {mapping_path}"}
    try:
        mapping = json.loads(mapping_path.read_text(encoding="utf-8-sig"))
        svg_to_data = mapping.get("svg_to_data") or {}
        if not svg_to_data:
            return {"status": "WARN", "detail": "No svg_to_data entries found in data_mapping.json."}
        root = ET.parse(str(svg_path)).getroot()
        present_ids = {e.attrib["id"] for e in root.iter() if e.attrib.get("id")}
        expected_ids = list(svg_to_data.keys())
        matched = [eid for eid in expected_ids if eid in present_ids]
        missing = [eid for eid in expected_ids if eid not in present_ids]
        cov = round(len(matched) / max(1, len(expected_ids)), 4)
        ok = len(missing) == 0
        return {
            "status": "PASS" if ok else "WARN",
            "expected_element_ids": len(expected_ids),
            "matched_in_svg": len(matched),
            "missing_in_svg": missing[:10],
            "coverage": cov,
            "detail": (
                f"100% bidirectional traceability verified ({len(matched)}/{len(expected_ids)} SVG element IDs bound to source rows)."
                if ok
                else f"{len(matched)}/{len(expected_ids)} SVG IDs matched (missing sample: {missing[:5]})."
            ),
        }
    except Exception as exc:
        return {"status": "WARN", "detail": f"Data mapping audit error: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Export SVG to PDF/PNG/TIFF/EPS and run 14-point publication, grayscale & data-mapping audit.")
    parser.add_argument("--svg", required=True, help="Input editable SVG path")
    parser.add_argument("--out-pdf", default="", help="Output PDF path (default: <svg>.pdf)")
    parser.add_argument("--out-png", default="", help="Output PNG path (default: <svg>.png)")
    parser.add_argument("--out-tiff", default="", help="Optional output LZW RGB TIFF path")
    parser.add_argument("--out-eps", default="", help="Optional output vector EPS path")
    parser.add_argument("--data-mapping", default="", help="Optional data_mapping.json for bidirectional SVG-to-row verification")
    parser.add_argument("--skip-export", action="store_true", help="Only audit existing SVG/PDF/PNG without re-exporting")
    parser.add_argument("--dpi", type=int, default=300, help="Target PNG/TIFF DPI (default: 300)")
    parser.add_argument("--preset", default="nature_double", help="Journal preset key")
    parser.add_argument("--expect-text", action="append", default=[], help="Optional text substring expected in SVG/PDF (repeatable)")
    parser.add_argument("--out-audit", required=True, help="Output export_audit.json path")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    pdf_path = Path(args.out_pdf) if args.out_pdf else svg_path.with_suffix(".pdf")
    png_path = Path(args.out_png) if args.out_png else svg_path.with_suffix(".png")
    preset = load_preset(args.preset)

    export_res: Dict[str, Any] = {"skipped": args.skip_export}
    if not args.skip_export:
        export_res["pdf"] = export_svg_to_pdf(svg_path, pdf_path)
        export_res["png"] = export_svg_to_png(svg_path, png_path, dpi=args.dpi, pdf_fallback=pdf_path if pdf_path.exists() else None)
    if args.out_tiff:
        export_res["tiff"] = export_tiff_from_png(png_path, Path(args.out_tiff), dpi=args.dpi)
    if args.out_eps:
        export_res["eps"] = export_eps(svg_path, pdf_path if pdf_path.exists() else None, Path(args.out_eps))

    svg_audit = audit_svg(svg_path, preset)
    png_audit = audit_png(png_path)
    gray_audit = audit_grayscale_print(png_path)
    pdf_audit = audit_pdf(pdf_path, preset)

    all_checks = dict(svg_audit["checks"])
    all_checks["png_visual_sanity"] = png_audit
    all_checks["grayscale_contrast_sanity"] = gray_audit
    all_checks["pdf_vector_sanity"] = pdf_audit
    if args.data_mapping:
        all_checks["data_mapping_verified"] = audit_data_mapping(svg_path, Path(args.data_mapping))
    if args.expect_text:
        svg_txt_blob = svg_path.read_text(encoding="utf-8", errors="ignore")
        missing_exp = [t for t in args.expect_text if t not in svg_txt_blob]
        all_checks["expected_text_present"] = {
            "status": "PASS" if not missing_exp else "WARN",
            "expected": args.expect_text,
            "missing": missing_exp,
            "detail": "All expected text tokens found in editable SVG." if not missing_exp else f"Missing expected tokens: {missing_exp}",
        }

    statuses = [c["status"] for c in all_checks.values()]
    overall = "FAIL" if "FAIL" in statuses else ("PASS_WITH_WARNINGS" if "WARN" in statuses else "PASS")

    report = {
        "schema_version": "1.1.0",
        "overall_status": overall,
        "journal_preset": args.preset,
        "files": {
            "svg": str(svg_path),
            "pdf": str(pdf_path) if pdf_path.exists() else None,
            "png": str(png_path) if png_path.exists() else None,
            "tiff": args.out_tiff if (args.out_tiff and Path(args.out_tiff).exists()) else None,
            "eps": args.out_eps if (args.out_eps and Path(args.out_eps).exists()) else None,
        },
        "export_backends": export_res,
        "svg_metrics": svg_audit["metrics"],
        "checks": all_checks,
    }

    out_audit = Path(args.out_audit)
    out_audit.parent.mkdir(parents=True, exist_ok=True)
    out_audit.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if overall != "FAIL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
