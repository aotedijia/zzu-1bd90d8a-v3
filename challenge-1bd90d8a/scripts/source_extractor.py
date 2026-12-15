#!/usr/bin/env python3
"""Universal source-faithful extractor for PDFs, tabular data, SVGs, and text/markdown files.

Never fabricates missing content; reports OCR/extraction fallbacks and exact file/page/line locations.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


UNIT_PATTERN = re.compile(
    r"\b\d+(?:\.\d+)?(?:\s*[×xX]\s*10\^?[+-]?\d+)?\s*"
    r"(?:nM|uM|µM|mM|M|ng/mL|ug/mL|µg/mL|mg/mL|mg/kg|g/L|%|°C|K|min|h|hr|hrs|s|ms|d|days|wk|weeks|nm|um|µm|mm|cm|kDa|bp|kb|Mb|Hz|kHz|V|mV|W|mW|Pa|kPa|MPa|rpm|fold|x)\b"
)


def extract_pdf(
    pdf_path: Path,
    render_pages_dir: Optional[Path] = None,
    max_pages_render: int = 12,
    enable_ocr: bool = True,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "file": str(pdf_path),
        "sha256": sha256_file(pdf_path) if pdf_path.exists() else None,
        "kind": "pdf",
        "backend": None,
        "page_count": 0,
        "pages": [],
        "tables": [],
        "rendered_pages": [],
        "warnings": [],
    }
    if not pdf_path.exists():
        result["warnings"].append(f"PDF not found: {pdf_path}")
        return result

    # Try PyMuPDF first (fast, reliable, also renders pages cleanly)
    used_fitz = False
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        result["backend"] = "pymupdf"
        result["page_count"] = len(doc)
        for idx in range(len(doc)):
            page = doc[idx]
            text = page.get_text("text") or ""
            result["pages"].append(
                {
                    "page": idx + 1,
                    "char_count": len(text.strip()),
                    "text": text,
                    "ocr_used": False,
                }
            )
            if render_pages_dir is not None and idx < max_pages_render:
                render_pages_dir.mkdir(parents=True, exist_ok=True)
                out_png = render_pages_dir / f"{pdf_path.stem}_p{idx + 1:02d}.png"
                pix = page.get_pixmap(dpi=150)
                pix.save(str(out_png))
                result["rendered_pages"].append(str(out_png))
        doc.close()
        used_fitz = True
    except Exception as exc:
        result["warnings"].append(f"pymupdf unavailable or failed: {exc}")

    # Try pdfplumber for tables (or text fallback)
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(pdf_path)) as pdf:
            if not used_fitz:
                result["backend"] = "pdfplumber"
                result["page_count"] = len(pdf.pages)
            for idx, page in enumerate(pdf.pages):
                if not used_fitz:
                    text = page.extract_text() or ""
                    result["pages"].append(
                        {
                            "page": idx + 1,
                            "char_count": len(text.strip()),
                            "text": text,
                            "ocr_used": False,
                        }
                    )
                if len(getattr(page, "lines", [])) + len(getattr(page, "curves", [])) <= 1200:
                    tables = page.extract_tables() or []
                else:
                    tables = []
                for t_idx, tbl in enumerate(tables):
                    cleaned = [
                        [(cell or "").strip() for cell in row]
                        for row in tbl
                        if row and any((c or "").strip() for c in row)
                    ]
                    if cleaned:
                        result["tables"].append(
                            {
                                "page": idx + 1,
                                "table_index": t_idx + 1,
                                "rows": cleaned[:50],
                                "total_rows": len(cleaned),
                            }
                        )
    except Exception:
        pass

    # Fallback to pdftotext CLI
    if not result["pages"]:
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            proc = subprocess.run(
                [pdftotext, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                result["backend"] = "pdftotext"
                raw_pages = proc.stdout.split("\f")
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages = raw_pages[:-1]
                result["page_count"] = len(raw_pages)
                for idx, txt in enumerate(raw_pages):
                    result["pages"].append(
                        {
                            "page": idx + 1,
                            "char_count": len(txt.strip()),
                            "text": txt,
                            "ocr_used": False,
                        }
                    )
            else:
                result["warnings"].append(f"pdftotext failed: {proc.stderr.strip()}")
        else:
            result["warnings"].append("No PDF text backend available (pymupdf/pdfplumber/pdftotext).")

    # Fallback page rendering via pdftoppm if fitz wasn't available
    if render_pages_dir is not None and not result["rendered_pages"]:
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            render_pages_dir.mkdir(parents=True, exist_ok=True)
            prefix = render_pages_dir / f"{pdf_path.stem}_page"
            proc = subprocess.run(
                [pdftoppm, "-png", "-r", "150", "-l", str(max_pages_render), str(pdf_path), str(prefix)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                result["rendered_pages"] = sorted(
                    str(p) for p in render_pages_dir.glob(f"{pdf_path.stem}_page*.png")
                )

    # OCR fallback for scanned / empty-text pages (use writable system tempdir, never read-only /input!)
    if enable_ocr and result["pages"]:
        tesseract = shutil.which("tesseract")
        empty_pages = [p for p in result["pages"] if p["char_count"] < 20]
        if empty_pages and tesseract:
            with tempfile.TemporaryDirectory(prefix="_ocr_") as td_ocr:
                tmp_render = render_pages_dir if render_pages_dir is not None else Path(td_ocr)
                if not result["rendered_pages"]:
                    pdftoppm = shutil.which("pdftoppm")
                    if pdftoppm:
                        tmp_render.mkdir(parents=True, exist_ok=True)
                        prefix = tmp_render / f"{pdf_path.stem}_ocr"
                        subprocess.run(
                            [pdftoppm, "-png", "-r", "200", str(pdf_path), str(prefix)],
                            capture_output=True,
                            timeout=60,
                            check=False,
                        )
                        ocr_imgs = sorted(str(p) for p in tmp_render.glob(f"{pdf_path.stem}_ocr*.png"))
                    else:
                        ocr_imgs = []
                else:
                    ocr_imgs = result["rendered_pages"]
                for page_rec in empty_pages:
                    pno = page_rec["page"]
                    if pno - 1 < len(ocr_imgs):
                        img = ocr_imgs[pno - 1]
                        proc = subprocess.run(
                            [tesseract, img, "stdout"],
                            capture_output=True,
                            text=True,
                            timeout=30,
                            check=False,
                        )
                        if proc.returncode == 0 and proc.stdout.strip():
                            page_rec["text"] = proc.stdout
                            page_rec["char_count"] = len(proc.stdout.strip())
                            page_rec["ocr_used"] = True
        elif empty_pages and not tesseract:
            result["warnings"].append(
                f"{len(empty_pages)} page(s) have minimal selectable text and tesseract is not installed."
            )

    return result


def extract_table_file(data_path: Path) -> Dict[str, Any]:
    ext = data_path.suffix.lower()
    result: Dict[str, Any] = {
        "file": str(data_path),
        "sha256": sha256_file(data_path) if data_path.exists() else None,
        "kind": "table",
        "format": ext.lstrip("."),
        "columns": [],
        "row_count": 0,
        "column_profiles": {},
        "sample_rows": [],
        "warnings": [],
    }
    if not data_path.exists():
        result["warnings"].append(f"Data file not found: {data_path}")
        return result

    rows: List[Dict[str, Any]] = []
    if ext in {".csv", ".tsv"}:
        delim = "\t" if ext == ".tsv" else ","
        with data_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            result["columns"] = list(reader.fieldnames or [])
            for row in reader:
                rows.append(dict(row))
    elif ext == ".json":
        raw = json.loads(data_path.read_text(encoding="utf-8"))
        if isinstance(raw, list) and all(isinstance(r, dict) for r in raw):
            rows = raw
            cols = []
            for r in rows:
                for k in r.keys():
                    if k not in cols:
                        cols.append(k)
            result["columns"] = cols
        elif isinstance(raw, dict):
            result["kind"] = "json_object"
            result["top_level_keys"] = list(raw.keys())
            result["preview"] = raw
            return result
    elif ext in {".xlsx", ".xls"}:
        try:
            import pandas as pd  # type: ignore

            xl = pd.ExcelFile(str(data_path))
            result["sheets"] = xl.sheet_names
            df = xl.parse(xl.sheet_names[0])
            result["columns"] = [str(c) for c in df.columns]
            rows = df.where(df.notna(), None).to_dict(orient="records")
        except Exception as exc:
            result["warnings"].append(f"Failed to read Excel file: {exc}")
            return result

    result["row_count"] = len(rows)
    result["sample_rows"] = rows[:15]

    for col in result["columns"]:
        vals = [r.get(col) for r in rows]
        non_empty = [v for v in vals if v is not None and str(v).strip() != ""]
        numeric_vals: List[float] = []
        for v in non_empty:
            try:
                numeric_vals.append(float(str(v).strip()))
            except ValueError:
                pass
        if non_empty and len(numeric_vals) == len(non_empty):
            result["column_profiles"][col] = {
                "dtype": "numeric",
                "non_null": len(non_empty),
                "missing": len(vals) - len(non_empty),
                "min": min(numeric_vals),
                "max": max(numeric_vals),
                "mean": round(sum(numeric_vals) / len(numeric_vals), 6),
            }
        else:
            unique_vals = []
            seen = set()
            for v in non_empty:
                s = str(v).strip()
                if s not in seen:
                    seen.add(s)
                    unique_vals.append(s)
            result["column_profiles"][col] = {
                "dtype": "categorical_or_text",
                "non_null": len(non_empty),
                "missing": len(vals) - len(non_empty),
                "unique_count": len(unique_vals),
                "unique_values_preview": unique_vals[:30],
            }
    return result


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def extract_svg_structure(svg_path: Path) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "file": str(svg_path),
        "kind": "svg",
        "viewBox": None,
        "width": None,
        "height": None,
        "layers": [],
        "markers": [],
        "texts": [],
        "element_counts": {},
        "embedded_images": 0,
        "fonts_referenced": [],
        "warnings": [],
    }
    if not svg_path.exists():
        result["warnings"].append(f"SVG not found: {svg_path}")
        return result

    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except Exception as exc:
        result["warnings"].append(f"Invalid XML/SVG: {exc}")
        return result

    result["viewBox"] = root.attrib.get("viewBox")
    result["width"] = root.attrib.get("width")
    result["height"] = root.attrib.get("height")

    counts: Dict[str, int] = {}
    fonts = set()

    for child in list(root):
        if _local_tag(child.tag) == "g":
            result["layers"].append(
                {
                    "id": child.attrib.get("id"),
                    "label": child.attrib.get("{http://www.inkscape.org/namespaces/inkscape}label")
                    or child.attrib.get("data-layer"),
                    "child_count": len(list(child)),
                }
            )

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        counts[tag] = counts.get(tag, 0) + 1
        ff = elem.attrib.get("font-family")
        if ff:
            fonts.add(ff)
        style = elem.attrib.get("style", "")
        m = re.search(r"font-family\s*:\s*([^;]+)", style)
        if m:
            fonts.add(m.group(1).strip())
        if tag == "marker":
            result["markers"].append(elem.attrib.get("id"))
        elif tag == "image":
            result["embedded_images"] += 1
        elif tag == "text":
            full_text = "".join(elem.itertext()).strip()
            result["texts"].append(
                {
                    "id": elem.attrib.get("id"),
                    "data_entity_id": elem.attrib.get("data-entity-id"),
                    "x": elem.attrib.get("x"),
                    "y": elem.attrib.get("y"),
                    "font_size": elem.attrib.get("font-size"),
                    "text": full_text,
                }
            )

    result["element_counts"] = counts
    result["fonts_referenced"] = sorted(fonts)
    return result


def extract_text_file(text_path: Path) -> Dict[str, Any]:
    text = text_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    headings = []
    quantities = []
    for idx, line in enumerate(lines, start=1):
        if re.match(r"^\s*#{1,6}\s+", line):
            headings.append({"line": idx, "heading": line.strip()})
        for m in UNIT_PATTERN.finditer(line):
            quantities.append({"line": idx, "match": m.group(0), "context": line.strip()[:160]})
    return {
        "file": str(text_path),
        "kind": "text",
        "line_count": len(lines),
        "char_count": len(text),
        "headings": headings[:50],
        "quantitative_mentions": quantities[:100],
        "full_text": text,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract structured, traceable content from source files.")
    parser.add_argument("--file", required=True, help="Input file (PDF, CSV, TSV, XLSX, JSON, SVG, MD, TXT)")
    parser.add_argument("--out", default="", help="Output JSON path")
    parser.add_argument("--render-pages-dir", default="", help="Optional directory to render PDF pages as PNG")
    parser.add_argument("--no-ocr", action="store_true", help="Disable OCR fallback for scanned PDFs")
    args = parser.parse_args()

    src = Path(args.file)
    ext = src.suffix.lower()

    if ext == ".pdf":
        render_dir = Path(args.render_pages_dir) if args.render_pages_dir else None
        payload = extract_pdf(src, render_pages_dir=render_dir, enable_ocr=not args.no_ocr)
    elif ext in {".csv", ".tsv", ".xlsx", ".xls", ".json"}:
        payload = extract_table_file(src)
    elif ext == ".svg":
        payload = extract_svg_structure(src)
    else:
        payload = extract_text_file(src)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Compact console preview
    preview = {k: v for k, v in payload.items() if k not in {"pages", "full_text"}}
    if "pages" in payload:
        preview["page_char_counts"] = [
            {"page": p["page"], "chars": p["char_count"], "ocr": p["ocr_used"]} for p in payload["pages"]
        ]
    if "full_text" in payload:
        preview["text_preview"] = payload["full_text"][:500]
    preview["saved_to"] = args.out or None
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
