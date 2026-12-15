# Minimal Scientific Data Chart Example (Illustrative Synthetic Walkthrough Only)

> **Important**: All files in this directory are **synthetic illustrative examples** demonstrating the Skill's CLI interface, bidirectional `data_mapping.json`, and 14-point audit. They are **NOT** formal test cases or prepared answers.

## Included Files
- `sample_expression_data.csv` — Synthetic gene-expression table (`gene`, `condition`, `expression_tpm`, `sd_tpm`, `n`).
- `sample_chart_spec.json` — `grouped_bar` spec with Nature double-column styling, SD error bars, significance brackets, and exact gene symbols.
- `sample_heatmap_data.csv` & `sample_heatmap_spec.json` — Synthetic wide-format gene expression matrix & Viridis heatmap spec.
- `sample_edit_ops.json` — Source-preserving SVG edit ops (`replace_text`, `recolor_series`, `add_annotation`).

## Example CLI Commands

```bash
# 1. Pre-flight data & annotation validation
python3 scripts/validate_chart_spec.py \
  --data examples/minimal_chart_example/sample_expression_data.csv \
  --chart-spec examples/minimal_chart_example/sample_chart_spec.json

# 2. Render editable SVG + PDF + 300 DPI PNG + bidirectional data_mapping.json
python3 scripts/render_data_chart.py \
  --data examples/minimal_chart_example/sample_expression_data.csv \
  --chart-spec examples/minimal_chart_example/sample_chart_spec.json \
  --out-prefix /tmp/chart_demo/gene_expr \
  --out-mapping /tmp/chart_demo/data_mapping.json \
  --dpi 300

# 3. Run 14-point publication, grayscale & bidirectional SVG-to-row mapping audit
python3 scripts/export_and_audit.py \
  --svg /tmp/chart_demo/gene_expr.svg \
  --data-mapping /tmp/chart_demo/data_mapping.json \
  --skip-export \
  --preset nature_double \
  --out-audit /tmp/chart_demo/export_audit.json

# 4. Source-preserving SVG edit (recolor series + update unit label)
python3 scripts/edit_chart_svg.py \
  --input-svg /tmp/chart_demo/gene_expr.svg \
  --ops examples/minimal_chart_example/sample_edit_ops.json \
  --out-svg /tmp/chart_demo/gene_expr_edited.svg \
  --out-changelog /tmp/chart_demo/change_log.json
```
