#!/usr/bin/env python3
"""Probe execution environment, installed tools/fonts, and /input case structure."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List


CLI_TOOLS = [
    "pdftotext",
    "pdftoppm",
    "pdfimages",
    "pdfinfo",
    "tesseract",
    "rsvg-convert",
    "inkscape",
    "cairosvg",
    "chromium",
    "chromium-browser",
    "google-chrome",
    "playwright",
    "soffice",
    "libreoffice",
    "xelatex",
    "pdflatex",
    "gs",
    "fc-list",
    "mutool",
    "magick",
    "convert",
]

PYTHON_MODULES = [
    "fitz",
    "pdfplumber",
    "pypdf",
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "PIL",
    "lxml",
    "cairosvg",
    "svgwrite",
    "reportlab",
    "openpyxl",
    "yaml",
    "weasyprint",
    "playwright",
    "pytesseract",
]


def check_cli_tools() -> Dict[str, str | None]:
    return {tool: shutil.which(tool) for tool in CLI_TOOLS}


def check_python_modules() -> Dict[str, bool]:
    result: Dict[str, bool] = {}
    for mod in PYTHON_MODULES:
        try:
            importlib.import_module(mod)
            result[mod] = True
        except Exception:
            result[mod] = False
    return result


def discover_fonts() -> Dict[str, Any]:
    latin_candidates = [
        "Arial",
        "Helvetica",
        "Liberation Sans",
        "DejaVu Sans",
        "Noto Sans",
        "FreeSans",
        "Carlito",
        "Calibri",
        "Segoe UI",
    ]
    cjk_candidates = [
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "WenQuanYi Micro Hei",
        "WenQuanYi Zen Hei",
        "Source Han Sans SC",
        "SimHei",
        "Microsoft YaHei",
        "PingFang SC",
        "Droid Sans Fallback",
    ]
    installed: List[str] = []
    method = "none"

    fc_list = shutil.which("fc-list")
    if fc_list:
        method = "fc-list"
        try:
            proc = subprocess.run(
                [fc_list, ":", "family"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                seen = set()
                for line in proc.stdout.splitlines():
                    for fam in line.split(","):
                        fam_s = fam.strip()
                        if fam_s and fam_s not in seen:
                            seen.add(fam_s)
                            installed.append(fam_s)
        except Exception:
            pass
    elif os.name == "nt":
        method = "windows_fonts_dir"
        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if font_dir.exists():
            names = {p.stem.lower() for p in font_dir.iterdir() if p.is_file()}
            mapping = {
                "arial": "Arial",
                "calibri": "Calibri",
                "segoeui": "Segoe UI",
                "msyh": "Microsoft YaHei",
                "simhei": "SimHei",
                "simsun": "SimSun",
            }
            for key, fam in mapping.items():
                if any(n.startswith(key) for n in names):
                    installed.append(fam)

    installed_lower = {f.lower(): f for f in installed}
    matched_latin = [
        installed_lower[c.lower()] for c in latin_candidates if c.lower() in installed_lower
    ]
    matched_cjk = [
        installed_lower[c.lower()] for c in cjk_candidates if c.lower() in installed_lower
    ]

    recommended_stack = []
    for f in matched_latin[:3] + matched_cjk[:2]:
        if f not in recommended_stack:
            recommended_stack.append(f)
    for fallback in ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans", "sans-serif"]:
        if fallback not in recommended_stack:
            recommended_stack.append(fallback)

    return {
        "discovery_method": method,
        "installed_count": len(installed),
        "matched_latin": matched_latin,
        "matched_cjk": matched_cjk,
        "recommended_svg_font_family": ", ".join(
            f"'{f}'" if " " in f else f for f in recommended_stack
        ),
        "recommended_matplotlib_sans": matched_latin[:3]
        + matched_cjk[:2]
        + ["DejaVu Sans", "Arial"],
    }


def scan_input_dir(input_dir: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "input_dir": str(input_dir),
        "exists": input_dir.exists(),
        "files": [],
        "case_json": None,
        "case_id": None,
        "output_contract": None,
        "task_md_preview": None,
    }
    if not input_dir.exists():
        return info

    for p in sorted(input_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(input_dir).as_posix()
            info["files"].append(
                {
                    "relative_path": rel,
                    "absolute_path": str(p),
                    "extension": p.suffix.lower(),
                    "size_bytes": p.stat().st_size,
                }
            )

    case_path = input_dir / "case.json"
    if case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            info["case_json"] = case_data
            if isinstance(case_data, dict):
                info["case_id"] = case_data.get("case_id") or case_data.get("id")
                info["output_contract"] = case_data.get("output_contract")
        except Exception as exc:
            info["case_json_error"] = str(exc)

    task_md = input_dir / "task.md"
    if task_md.exists():
        text = task_md.read_text(encoding="utf-8", errors="replace")
        info["task_md_preview"] = text[:12000]
        info["task_md_chars"] = len(text)

    if isinstance(info.get("case_json"), dict):
        cj = info["case_json"]
        info["requested_output_hints"] = {
            k: cj[k]
            for k in ("expected_outputs", "required_files", "output_files", "deliverables", "target_formats")
            if k in cj
        }

    return info


def read_resources_yaml(candidates: List[Path]) -> Dict[str, Any]:
    for path in candidates:
        if path.exists() and path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            return {"found": True, "path": str(path), "preview": text[:4000]}
    return {"found": False, "checked_paths": [str(p) for p in candidates]}


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe runtime environment and input files.")
    parser.add_argument("--input-dir", default="/input", help="Input directory (default: /input)")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory (default: /app/work)")
    parser.add_argument("--output-dir", default="/app/output", help="Output directory (default: /app/output)")
    parser.add_argument(
        "--resources-file",
        default="",
        help="Optional explicit path to environment/resources.yaml",
    )
    parser.add_argument("--out", default="", help="Optional JSON file path to save probe report")
    args = parser.parse_args()

    res_candidates = []
    if args.resources_file:
        res_candidates.append(Path(args.resources_file))
    res_candidates.extend(
        [
            Path("environment/resources.yaml"),
            Path("/app/environment/resources.yaml"),
            Path("/input/resources.yaml"),
        ]
    )

    tools = check_cli_tools()
    py_mods = check_python_modules()
    fonts = discover_fonts()
    input_info = scan_input_dir(Path(args.input_dir))
    resources_info = read_resources_yaml(res_candidates)

    svg_to_pdf_backends = []
    if tools.get("rsvg-convert"):
        svg_to_pdf_backends.append("rsvg-convert")
    if tools.get("inkscape"):
        svg_to_pdf_backends.append("inkscape")
    if py_mods.get("cairosvg") or tools.get("cairosvg"):
        svg_to_pdf_backends.append("cairosvg")
    if tools.get("chromium") or tools.get("chromium-browser") or tools.get("google-chrome") or py_mods.get("playwright"):
        svg_to_pdf_backends.append("browser")
    if py_mods.get("weasyprint"):
        svg_to_pdf_backends.append("weasyprint")
    if tools.get("soffice") or tools.get("libreoffice"):
        svg_to_pdf_backends.append("libreoffice")

    report = {
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "python": sys.version.split()[0],
            "cwd": os.getcwd(),
        },
        "directories": {
            "input_dir": args.input_dir,
            "work_dir": args.work_dir,
            "output_dir": args.output_dir,
        },
        "cli_tools": {k: v for k, v in tools.items() if v},
        "missing_cli_tools": [k for k, v in tools.items() if not v],
        "python_modules": py_mods,
        "recommended_svg_to_pdf_backends": svg_to_pdf_backends,
        "fonts": fonts,
        "resources_yaml": resources_info,
        "input": input_info,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Concise human/agent summary to stdout
    summary = {
        "case_id": input_info.get("case_id"),
        "input_files": [f["relative_path"] for f in input_info.get("files", [])],
        "output_contract_keys": list(input_info["output_contract"].keys())
        if isinstance(input_info.get("output_contract"), dict)
        else input_info.get("output_contract"),
        "available_cli_tools": list(report["cli_tools"].keys()),
        "available_python_modules": [k for k, v in py_mods.items() if v],
        "svg_to_pdf_backends": svg_to_pdf_backends,
        "recommended_svg_font_family": fonts["recommended_svg_font_family"],
        "resources_yaml_found": resources_info["found"],
        "report_saved_to": args.out or None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
