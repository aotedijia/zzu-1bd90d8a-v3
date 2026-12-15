#!/usr/bin/env python3
"""Pre-flight validator for scientific data tables and chart_spec.json.

Checks:
  - Fatal errors (exit 1): missing source file, empty table, missing required columns,
    unsupported chart_type, misspelled entity names in explicit category_order/series_order.
  - Non-blocking warnings (exit 0 unless --strict): NaN/null/non-numeric rows (with exact
    1-based row indices), >1000x scale span suggesting log scale, long x-tick labels,
    missing axis units, undefined error_bar_type when err_col is present, missing sample_size.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SUPPORTED_CHART_TYPES = {
    "bar", "grouped_bar", "stacked_bar", "line", "scatter",
    "box", "violin", "heatmap", "volcano", "dotplot", "pie", "donut",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_table(data_path: Path, sheet: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    suf = data_path.suffix.lower()
    if suf in {".csv", ".tsv"}:
        delim = "\t" if suf == ".tsv" else ","
        with data_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            return list(reader.fieldnames or []), list(reader)
    if suf == ".json":
        obj = json.loads(data_path.read_text(encoding="utf-8-sig"))
        rows = obj if isinstance(obj, list) else obj.get("rows", obj.get("data", []))
        if not isinstance(rows, list):
            return [], []
        cols: List[str] = []
        for r in rows:
            if isinstance(r, dict):
                for k in r.keys():
                    if k not in cols:
                        cols.append(k)
        return cols, [r for r in rows if isinstance(r, dict)]
    if suf in {".xlsx", ".xls"}:
        try:
            import pandas as pd  # type: ignore

            df = pd.read_excel(str(data_path), sheet_name=sheet or 0)
            return [str(c) for c in df.columns], df.to_dict(orient="records")
        except Exception as exc:
            raise RuntimeError(f"Could not read Excel file {data_path}: {exc}") from exc
    raise RuntimeError(f"Unsupported table format: {suf}")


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


def parse_pvalue_float(v: Any) -> Optional[float]:
    fv = to_float(v)
    if fv is not None:
        return fv
    if v is None:
        return None
    m = re.match(r"^(?:[pP]\s*)?(?:<=|>=|<|>|≤|≥)\s*([0-9]*\.?[0-9]+(?:[eE][+-]?\d+)?)$", str(v).strip())
    if m:
        try:
            pv = float(m.group(1))
            return pv if (math.isfinite(pv) and pv > 0) else None
        except ValueError:
            return None
    return None


def validate_chart_spec(data_path: Path, spec: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    if not data_path.exists():
        return {"status": "FAIL", "errors": [f"Source data file not found: {data_path}"], "warnings": [], "metrics": {}}

    columns, rows = load_table(data_path, sheet=spec.get("sheet"))
    if not columns or not rows:
        errors.append(f"Source data '{data_path.name}' is empty or has no header columns.")
        return {"status": "FAIL", "errors": errors, "warnings": warnings, "metrics": {"row_count": len(rows), "columns": columns}}

    chart_type = str(spec.get("chart_type") or "grouped_bar").strip().lower()
    if chart_type not in SUPPORTED_CHART_TYPES:
        errors.append(f"Unsupported chart_type '{chart_type}'. Supported: {sorted(SUPPORTED_CHART_TYPES)}.")

    x_col = spec.get("x_col") or spec.get("x")
    y_col = spec.get("y_col") or spec.get("y")
    group_col = spec.get("group_col") or spec.get("group") or spec.get("hue")
    err_col = spec.get("err_col") or spec.get("yerr") or spec.get("error_col")
    val_col = spec.get("value_col") or spec.get("z_col")
    row_col = spec.get("row_col")
    size_col = spec.get("size_col")
    color_col = spec.get("color_col")
    label_col = spec.get("label_col")

    req_cols: List[str] = []
    if chart_type == "heatmap" and row_col:
        req_cols.append(row_col)
        val_cols = spec.get("value_cols") or [c for c in columns if c != row_col]
        if not val_cols:
            errors.append("Wide heatmap requires at least one numeric value column.")
        for vc in val_cols:
            if vc not in columns:
                errors.append(f"Missing heatmap column '{vc}'. Available: {columns}")
    elif chart_type == "heatmap":
        for nm, c in [("x_col", x_col), ("y_col", y_col), ("value_col", val_col or y_col)]:
            if not c:
                errors.append(f"Long-format heatmap requires '{nm}' (or use 'row_col' for wide matrix).")
            else:
                req_cols.append(c)
    else:
        if not x_col:
            errors.append(f"chart_type='{chart_type}' requires 'x_col' (or 'x'). Available: {columns}")
        else:
            req_cols.append(x_col)
        if not y_col:
            errors.append(f"chart_type='{chart_type}' requires 'y_col' (or 'y'). Available: {columns}")
        else:
            req_cols.append(y_col)
        for opt_c in (group_col, err_col, size_col, color_col, label_col):
            if opt_c:
                req_cols.append(opt_c)

    for c in req_cols:
        if c not in columns:
            errors.append(f"Column '{c}' not found in '{data_path.name}'. Available columns: {columns}")

    # Data quality & entity spelling checks
    nan_rows: List[int] = []
    numeric_vals: List[float] = []
    x_cats: List[str] = []
    g_cats: List[str] = []

    check_num_col = (val_col if chart_type == "heatmap" and not row_col else y_col)
    is_pval_col = (chart_type == "volcano" and bool(spec.get("y_is_pvalue", False)))
    if check_num_col and check_num_col in columns:
        for i, r in enumerate(rows, start=1):
            fv = parse_pvalue_float(r.get(check_num_col)) if is_pval_col else to_float(r.get(check_num_col))
            if fv is None:
                nan_rows.append(i)
            else:
                numeric_vals.append(fv)

    if x_col and x_col in columns:
        for r in rows:
            s = str(r.get(x_col, "")).strip()
            if s and s not in x_cats:
                x_cats.append(s)
    if group_col and group_col in columns:
        for r in rows:
            s = str(r.get(group_col, "")).strip()
            if s and s not in g_cats:
                g_cats.append(s)

    # Exact entity spelling check if category_order or series_order specified
    for order_key, actual_vals in [("category_order", x_cats), ("series_order", g_cats)]:
        if spec.get(order_key) and actual_vals:
            bad = [v for v in spec[order_key] if str(v) not in actual_vals]
            if bad:
                errors.append(
                    f"Entity spelling mismatch in '{order_key}': {bad} not found in source data values {actual_vals[:20]}."
                )

    if nan_rows:
        warnings.append(
            f"Column '{check_num_col}' has {len(nan_rows)} null/non-numeric row(s) (1-based rows: {nan_rows[:10]}); renderer will skip them cleanly and record skipped_rows."
        )

    # Scale span anomaly check (>1000x dynamic range)
    pos_vals = [v for v in numeric_vals if v > 0]
    if len(pos_vals) >= 2 and str(spec.get("y_scale") or "linear").lower() == "linear":
        span = max(pos_vals) / min(pos_vals)
        if span > 1000.0:
            warnings.append(
                f"Wide numeric span ({min(pos_vals):g} to {max(pos_vals):g}, ratio={span:.0f}x) under linear scale; consider y_scale='log' or 'symlog'."
            )

    # Long label warning
    long_x = [c for c in x_cats if len(c) > 22]
    if long_x:
        warnings.append(
            f"Long x-category labels detected ({long_x[:4]}); renderer will auto-rotate ticks or use horizontal=true."
        )

    # Annotation completeness warnings (non-blocking)
    if not str(spec.get("title") or "").strip():
        warnings.append("Missing 'title'; add a concise scientific chart title.")
    y_lbl = str(spec.get("y_label") or "")
    if chart_type != "heatmap" and y_lbl and not any(ch in y_lbl for ch in ("(", "%", "/", "°", "log", "Log", "fold", "Fold", "ratio", "Ratio", "score", "Score", "index", "Index", "count", "Count", "p")):
        warnings.append(f"y_label='{y_lbl}' appears to omit explicit units (e.g. '(TPM)', '(%)', '(mM)'). Verify source units.")
    if err_col and not str(spec.get("error_bar_type") or "").strip():
        warnings.append("err_col is specified without 'error_bar_type' (e.g. 'SD', 'SEM', '95% CI'); state error-bar meaning in footnote.")
    if not str(spec.get("sample_size") or "").strip() and not spec.get("n_col"):
        warnings.append("No 'sample_size' or 'n_col' specified; include sample size if stated in source material.")

    status = "FAIL" if errors else ("PASS_WITH_WARNINGS" if warnings else "PASS")
    return {
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "source_file": str(data_path),
            "source_sha256": sha256_file(data_path),
            "chart_type": chart_type,
            "row_count": len(rows),
            "column_count": len(columns),
            "columns": columns,
            "x_categories": len(x_cats),
            "series_count": len(g_cats) if group_col else 1,
            "nan_row_count": len(nan_rows),
            "numeric_min": min(numeric_vals) if numeric_vals else None,
            "numeric_max": max(numeric_vals) if numeric_vals else None,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate source data table and chart_spec.json before plotting.")
    parser.add_argument("--data", required=True, help="Source CSV/TSV/XLSX/JSON path")
    parser.add_argument("--chart-spec", required=True, help="Path to chart_spec.json")
    parser.add_argument("--out", default="", help="Optional validation JSON output path")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on warnings too")
    args = parser.parse_args()

    spec = json.loads(Path(args.chart_spec).read_text(encoding="utf-8-sig"))
    report = validate_chart_spec(Path(args.data), spec)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] == "FAIL":
        return 1
    if args.strict and report["status"] == "PASS_WITH_WARNINGS":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
