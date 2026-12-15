# Troubleshooting & Exception Handling Guide

| Failure Mode | Detection | Deterministic Remediation |
|---|---|---|
| **1. Missing Columns or Empty Data** | `validate_chart_spec.py` exits non-zero listing exact available columns | Read `/app/work/extracted_data.json` from `source_extractor.py` and match exact column names (`x_col`, `y_col`, `group_col`, `err_col`). |
| **2. NaN / Null / Non-Numeric Rows** | `validate_chart_spec.py` warns with exact 1-based row numbers; `render_data_chart.py` skips non-finite cells cleanly and records `skipped_rows` in `data_mapping.json` | Never impute fabricated numbers. Document skipped rows in `uncertainties` and chart footnote. |
| **3. Extreme Scale Span / Outliers** | `validate_chart_spec.py` warns when `max / min_positive > 1000` | Switch `"y_scale": "log"` or `"symlog"`, or split into multi-panel zoom view via `compose_multipanel.py`. |
| **4. Overlapping / Long Axis Tick Labels** | `validate_chart_spec.py` warns when category labels > 22 chars; `render_data_chart.py` auto-rotates x-ticks (30–45°) and uses `constrained_layout=True` | Alternatively set `"horizontal": true` for horizontal bars or shorten display alias while keeping raw value in `data_mapping.json`. |
| **5. Missing CJK / Garbled Chinese Text** | `render_data_chart.py` auto-discovers installed CJK fonts via `fc-list` and verifies `selectable_text_chars > 0` in PDF | Pass `"font_sans": ["Noto Sans CJK SC", ...]` if a specific CJK font is needed. |
| **6. Non-Editable Outlined Text or Bad Journal Width** | `export_and_audit.py` checks `editable_text_present`, `within_journal_bounds`, and `grayscale_contrast_sanity` | Always render via `render_data_chart.py` (`svg.fonttype="none"`, `pdf.fonttype=42`) and select the requested `journal_preset`. |
| **7. Primary Biological Schematic Case (`figure03`)** | Primary PDF/case asks for biological pathway/mechanism diagram instead of (or alongside) tabular chart | Use `render_bio_schematic.py` (`compartment` or `four_stage` mode) and optionally combine with a data chart using `compose_multipanel.py`. |
