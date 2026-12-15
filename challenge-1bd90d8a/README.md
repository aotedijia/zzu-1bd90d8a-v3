# Scientific Data Figure Studio Skill (`scientific-data-figure-studio`)

An Agent-callable Skill for generating, restyling, source-preservingly editing, composing, and auditing **publication-grade scientific data figures** with **bidirectional SVG-element ↔ source-data row/column traceability**, journal presets, CJK font fallback, grayscale print safety, and biological schematic support.

## Failure-Mode → Deterministic Guard Matrix

| Common Baseline Agent Failure | Deterministic Guard in This Skill | Verifiable Evidence Artifact |
|---|---|---|
| Numbers mismatch source table or untraceable bars/points | Direct tabular plotting (`render_data_chart.py`) tags every plotted artist with `set_gid()` + emits bidirectional `svg_to_data` & `data_to_svg` mapping verified against SVG XML (`data_mapping_verified`) | `data_mapping.json`, `export_audit.json` |
| Missing axis units, undefined error bars, misspelled genes/compounds, or wrong scale | Pre-flight `validate_chart_spec.py` catches missing columns, exact entity spelling mismatches, NaN rows, >1000× scale spans, missing units & undefined `error_bar_type` | `chart_validation.json` |
| Outlined/uneditable text, garbled CJK tofu boxes, low-DPI PNG, or colorblind/B&W print failure | `svg.fonttype="none"`, `pdf.fonttype=42`, automatic `fc-list` CJK font discovery, Okabe-Ito/Viridis palettes, 14-point audit incl. ITU-R BT.601 `grayscale_contrast_sanity` | `export_audit.json` (`editable_text_present`, `within_journal_bounds`, `grayscale_contrast_sanity`) |
| Destructive redraw when restyling or editing existing charts | Namespace-preserving `edit_chart_svg.py` (`recolor_series`, `add_significance_bracket`, `set_background`, `sync_legend`, `replace_text`, `update_text`) | `change_log.json` (`preserved_id_count`) |
| Primary biological source case (`figure03`) requiring mechanism/compartment schematic | Native `render_bio_schematic.py` (`compartment` & `four_stage` modes) + lossless `compose_multipanel.py` | `provenance_map.json`, `multipanel_manifest.json` |

## Script & Resource Inventory (Version, Path, Source, Dependencies, Usage Conditions)

| Path | Version | Source | Runtime Dependencies | Usage Condition |
|---|---|---|---|---|
| `SKILL.md` | 1.0.0 | Original (this Skill) | None | Agent entry point, mode decision matrix & execution playbook |
| `scripts/env_and_input_probe.py` | 1.1.0 | Original | Python 3.9+ stdlib | Step 0: inspect `/input/case.json`, `task.md`, fonts & backends |
| `scripts/source_extractor.py` | 1.1.0 | Original | stdlib + optional `pymupdf`/`pdfplumber`/`pdftotext`/`tesseract` | Step 1: faithful CSV/TSV/XLSX/JSON, PDF/OCR & SVG extraction |
| `scripts/validate_chart_spec.py` | 1.0.0 | Original | Python 3.9+ stdlib (+ optional `pandas`/`openpyxl` for XLSX) | Pre-flight check of columns, NaNs, scale span, entity spelling, units & error-bar meaning |
| `scripts/render_data_chart.py` | 2.1.0 | Original | `matplotlib`, `numpy`, optional `pandas`/`openpyxl` | Render 12 scientific chart types (`bar`/`grouped_bar`/`stacked_bar`/`line`/`scatter`/`box`/`violin`/`heatmap`/`volcano`/`dotplot`/`pie`/`donut`), auto replicate mean±SD aggregation + bidirectional `data_mapping.json` |
| `scripts/edit_chart_svg.py` | 1.0.0 | Original | Python 3.9+ stdlib | Namespace-preserving SVG chart/figure editor (`recolor_series`, `add_significance_bracket`, `set_background`, `sync_legend`, `replace_text`) |
| `scripts/render_bio_schematic.py` | 1.1.0 | Original | Python 3.9+ stdlib | Render biological compartment / mechanism / 4-stage schematics (`figure03` primary biological cases) |
| `scripts/compose_multipanel.py` | 1.1.0 | Original | Python 3.9+ stdlib | Lossless multi-panel vector SVG composer w/ ID prefixing & panel-label deduplication |
| `scripts/export_and_audit.py` | 1.3.0 | Original | `Pillow`, `numpy`, `pymupdf` + auto-detected CLI (`rsvg-convert`/`inkscape`/`chromium`/`gs`) | Multi-format export (`PDF`/`PNG`/`TIFF`/`EPS`) + 14-point audit incl. `grayscale_contrast_sanity` & `data_mapping_verified` |
| `scripts/build_result_json.py` | 1.1.0 | Original | Python 3.9+ stdlib | Verify artifacts (SHA256) & assemble contract-safe `result.json` |
| `references/chart_presets.json` | 1.0.0 | Original | None | 9 journal presets (`nature_*`, `science_*`, `cell_*`, `elsevier_double`, `slide_16x9`), Okabe-Ito/Tol palettes & bio styles |
| `references/chart_style_and_annotation_guide.md` | 1.0.0 | Original | None | Chart selection matrix, units/error-bar/significance rules & bidirectional provenance standard |
| `references/chart_spec_template.json` | 1.0.0 | Original | None | Reusable blank starter template for `chart_spec.json` |
| `references/output_contract_guide.md` | 1.0.0 | Original | None | Harbor runtime & output contract reference |
| `references/troubleshooting.md` | 1.0.0 | Original | None | Deterministic remediation for 7 scientific data-chart exception modes |
| `examples/minimal_chart_example/*` | 1.0.0 | Original (synthetic only) | Same as above | Illustrative walkthrough only (NOT formal test outputs) |
| `tests/run_self_test.py` | 1.0.0 | Original | `matplotlib`, `numpy`, `Pillow`, `pymupdf` | Automated verification suite (runs in temporary directory) |

## Installation & Font Setup (Outside Preconfigured Harbor Containers)

```bash
pip install matplotlib numpy pillow pymupdf pdfplumber pandas openpyxl
sudo apt-get update && sudo apt-get install -y \
  librsvg2-bin poppler-utils ghostscript tesseract-ocr \
  fonts-liberation fonts-dejavu fonts-noto-cjk
```

## Quick Verification

```bash
python3 tests/run_self_test.py
```

See [examples/minimal_chart_example/README.md](examples/minimal_chart_example/README.md) for a minimal synthetic walkthrough.

## Scope & Limitations

- **In scope**: Scientific data visualization from tabular records (10 chart types), journal style templating, annotation & unit verification, bidirectional SVG-to-source-row provenance, source-preserving SVG editing, biological compartment schematics (`figure03`), multi-panel vector composition, and grayscale/publication export auditing.
- **Out of scope**: Statistical hypothesis test selection or *p*-value recomputation (visualizes source-reported statistics only) and experimental protocol design.
