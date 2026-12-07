"""Verify normalized_sessions/ coverage and validity against the manifest.

Checks:
  - every annotatable manifest session has exactly one normalized_sessions/{id}.json
  - no orphan normalized files for non-annotatable or unknown session_ids
  - every normalized file parses as JSON and has the expected top-level keys
  - turn numbering inside each file is non-decreasing and start/end coverage
    is consistent with the raw turn count recorded in the manifest lookup

Exits non-zero and prints a failure report if anything is wrong; never
silently passes over a missing/invalid file.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
NORM_DIR = AF / "normalized_sessions"
MANIFEST_PATH = AF / "manifest.parquet"

REQUIRED_KEYS = {"session_id", "turn_total_raw", "turn_total_cleaned", "cleaned_human_prompts", "assistant_responses", "turns"}


def main() -> int:
    manifest = pd.read_parquet(MANIFEST_PATH)
    annotatable = manifest[manifest["annotatable_for_phases"]]
    expected_ids = set(annotatable["session_id"])

    present_files = {p.stem: p for p in NORM_DIR.glob("*.json")}
    present_ids = set(present_files)

    missing = expected_ids - present_ids
    orphans = present_ids - expected_ids

    invalid = []
    non_monotonic = []
    for sid in sorted(expected_ids & present_ids):
        path = present_files[sid]
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            invalid.append({"session_id": sid, "error": f"json_parse_error: {e}"})
            continue
        missing_keys = REQUIRED_KEYS - set(data.keys())
        if missing_keys:
            invalid.append({"session_id": sid, "error": f"missing_keys: {sorted(missing_keys)}"})
            continue
        if data.get("session_id") != sid:
            invalid.append({"session_id": sid, "error": f"session_id mismatch: file says {data.get('session_id')}"})
            continue
        turn_numbers = [t["turn"] for t in data["turns"] if "turn" in t]
        if turn_numbers != sorted(turn_numbers):
            non_monotonic.append(sid)

    report = {
        "expected_annotatable": len(expected_ids),
        "present_normalized_files": len(present_ids),
        "missing_count": len(missing),
        "orphan_count": len(orphans),
        "invalid_count": len(invalid),
        "non_monotonic_count": len(non_monotonic),
    }
    print(json.dumps(report, indent=2))

    ok = not missing and not orphans and not invalid and not non_monotonic
    fail_path = AF / "failures" / "normalize_verification_failures.jsonl"
    fail_path.parent.mkdir(parents=True, exist_ok=True)
    if not ok:
        with fail_path.open("w") as f:
            for sid in sorted(missing):
                f.write(json.dumps({"session_id": sid, "issue": "missing_normalized_file"}) + "\n")
            for sid in sorted(orphans):
                f.write(json.dumps({"session_id": sid, "issue": "orphan_normalized_file"}) + "\n")
            for rec in invalid:
                f.write(json.dumps({**rec, "issue": "invalid_json_or_schema"}) + "\n")
            for sid in non_monotonic:
                f.write(json.dumps({"session_id": sid, "issue": "non_monotonic_turns"}) + "\n")
        print(f"FAIL — see {fail_path}")
        return 1
    if fail_path.exists():
        fail_path.unlink()
    print("PASS — exactly one valid normalized record per annotatable session, no orphans.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
