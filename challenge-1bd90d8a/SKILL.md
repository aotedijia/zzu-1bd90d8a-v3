---
name: scientific-data-figure-studio
description: Source-bound scientific data chart generation (bar, grouped_bar, stacked_bar, line, scatter, box, violin, heatmap, volcano, dotplot, pie, donut) with automatic replicate-row mean±SD aggregation, bidirectional SVG-element to CSV-row provenance mapping, journal presets, CJK font discovery, source-preserving SVG DOM editing, biological schematic support, multi-panel vector composition, and 14-point publication & grayscale print auditing.
---

# Scientific Data Figure Studio Skill (`scientific-data-figure-studio`)

Turn real tabular datasets (CSV, TSV, XLSX, JSON), primary scientific papers (PDFs), or existing SVGs into **journal-ready, source-bound, bidirectionally traceable, editable vector scientific figures** with verified PDF/PNG/TIFF/EPS exports.

## Core Scientific Integrity Rules (Mandatory)

1. **Read actual source files first — never invent data or infer biology from labels.** Inspect `/input/case.json`, `/input/task.md`, and all primary tables/PDFs/SVGs before authoring any spec. Preserve exact spelling and case of genes, proteins, species, and compounds from source tables. When a case provides primary biological literature (e.g., `figure03`), faithfully render its actual biological entities/pathways or biological dataset.
2. **Bidirectional element ↔ source-data traceability (`data_mapping.json`).** Always plot via `render_data_chart.py`, which tags every plotted bar/point/box/heatmap-cell with an explicit SVG `id` (`set_gid`) linked to exact 1-based source row indices, columns, raw values, and file SHA256. Never fabricate numbers, error bars, or *p*-values; skip non-finite cells cleanly and log them in `uncertainties`.
3. **Complete scientific annotations & journal compliance.** Always include exact axis units, explicit `error_bar_type` (`SD`, `SEM`, `95% CI`) whenever error bars are shown, `sample_size`, source-reported significance brackets, Okabe-Ito/Viridis colorblind & grayscale-safe palettes, and automatic CJK font discovery (`fc-list`).
4. **Source-preserving SVG editing.** On edit/restyling tasks, modify existing SVGs in place (`edit_chart_svg.py`) preserving untouched layers, IDs, and namespaces (`xlink`/`inkscape`/`sodipodi`/`rdf`), and emit before/after `change_log.json`.
5. **Budget discipline (64 requests / 900s).** Produce a verified first pass early (editable SVG + PDF + PNG + `data_mapping.json` + `result.json`), inspect `export_audit.json` (and rendered PNGs when image viewing is available), then refine styling or spacing.

## Quick Mode Decision Table

| Case Requirement | Primary Pipeline | Key Deliverables |
|---|---|---|
| **A. Source-Data Chart** (`bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`) | `validate_chart_spec.py` → `render_data_chart.py` → `export_and_audit.py --skip-export --data-mapping` | `<chart>.svg`, `<chart>.pdf`, `<chart>.png`, `data_mapping.json`, `export_audit.json` |
| **B. Edit / Restyle Existing SVG In Place** (`source-preserving edit`) | `source_extractor.py` → `edit_chart_svg.py` → `export_and_audit.py` | `<edited>.svg`, `<edited>.pdf`, `<edited>.png`, `change_log.json`, `export_audit.json` |
| **C. Primary Biological Mechanism / Pathway (`figure03`)** | `render_bio_schematic.py` → `export_and_audit.py` | `<bio>.svg`, `<bio>.pdf`, `<bio>.png`, `provenance_map.json`, `export_audit.json` |
| **D. Multi-Panel Figure Composition** (e.g. Chart a + Chart b or Bio a + Chart b) | `compose_multipanel.py` → `export_and_audit.py` | `<combined>.svg`, `<combined>.pdf`, `<combined>.png`, `multipanel_manifest.json` |

## Skill Paths

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
```

Workspace: `/app/work`. Final deliverables: `/app/output`.

---

## Step-by-Step Execution Playbook

### Step 0: Probe Environment, Input Contract & Installed Fonts

```bash
python3 "$SKILL_DIR/scripts/env_and_input_probe.py" \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --out /app/work/probe_report.json
```

Read `case_id`, `output_contract`, required output filenames, input files, installed fonts, and export backends.

### Step 1: Extract Ground-Truth Schema, Values & Entities from Primary Files

```bash
# Tabular source data (CSV / TSV / XLSX / JSON)
python3 "$SKILL_DIR/scripts/source_extractor.py" \
  --file /input/<source_data.csv> \
  --out /app/work/extracted_data.json

# Primary PDF (methods, figures, tables, OCR fallback)
python3 "$SKILL_DIR/scripts/source_extractor.py" \
  --file /input/<source.pdf> \
  --render-pages-dir /app/work/pdf_pages \
  --out /app/work/extracted_pdf.json

# Existing SVG (for source-preserving edits)
python3 "$SKILL_DIR/scripts/source_extractor.py" \
  --file /input/<existing.svg> \
  --out /app/work/extracted_svg.json
