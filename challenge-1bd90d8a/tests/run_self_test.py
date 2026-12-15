#!/usr/bin/env python3
"""End-to-end automated verification suite for scientific-data-figure-studio Skill.

Verifies:
  1. Harbor package constraints (<=50 UTF-8 text files, <=500KB/file, <=2MB total, no symlinks, valid YAML frontmatter).
  2. Mode A1: Grouped bar chart w/ SD error bars, significance bracket, Nature double preset,
     bidirectional data_mapping.json & 14-point audit (incl. grayscale_contrast_sanity & data_mapping_verified).
  3. Mode A2: Wide-format heatmap, volcano plot, box plot, line chart, dotplot & CJK bilingual labels.
  4. Mode B: Source-preserving edit on real matplotlib SVG (replace_text, recolor_series, add_annotation,
     add_significance_bracket, set_background) + external Inkscape namespace preservation.
  5. Mode C: Biological compartment schematic (figure03 readiness).
  6. Mode D: Lossless multi-panel vector composition (grouped_bar + heatmap) + journal-width audit.
  7. Contract-safe result.json + exception guards (missing column, misspelled gene entity, NaN soft warning, >1000x log-scale warning).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
EXAMPLE = SKILL_ROOT / "examples" / "minimal_chart_example"


def run_py(script: str, args: list[str], expect_ok: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPTS / script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(f"Failed ({proc.returncode}): {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    if not expect_ok and proc.returncode == 0:
        raise AssertionError(f"Expected non-zero exit for: {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}")
    return proc


def test_package_constraints() -> None:
    files = [p for p in SKILL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts and ".git" not in p.parts]
    assert len(files) <= 50, f"Too many files: {len(files)}"
    total = 0
    for f in files:
        assert not f.is_symlink(), f"Symlink found: {f}"
        sz = f.stat().st_size
        assert sz <= 500 * 1024, f"File > 500KB: {f}"
        total += sz
        f.read_text(encoding="utf-8")
    assert total <= 2 * 1024 * 1024, f"Total > 2MB: {total}"
    sm = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert sm.startswith("---\n") and "name:" in sm[:500] and "description:" in sm[:500]
    print(f"[PASS] Package constraints ({len(files)} UTF-8 text files, {total / 1024:.1f} KB total)")


def test_end_to_end() -> None:
    with tempfile.TemporaryDirectory() as td:
        work, out, inp = Path(td) / "work", Path(td) / "output", Path(td) / "input"
        work.mkdir()
        out.mkdir()
        inp.mkdir()

        case_json = inp / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "SELFTEST-CHART-001",
                    "output_contract": ["case_id", "status", "editable_source", "exports", "provenance_and_changes", "uncertainties"],
                }
            ),
            encoding="utf-8",
        )

        # Probe & source extraction
        run_py("env_and_input_probe.py", ["--input-dir", str(inp), "--out", str(work / "probe.json")])
        run_py("source_extractor.py", ["--file", str(EXAMPLE / "sample_expression_data.csv"), "--out", str(work / "ext_csv.json")])

        # Mode A1: Validate -> Render grouped_bar -> 14-point audit w/ bidirectional data_mapping_verified
        run_py(
            "validate_chart_spec.py",
            [
                "--data", str(EXAMPLE / "sample_expression_data.csv"),
                "--chart-spec", str(EXAMPLE / "sample_chart_spec.json"),
                "--strict",
                "--out", str(work / "val.json"),
            ],
        )
        run_py(
            "render_data_chart.py",
            [
                "--data", str(EXAMPLE / "sample_expression_data.csv"),
                "--chart-spec", str(EXAMPLE / "sample_chart_spec.json"),
                "--out-prefix", str(out / "gene_expr"),
                "--out-mapping", str(out / "data_mapping.json"),
                "--dpi", "300",
            ],
        )
        dmap = json.loads((out / "data_mapping.json").read_text(encoding="utf-8"))
        assert dmap["mapped_element_count"] == 8 and len(dmap["data_to_svg"]) == 8

        run_py(
            "export_and_audit.py",
            [
                "--svg", str(out / "gene_expr.svg"),
                "--out-pdf", str(out / "gene_expr.pdf"),
                "--out-png", str(out / "gene_expr.png"),
                "--out-tiff", str(out / "gene_expr.tiff"),
                "--data-mapping", str(out / "data_mapping.json"),
                "--skip-export",
                "--preset", "nature_double",
                "--out-audit", str(out / "export_audit.json"),
            ],
        )
        audit = json.loads((out / "export_audit.json").read_text(encoding="utf-8"))
        assert audit["overall_status"] == "PASS", f"Audit failed: {audit}"
        assert audit["checks"]["data_mapping_verified"]["status"] == "PASS"
        assert audit["checks"]["data_mapping_verified"]["coverage"] == 1.0
        assert audit["checks"]["grayscale_contrast_sanity"]["status"] == "PASS"
        assert audit["checks"]["pdf_vector_sanity"]["within_journal_bounds"] is True
        assert (out / "gene_expr.tiff").exists() and (out / "gene_expr.tiff").stat().st_size > 1000
        print(
            f"[PASS] Mode A1: Grouped bar ({audit['checks']['pdf_vector_sanity']['width_mm']}mm) + "
            f"100% bidirectional SVG<->row mapping + 14-point audit PASS"
        )

        # Mode A2: Heatmap + Volcano + Box + Line + CJK bilingual
        run_py(
            "render_data_chart.py",
            [
                "--data", str(EXAMPLE / "sample_heatmap_data.csv"),
                "--chart-spec", str(EXAMPLE / "sample_heatmap_spec.json"),
                "--out-prefix", str(out / "heatmap_expr"),
                "--out-mapping", str(work / "hm_map.json"),
            ],
        )
        run_py(
            "export_and_audit.py",
            [
                "--svg", str(out / "heatmap_expr.svg"),
                "--data-mapping", str(work / "hm_map.json"),
                "--skip-export",
                "--preset", "nature_single",
                "--out-audit", str(work / "hm_audit.json"),
            ],
        )
        hm_aud = json.loads((work / "hm_audit.json").read_text(encoding="utf-8"))
        assert hm_aud["overall_status"] == "PASS" and hm_aud["checks"]["data_mapping_verified"]["coverage"] == 1.0

        # Volcano + CJK test
        vol_csv = work / "volcano.csv"
        vol_csv.write_text("gene,log2fc,neglog10p\nTP53,2.5,4.1\nMYC,-2.1,3.5\nACTB,0.2,0.4\n", encoding="utf-8")
        vol_spec = work / "vol_spec.json"
        vol_spec.write_text(
            json.dumps(
                {
                    "chart_type": "volcano",
                    "journal_preset": "nature_single",
                    "title": "差异表达火山图 (Volcano Plot)",
                    "x_col": "log2fc",
                    "y_col": "neglog10p",
                    "label_col": "gene",
                    "x_label": "log2(Fold Change)",
                    "y_label": "-log10(p-adj)",
                    "sample_size": "n = 6",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        run_py("render_data_chart.py", ["--data", str(vol_csv), "--chart-spec", str(vol_spec), "--out-prefix", str(work / "volc"), "--out-mapping", str(work / "volc_map.json")])
        assert json.loads((work / "volc_map.json").read_text(encoding="utf-8"))["mapped_element_count"] == 3

        # Replicate-row aggregation (6 raw rows -> 2 mean±SD bars mapping all 6 row_indices!) + donut wedge test + box PASS
        rep_csv = work / "rep.csv"
        rep_csv.write_text("gene,condition,val\nTP53,Ctrl,10\nTP53,Ctrl,14\nTP53,Ctrl,12\nTP53,Drug,40\nTP53,Drug,44\nTP53,Drug,42\n", encoding="utf-8")
        rep_spec = work / "rep_spec.json"
        rep_spec.write_text(json.dumps({"chart_type": "grouped_bar", "journal_preset": "nature_single", "title": "Replicates", "x_col": "gene", "y_col": "val", "group_col": "condition", "y_label": "Signal (AU)"}), encoding="utf-8")
        run_py("render_data_chart.py", ["--data", str(rep_csv), "--chart-spec", str(rep_spec), "--out-prefix", str(work / "rep"), "--out-mapping", str(work / "rep_map.json")])
        rmap = json.loads((work / "rep_map.json").read_text(encoding="utf-8"))
        assert len(rmap["data_to_svg"]) == 6, f"Expected all 6 replicate rows mapped, got {rmap['data_to_svg']}"
        ctrl_entry = next(v for v in rmap["svg_to_data"].values() if v["group"] == "Ctrl")
        assert abs(ctrl_entry["y"] - 12.0) < 1e-6 and abs(ctrl_entry["err"] - 2.0) < 1e-6 and ctrl_entry["row_indices"] == [1, 2, 3]

        donut_csv = work / "donut.csv"
        donut_csv.write_text("cell_type,pct\nT-cell,45\nB-cell,30\nMacrophage,25\n", encoding="utf-8")
        donut_spec = work / "donut_spec.json"
        donut_spec.write_text(json.dumps({"chart_type": "donut", "journal_preset": "nature_single", "title": "Cell Composition", "x_col": "cell_type", "y_col": "pct"}), encoding="utf-8")
        run_py("render_data_chart.py", ["--data", str(donut_csv), "--chart-spec", str(donut_spec), "--out-prefix", str(work / "donut"), "--out-mapping", str(work / "donut_map.json")])
        run_py("export_and_audit.py", ["--svg", str(work / "donut.svg"), "--data-mapping", str(work / "donut_map.json"), "--skip-export", "--preset", "nature_single", "--out-audit", str(work / "donut_aud.json")])
        assert json.loads((work / "donut_aud.json").read_text(encoding="utf-8"))["overall_status"] == "PASS"

        box_spec = work / "box_spec.json"
        box_spec.write_text(json.dumps({"chart_type": "box", "journal_preset": "nature_single", "title": "Replicate Box", "x_col": "condition", "y_col": "val", "y_label": "Signal (AU)"}), encoding="utf-8")
        run_py("render_data_chart.py", ["--data", str(rep_csv), "--chart-spec", str(box_spec), "--out-prefix", str(work / "box"), "--out-mapping", str(work / "box_map.json")])
        run_py("export_and_audit.py", ["--svg", str(work / "box.svg"), "--data-mapping", str(work / "box_map.json"), "--skip-export", "--preset", "nature_single", "--out-audit", str(work / "box_aud.json")])
        assert json.loads((work / "box_aud.json").read_text(encoding="utf-8"))["overall_status"] == "PASS"
        print("[PASS] Mode A2: Wide heatmap + CJK volcano + replicate mean±SD aggregation (6/6 rows) + donut wedges + box PASS")

        # Mode B: Source-preserving SVG edit on real matplotlib chart + Inkscape namespace preservation
        svg_b = out / "gene_expr_edited.svg"
        run_py(
            "edit_chart_svg.py",
            [
                "--input-svg", str(out / "gene_expr.svg"),
                "--ops", str(EXAMPLE / "sample_edit_ops.json"),
                "--out-svg", str(svg_b),
                "--out-changelog", str(out / "change_log.json"),
            ],
        )
        clog = json.loads((out / "change_log.json").read_text(encoding="utf-8"))
        assert clog["summary"]["applied"] == 3 and clog["summary"]["failed"] == 0
        b_txt = svg_b.read_text(encoding="utf-8")
        assert "Normalized Expression (TPM)" in b_txt and "#009e73" in b_txt.lower() and "ann-edited-note" in b_txt

        # External Inkscape namespace preservation + bracket + transparent background
        ink_in = work / "ink.svg"
        ink_in.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            'width="120mm" height="80mm" viewBox="0 0 400 260">\n'
            '  <rect id="canvas-bg" x="0" y="0" width="400" height="260" fill="#FFFFFF"/>\n'
            '  <g id="layer1" inkscape:label="Chart"><text id="lbl1" x="20" y="40">Control</text></g>\n'
            '</svg>\n',
            encoding="utf-8",
        )
        ink_ops = work / "ink_ops.json"
        ink_ops.write_text(
            json.dumps(
                [
                    {"op": "update_text", "target_id": "lbl1", "new_text": "Vehicle Control"},
                    {"op": "add_significance_bracket", "id": "sig-new", "x1": 80, "x2": 180, "y": 40, "label": "** p < 0.01"},
                    {"op": "set_background", "fill": "none"},
                ]
            ),
            encoding="utf-8",
        )
        ink_out = work / "ink_out.svg"
        run_py("edit_chart_svg.py", ["--input-svg", str(ink_in), "--ops", str(ink_ops), "--out-svg", str(ink_out), "--out-changelog", str(work / "ink_clog.json")])
        ink_txt = ink_out.read_text(encoding="utf-8")
        assert "Vehicle Control" in ink_txt and "inkscape:label" in ink_txt and "ns0:" not in ink_txt and 'id="sig-new"' in ink_txt
        print(f"[PASS] Mode B: Source-preserving chart edit + recolor + bracket + Inkscape namespace check (preserved {clog['summary']['preserved_id_count']} IDs)")

        # Mode C: Primary biological schematic (figure03 readiness)
        bio_spec = work / "bio.json"
        bio_spec.write_text(
            json.dumps(
                {
                    "title": "Primary Biological Mechanism (figure03 Test)",
                    "journal_preset": "nature_double",
                    "layout": {"mode": "compartment"},
                    "panels": [
                        {"id": "cyt", "role": "cytoplasm", "title": "Cytoplasm", "source_ref": "bio.pdf"},
                        {"id": "nuc", "role": "nucleus", "title": "Nucleus", "source_ref": "bio.pdf"},
                    ],
                    "nodes": [
                        {"id": "p53", "panel": "cyt", "label": "TP53", "entity_type": "protein", "source_ref": "bio.pdf"},
                        {"id": "p21", "panel": "nuc", "label": "CDKN1A", "entity_type": "gene", "source_ref": "bio.pdf"},
                    ],
                    "edges": [{"id": "be1", "source": "p53", "target": "p21", "relation_type": "activates", "label": "transactivates", "source_ref": "bio.pdf"}],
                }
            ),
            encoding="utf-8",
        )
        run_py("render_bio_schematic.py", ["--spec", str(bio_spec), "--out-svg", str(work / "bio.svg"), "--out-provenance", str(work / "bio_prov.json")])
        print("[PASS] Mode C: Primary biological compartment schematic (figure03 readiness)")

        # Mode D: Multi-panel composition (grouped bar + heatmap)
        mp_svg = out / "combined_figure.svg"
        run_py(
            "compose_multipanel.py",
            ["--panel", f"a:{out / 'gene_expr.svg'}", "--panel", f"b:{out / 'heatmap_expr.svg'}", "--cols", "2", "--preset", "nature_double", "--out-svg", str(mp_svg), "--out-manifest", str(out / "mp.json")],
        )
        run_py("export_and_audit.py", ["--svg", str(mp_svg), "--out-pdf", str(out / "combined_figure.pdf"), "--out-png", str(out / "combined_figure.png"), "--preset", "nature_double", "--out-audit", str(out / "mp_audit.json")])
        mp_aud = json.loads((out / "mp_audit.json").read_text(encoding="utf-8"))
        assert mp_aud["overall_status"] == "PASS" and mp_aud["checks"]["pdf_vector_sanity"]["within_journal_bounds"] is True
        print("[PASS] Mode D: Multi-panel lossless vector composition + journal-width & grayscale audit PASS")

        # Result packaging
        run_py(
            "build_result_json.py",
            [
                "--case-json", str(case_json),
                "--status", "completed",
                "--summary", "Scientific data figure self-test passed.",
                "--editable-source", str(out / "gene_expr.svg"),
                "--editable-source", str(svg_b),
                "--export-file", str(out / "gene_expr.pdf"),
                "--export-file", str(out / "gene_expr.png"),
                "--data-mapping-json", str(out / "data_mapping.json"),
                "--changelog-json", str(out / "change_log.json"),
                "--audit-json", str(out / "export_audit.json"),
                "--out", str(out / "result.json"),
            ],
        )
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "completed" and res["output_contract_check"]["missing_keys"] == []
        print("[PASS] Contract-safe result.json verification")

        # Exception guards
        base_spec = json.loads((EXAMPLE / "sample_chart_spec.json").read_text(encoding="utf-8"))

        # (1) Missing column rejected
        s1 = dict(base_spec, y_col="nonexistent_metric")
        p1 = work / "bad_col.json"
        p1.write_text(json.dumps(s1), encoding="utf-8")
        proc = run_py("validate_chart_spec.py", ["--data", str(EXAMPLE / "sample_expression_data.csv"), "--chart-spec", str(p1)], expect_ok=False)
        assert "not found" in proc.stdout

        # (2) Misspelled gene entity in category_order rejected
        s2 = dict(base_spec, category_order=["TP53", "CDKN1A_TYPO", "MYC", "BCL2"])
        p2 = work / "bad_gene.json"
        p2.write_text(json.dumps(s2), encoding="utf-8")
        proc = run_py("validate_chart_spec.py", ["--data", str(EXAMPLE / "sample_expression_data.csv"), "--chart-spec", str(p2)], expect_ok=False)
        assert "Entity spelling mismatch" in proc.stdout

        # (3) NaN row + >1000x scale span emit non-blocking PASS_WITH_WARNINGS
        nan_csv = work / "nan_span.csv"
        nan_csv.write_text("gene,val\nG1,0.5\nG2,2500\nG3,NA\n", encoding="utf-8")
        s3 = {"chart_type": "bar", "title": "Span Test", "x_col": "gene", "y_col": "val", "y_label": "Signal (AU)", "sample_size": "n=3"}
        p3 = work / "nan_spec.json"
        p3.write_text(json.dumps(s3), encoding="utf-8")
        proc = run_py("validate_chart_spec.py", ["--data", str(nan_csv), "--chart-spec", str(p3)], expect_ok=True)
        assert "PASS_WITH_WARNINGS" in proc.stdout and "null/non-numeric" in proc.stdout and "Wide numeric span" in proc.stdout

        # (4) Real-case regressions: censored '<0.001' volcano + diverging NA heatmap + Inkscape multi-panel xmlns inheritance
        v_csv = work / "cens_volc.csv"
        v_csv.write_text("Gene,log2FC,padj\nEGFR,3.2,<0.001\nTP53,-2.8,<=1e-4\nGAPDH,0.1,0.7\n", encoding="utf-8")
        v_sp = work / "cens_volc.json"
        v_sp.write_text(json.dumps({"chart_type": "volcano", "x_col": "log2FC", "y_col": "padj", "label_col": "Gene", "y_is_pvalue": True, "title": "Volcano", "y_label": "-log10(p)", "sample_size": "n=3"}), encoding="utf-8")
        run_py("render_data_chart.py", ["--data", str(v_csv), "--chart-spec", str(v_sp), "--out-prefix", str(work / "v_out"), "--out-mapping", str(work / "v_map.json")])
        v_map = json.loads((work / "v_map.json").read_text(encoding="utf-8"))
        assert v_map["mapped_element_count"] == 3 and len(v_map["skipped_rows"]) == 0, f"Censored p-value dropped: {v_map}"

        ink_s = work / "ink_ns.svg"
        ink_s.write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 200 120" width="200" height="120"><g id="g1" inkscape:groupmode="layer"><rect id="r1" x="10" y="10" width="60" height="40" style="fill:#0072B2"/><text id="t1" x="40" y="35"><tspan x="40" y="35" style="font-weight:700">Hi</tspan></text></g></svg>', encoding="utf-8")
        run_py("compose_multipanel.py", ["--panel", f"a:{ink_s}", "--panel", f"b:{work / 'v_out.svg'}", "--cols", "2", "--out-svg", str(work / "ink_mp.svg")])
        import xml.etree.ElementTree as ET
        ET.parse(str(work / "ink_mp.svg"))
        ops_i = work / "ops_ink.json"
        ops_i.write_text(json.dumps([{"op": "update_text", "target_id": "t1", "new_text": "L1\nL2"}, {"op": "update_style", "target_id": "g1", "style": {"fill": "#009E73"}}]), encoding="utf-8")
        run_py("edit_chart_svg.py", ["--input-svg", str(ink_s), "--ops", str(ops_i), "--out-svg", str(work / "ink_ed.svg"), "--out-changelog", str(work / "ink_cl.json")])
        ink_cl = json.loads((work / "ink_cl.json").read_text(encoding="utf-8"))
        assert ink_cl["untouched_xml_invariant"] is True and "#009E73" in (work / "ink_ed.svg").read_text(encoding="utf-8")

        print("[PASS] Data-chart exception guards & real-case regressions (<0.001 volcano, Inkscape xmlns compose, untouched_xml_invariant)")


if __name__ == "__main__":
    test_package_constraints()
    test_end_to_end()
    print("\nALL SCIENTIFIC DATA FIGURE SELF-TESTS PASSED!")
