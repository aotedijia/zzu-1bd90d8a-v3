# Scientific Data Chart Style, Annotation & Bidirectional Provenance Standard

## 1. Chart-Type Selection Matrix

| Data Pattern | Recommended `chart_type` | Required Spec Columns |
|---|---|---|
| Single categorical factor vs. numeric response (+ optional error bar) | `bar` | `x_col`, `y_col`, optional `err_col` |
| Two categorical factors (category × series/group) | `grouped_bar`, `stacked_bar` | `x_col`, `y_col`, `group_col`, optional `err_col` |
| Time series / dose–response / continuous X with error ribbon or bars | `line` | `x_col`, `y_col`, optional `group_col`, `err_col` |
| Continuous X vs. Continuous Y (correlation / clustering) | `scatter` | `x_col`, `y_col`, optional `group_col`, `label_col` |
| Distribution across replicate observations | `box`, `violin` | `x_col`, `y_col`, optional `group_col` |
| Matrix / multi-gene expression / correlation table | `heatmap` | `x_col`, `y_col`, `value_col` (long) OR `row_col` + numeric columns (wide) |
| Differential expression / screening (`log2FC` vs. `-log10(p)` or `p_val`) | `volcano` | `x_col` (`log2FC`), `y_col` (`neg_log10_p` or `p_val`), optional `label_col` |
| Pathway enrichment / multi-metric size + color encoding | `dotplot` | `x_col`, `y_col`, `size_col`, optional `color_col` |

## 2. Mandatory Annotation & Scientific Nomenclature Rules

1. **Axes & Units**: Every numeric axis MUST declare both quantity name and exact physical/biological unit (e.g., `Expression (TPM)`, `Flux (LMH)`, `Voltage (mV)`). Never silently rescale units (e.g., `µM` vs `mM`) without explicit label match.
2. **Error Bar Meaning**: Whenever `err_col` is plotted, declare `error_bar_type` (`SD`, `SEM`, `95% CI`, or `IQR`) so the footnote explicitly states `Error bars: mean ± <type>`. Never leave error-bar meaning undefined.
3. **Sample Size & Significance**: Declare `sample_size` (e.g. `"n = 6 per group"`) or `n_col`. Significance brackets (`significance: [{x1, x2, label}]`) must reflect source-reported *p*-values only — this Skill does NOT compute new statistical tests.
4. **Scientific Entity Spelling**: Preserve exact case and spelling of genes (`TP53`, *Trp53*, `CDKN1A`), proteins, species (*Escherichia coli*), and chemical formulas (`CO2`, `H2O2`) verbatim from source tables.
5. **Colorblind & Grayscale Readability**: Default to Okabe-Ito (`#0072B2`, `#D55E00`, `#009E73`, `#E69F00`, `#CC79A7`, `#56B4E9`) paired with distinct markers/linestyles/hatches and Viridis/Cividis for continuous ramps.

## 3. Bidirectional Element ↔ Source-Data Provenance (`data_mapping.json`)

Every rendered graphic element receives a deterministic SVG `id` (via Matplotlib `artist.set_gid(...)`) linked in `data_mapping.json`:
- **`svg_to_data`**: `svg_id -> {source_file, source_sha256, row_index (1-based), x_col, y_col, raw_x, raw_y, err, group}`
- **`data_to_svg`**: `row_index -> [svg_id, ...]`
- Verified automatically by `export_and_audit.py --data-mapping <data_mapping.json>` (`data_mapping_verified` check).

## 4. Journal Physical Dimensions & Editable Exports

- Always render with `svg.fonttype = "none"` and `pdf.fonttype = 42` so all axis ticks, legends, and titles remain real selectable `<text>` elements (never converted to paths).
- Presets: `nature_single` (`89 mm`), `nature_onehalf` (`120 mm`), `nature_double` (`183 mm`), `science_single` (`55 mm`), `science_double` (`178 mm`), `cell_single` (`85 mm`), `cell_double` (`174 mm`), `elsevier_double` (`190 mm`), `slide_16x9` (`254 mm`).