```

### Step 2: Execute Required Mode(s)

#### Mode A: Source-Data-Driven Scientific Chart (`source_value_chart`)

1. **Author `/app/work/chart_spec.json`** following [chart_style_and_annotation_guide.md](references/chart_style_and_annotation_guide.md) and [chart_spec_template.json](references/chart_spec_template.json):
   - `chart_type`: `bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap` (long `x_col`/`y_col`/`value_col` or wide `row_col`+`value_cols`), `volcano`, `dotplot`, `pie`, `donut`. (Raw replicate rows sharing `(x, group)` automatically aggregate to mean ± SD with individual replicate dots and full `row_indices` traceability.)
   - `journal_preset`: `nature_single` (`89 mm`), `nature_onehalf` (`120 mm`), `nature_double` (`183 mm`), `science_single`, `science_double`, `cell_single`, `cell_double`, `elsevier_double`, `slide_16x9`.
   - Exact source columns (`x_col`, `y_col`, optional `group_col`, `err_col`, `n_col`, `label_col`), plus `error_bar_type` (`SD`/`SEM`/`95% CI`), `sample_size`, `x_label`, `y_label` (with units!), `significance`, `y_scale` (`linear`/`log`/`symlog`), `palette` (`okabe_ito`/`tol_bright`/`grayscale_safe`), `transparent`.

2. **Pre-Flight Data, Scale & Entity-Spelling Validation**:

```bash
python3 "$SKILL_DIR/scripts/validate_chart_spec.py" \
  --data /input/<source_data.csv> \
  --chart-spec /app/work/chart_spec.json \
  --out /app/work/chart_validation.json
```

(Only missing columns, empty tables, or misspelled entity orders exit non-zero; NaNs, wide scale spans, long labels, and annotation reminders print as non-blocking warnings.)

3. **Render Editable SVG + PDF + 300 DPI PNG + Bidirectional `data_mapping.json`**:

```bash
python3 "$SKILL_DIR/scripts/render_data_chart.py" \
  --data /input/<source_data.csv> \
  --chart-spec /app/work/chart_spec.json \
  --out-prefix /app/output/<chart_name> \
  --out-mapping /app/output/data_mapping.json \
  --dpi 300
```

(Add `--transparent` when transparent background is requested.)

#### Mode B: Source-Preserving SVG Edit & Restyling

Apply atomic DOM edits (`update_text`, `replace_text`, `recolor_series`, `add_significance_bracket`, `add_annotation`, `sync_legend`, `set_background`, `update_style`, `update_attr`, `translate_element`, `remove_element`, `update_viewbox`) while preserving untouched layers, IDs, and namespaces:

```bash
python3 "$SKILL_DIR/scripts/edit_chart_svg.py" \
  --input-svg /input/<existing.svg> \
  --ops /app/work/edit_ops.json \
  --out-svg /app/output/<edited_figure>.svg \
  --out-changelog /app/output/change_log.json
```

#### Mode C: Primary Biological Mechanism / Compartment Figure (`figure03`)

```bash
python3 "$SKILL_DIR/scripts/render_bio_schematic.py" \
  --spec /app/work/bio_spec.json \
  --out-svg /app/output/<bio_figure>.svg \
  --out-provenance /app/output/provenance_map.json \
  --out-layout /app/work/layout_report.json
```

#### Mode D: Multi-Panel Lossless Vector Composition (Optional)

```bash
python3 "$SKILL_DIR/scripts/compose_multipanel.py" \
  --panel "a:/app/output/panel_a.svg" \
  --panel "b:/app/output/panel_b.svg" \
  --cols 2 \
  --preset nature_double \
  --out-svg /app/output/figure_combined.svg \
  --out-manifest /app/output/multipanel_manifest.json
```

### Step 3: Export & Run 14-Point Publication, Grayscale & Bidirectional Mapping Audit

```bash
# For Mode A charts already exported to SVG/PDF/PNG by render_data_chart.py:
python3 "$SKILL_DIR/scripts/export_and_audit.py" \
  --svg /app/output/<chart_name>.svg \
  --out-pdf /app/output/<chart_name>.pdf \
  --out-png /app/output/<chart_name>.png \
  --data-mapping /app/output/data_mapping.json \
  --skip-export \
  --preset nature_double \
  --out-audit /app/output/export_audit.json

# For Mode B/C/D SVGs requiring fresh PDF/PNG/TIFF/EPS rendering:
python3 "$SKILL_DIR/scripts/export_and_audit.py" \
  --svg /app/output/<figure_name>.svg \
  --out-pdf /app/output/<figure_name>.pdf \
  --out-png /app/output/<figure_name>.png \
  --dpi 300 \
  --preset nature_double \
  --out-audit /app/output/export_audit.json
```

### Step 4: Assemble Contract-Verified `/app/output/result.json`

```bash
python3 "$SKILL_DIR/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "<concise factual summary of data figure deliverables, source mapping & audit results>" \
  --editable-source /app/output/<chart_name>.svg \
  --export-file /app/output/<chart_name>.pdf \
  --export-file /app/output/<chart_name>.png \
  --data-mapping-json /app/output/data_mapping.json \
  --audit-json /app/output/export_audit.json \
  --out /app/output/result.json
```

## References

- [references/chart_style_and_annotation_guide.md](references/chart_style_and_annotation_guide.md) — Chart selection matrix, units/error-bar/significance rules & bidirectional provenance schema.
- [references/chart_presets.json](references/chart_presets.json) — 9 journal presets (`nature_*`, `science_*`, `cell_*`, `elsevier_double`, `slide_16x9`), Okabe-Ito/Tol palettes & bio styles.
- [references/chart_spec_template.json](references/chart_spec_template.json) — Reusable blank starter template.
- [references/output_contract_guide.md](references/output_contract_guide.md) — Harbor runtime & output contract reference.
- [references/troubleshooting.md](references/troubleshooting.md) — Deterministic handling for 7 data-chart failure modes.
- [examples/minimal_chart_example/README.md](examples/minimal_chart_example/README.md) — Synthetic illustrative walkthrough only.
