# Output Contract & Harbor Verification Guide

## Runtime Paths
- Skill installation: `/skills/weekly-skill` (`$SKILL_DIR`)
- Inputs: `/input/case.json`, `/input/task.md`, and primary source files (CSV/TSV/XLSX/JSON tables, primary PDFs, or existing SVGs).
- Workspace: `/app/work`
- Final deliverables: `/app/output`

## Mandatory Deliverables
1. **Editable Vector Source**: Real SVG 1.1 (`/app/output/<name>.svg`) with selectable `<text>` (`svg.fonttype="none"`), exact journal width (`mm`), and element `id` tags bound to source rows.
2. **Rendered Exports**: Real PDF (`pdf.fonttype=42`) + 300 DPI PNG (plus LZW TIFF / EPS if requested), verified by `export_and_audit.py` (14-point audit including `grayscale_contrast_sanity` and `data_mapping_verified`).
3. **Traceability & Edit Records**:
   - `data_mapping.json` (bidirectional `svg_id <-> source row/col` mapping + source SHA256 + reproducible command)
   - `change_log.json` (for source-preserving SVG edit tasks)
   - `provenance_map.json` (when generating biological schematic/mechanism figures for `figure03`)
4. **Structured `/app/output/result.json`**: Built via `build_result_json.py` with exact `case_id`, all `output_contract` keys, verified SHA256 hashes, honest `status`, `sources`, `uncertainties`, and `audit_summary`.

## Scientific Honesty
- Read actual source files before plotting; never fabricate data points, *p*-values, error bars, or biological claims.
- Preserve exact gene/protein/species/compound spelling from source tables.
- Do not perform unrequested statistical re-analysis; visualize source-provided values and flag missing or ambiguous fields in `uncertainties`.
