#!/usr/bin/env python3
"""Contract-safe /app/output/result.json assembler and artifact verifier.

Reads /input/case.json to preserve case_id and all required output_contract fields,
verifies every referenced deliverable exists on disk (computing real file sizes & SHA256),
and merges provenance, change logs, export audit, and honest uncertainties.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_artifact(path_str: str) -> Dict[str, Any]:
    p = Path(path_str)
    if not p.exists() or not p.is_file():
        return {"path": str(p), "exists": False, "size_bytes": 0, "sha256": None}
    sz = p.stat().st_size
    if sz == 0:
        return {"path": str(p), "filename": p.name, "exists": False, "size_bytes": 0, "sha256": None, "error": "empty_zero_byte_file"}
    return {
        "path": str(p),
        "filename": p.name,
        "exists": True,
        "size_bytes": sz,
        "sha256": sha256_file(p),
    }


def load_json_if_exists(path_str: str) -> Optional[Any]:
    if not path_str:
        return None
    p = Path(path_str)
    if p.exists() and p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble contract-compliant /app/output/result.json.")
    parser.add_argument("--case-json", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--case-id", default="", help="Override case_id if case.json is absent")
    parser.add_argument("--status", default="completed", choices=["completed", "partial", "failed"])
    parser.add_argument("--summary", default="", help="Concise factual summary of deliverables")
    parser.add_argument("--editable-source", action="append", default=[], help="Editable SVG/spec path (repeatable)")
    parser.add_argument("--export-file", action="append", default=[], help="Exported PDF/PNG/TIFF path (repeatable)")
    parser.add_argument("--provenance-json", default="", help="Path to provenance_map.json")
    parser.add_argument("--changelog-json", default="", help="Path to change_log.json")
    parser.add_argument("--audit-json", default="", help="Path to export_audit.json")
    parser.add_argument("--data-mapping-json", default="", help="Path to data_mapping.json")
    parser.add_argument("--extra-fields-json", default="", help="Optional JSON file with extra contract fields")
    parser.add_argument("--uncertainty", action="append", default=[], help="Explicit uncertainty note (repeatable)")
    parser.add_argument("--out", default="/app/output/result.json", help="Output result.json path")
    args = parser.parse_args()

    case_data = load_json_if_exists(args.case_json) or {}
    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown-case"

    editable_records = [verify_artifact(p) for p in args.editable_source]
    export_records = [verify_artifact(p) for p in args.export_file]

    missing_files = [
        r["path"] for r in editable_records + export_records if not r["exists"]
    ]
    effective_status = args.status
    uncertainties: List[Any] = list(args.uncertainty)
    if missing_files:
        uncertainties.append(
            f"Declared artifact file(s) missing on disk at packaging time: {missing_files}"
        )
        if effective_status == "completed":
            effective_status = "partial"

    prov = load_json_if_exists(args.provenance_json)
    changelog = load_json_if_exists(args.changelog_json)
    audit = load_json_if_exists(args.audit_json)
    data_map = load_json_if_exists(args.data_mapping_json)
    extra = load_json_if_exists(args.extra_fields_json)

    if isinstance(prov, dict) and prov.get("uncertainties"):
        uncertainties.extend(prov["uncertainties"])

    result: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "case_id": case_id,
        "status": effective_status,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "summary": args.summary,
        "editable_source": {
            "files": editable_records,
            "primary_svg": next(
                (r["path"] for r in editable_records if r["exists"] and r["path"].lower().endswith(".svg")),
                None,
            ),
        },
        "exports": {
            "files": export_records,
            "pdf": next(
                (r["path"] for r in export_records if r["exists"] and r["path"].lower().endswith(".pdf")),
                None,
            ),
            "png": next(
                (r["path"] for r in export_records if r["exists"] and r["path"].lower().endswith(".png")),
                None,
            ),
            "audit_status": audit.get("overall_status") if isinstance(audit, dict) else None,
            "audit_path": args.audit_json or None,
        },
        "provenance_and_changes": {
            "provenance_map_path": args.provenance_json or None,
            "element_count": len(prov.get("elements", [])) if isinstance(prov, dict) else 0,
            "sources": prov.get("sources", []) if isinstance(prov, dict) else [],
            "change_log_path": args.changelog_json or None,
            "change_summary": changelog.get("summary") if isinstance(changelog, dict) else None,
            "data_mapping_path": args.data_mapping_json or None,
            "data_legend_verified": data_map.get("legend_bijection_verified")
            if isinstance(data_map, dict)
            else None,
        },
        "uncertainties": uncertainties,
    }

    # Merge any case-specific extra output_contract fields without overwriting verified core fields
    if isinstance(extra, dict):
        protected = {"schema_version", "case_id", "status", "generated_at_utc", "editable_source", "exports", "provenance_and_changes"}
        for k, v in extra.items():
            if k not in protected:
                result[k] = v

    # Check if case.json declares expected output_contract keys (dict or list) and report coverage
    contract = case_data.get("output_contract")
    missing_contract_keys: List[str] = []
    expected_keys: List[str] = []
    if isinstance(contract, dict):
        expected_keys = (
            list(contract.get("required_fields", []))
            or list(contract.get("fields", []))
            or [k for k in contract.keys() if k not in {"required_fields", "fields", "description", "schema"}]
        )
    elif isinstance(contract, list):
        expected_keys = [str(k) for k in contract]
    if expected_keys:
        for k in expected_keys:
            if k not in result:
                missing_contract_keys.append(k)
        result["output_contract_check"] = {
            "expected_keys": expected_keys,
            "missing_keys": missing_contract_keys,
        }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "written": str(out_path),
                "case_id": case_id,
                "status": effective_status,
                "verified_editable": sum(1 for r in editable_records if r["exists"]),
                "verified_exports": sum(1 for r in export_records if r["exists"]),
                "missing_files": missing_files,
                "missing_contract_keys": missing_contract_keys,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not missing_files else 1


if __name__ == "__main__":
    raise SystemExit(main())
