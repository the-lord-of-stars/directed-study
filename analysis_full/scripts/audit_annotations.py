"""Read-only audit of existing production annotation records. Produces a
review report; NEVER auto-overwrites a record.

Structural checks (all sessions in scope):
  - phase_ids contiguous starting at 1
  - phase ranges chronological and non-overlapping
  - every evidence_turn_id exists in that session's compact_view
  - every evidence_turn_id lies within its OWN phase's [start_turn, end_turn]
  - session.mode_trajectory / phase_count match the actual phase records
  - transition count == max(phase_count - 1, 0)
  - every enum-valued field (observed_autonomy_mode, boundary_event,
    confidence, task_phase_family) is a canonical value from taxonomy.py

Consistency-review checks (flagged for human review, not auto-corrected):
  - boundary_event == "approval" with observed_autonomy_mode != L4
  - rationale mentions commit/push/PR/merge/deploy AND mode is L1 or L3
  - boundary_event == "user_supplied_plan" with mode != L1 when the
    rationale says the plan was exact/step-by-step

Usage:
    python analysis_full/scripts/audit_annotations.py --cohort analysis_full/cohorts/sonnet_first_100.json
    python analysis_full/scripts/audit_annotations.py --all-completed
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import taxonomy as tax  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
COMPACT_DIR = AF / "compact_views"
ANN_DIR = AF / "annotations"


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _compact_view_turn_ids(sid: str) -> set[int] | None:
    p = COMPACT_DIR / f"{sid}.json"
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    ids = set()
    for t in data["turns"]:
        ids.add(t["turn"])
        if t.get("end_turn") is not None:
            ids.update(range(t["turn"], t["end_turn"] + 1))
    return ids


COMMIT_PUSH_PR_PATTERN = re.compile(r"\b(commit|push|pull request|\bpr\b|merge|deploy)\b", re.IGNORECASE)
EXACT_PLAN_PATTERN = re.compile(r"\b(exact plan|step[- ]by[- ]step|file[- ]by[- ]file|numbered list|detailed plan|"
                                 r"precise (steps|instructions)|followed the plan exactly)\b", re.IGNORECASE)


def audit_session(session: dict, phases: list[dict], transitions: list[dict]) -> list[dict]:
    findings = []
    sid = session["session_id"]

    def flag(phase_id, category, detail, phase=None):
        findings.append({
            "session_id": sid, "phase_id": phase_id, "category": category, "detail": detail,
            "current_mode": (phase or {}).get("observed_autonomy_mode"),
            "boundary_event": (phase or {}).get("boundary_event"),
            "evidence_turn_ids": (phase or {}).get("evidence_turn_ids"),
            "rationale": (phase or {}).get("rationale"),
        })

    phases_sorted = sorted(phases, key=lambda p: p["phase_id"])

    # -- contiguity --
    expected_ids = list(range(1, len(phases_sorted) + 1))
    actual_ids = [p["phase_id"] for p in phases_sorted]
    if actual_ids != expected_ids:
        flag(None, "structural_noncontiguous_phase_ids", f"expected {expected_ids}, got {actual_ids}")

    # -- chronological / non-overlapping --
    for a, b in zip(phases_sorted, phases_sorted[1:]):
        if b["start_turn"] <= a["end_turn"]:
            flag(b["phase_id"], "structural_overlap",
                 f"phase {a['phase_id']} ends at {a['end_turn']}, phase {b['phase_id']} starts at {b['start_turn']}")
        if a["start_turn"] > a["end_turn"]:
            flag(a["phase_id"], "structural_inverted_range", f"start_turn {a['start_turn']} > end_turn {a['end_turn']}")

    # -- evidence_turn_ids validity --
    valid_turns = _compact_view_turn_ids(sid)
    for p in phases_sorted:
        for tid in p.get("evidence_turn_ids", []) or []:
            if valid_turns is not None and tid not in valid_turns:
                flag(p["phase_id"], "evidence_turn_not_in_compact_view",
                     f"turn {tid} absent from compact_views/{sid}.json", phase=p)
            if not (p["start_turn"] <= tid <= p["end_turn"]):
                flag(p["phase_id"], "evidence_turn_outside_phase_range",
                     f"turn {tid} outside phase range [{p['start_turn']}, {p['end_turn']}]", phase=p)

    # -- mode_trajectory / phase_count consistency --
    actual_modes = [p["observed_autonomy_mode"] for p in phases_sorted]
    if session.get("phase_count") != len(phases_sorted):
        flag(None, "session_phase_count_mismatch",
             f"session.phase_count={session.get('phase_count')} but {len(phases_sorted)} phase records exist")
    if session.get("mode_trajectory") != actual_modes:
        flag(None, "session_mode_trajectory_mismatch",
             f"session.mode_trajectory={session.get('mode_trajectory')} but phases show {actual_modes}")

    # -- transition count --
    expected_transitions = max(len(phases_sorted) - 1, 0)
    if len(transitions) != expected_transitions:
        flag(None, "transition_count_mismatch",
             f"expected {expected_transitions} transitions (phase_count-1), found {len(transitions)}")

    # -- canonical enum membership (defense in depth; should already be enforced upstream) --
    for p in phases_sorted:
        if p.get("observed_autonomy_mode") not in tax.VALID_MODES:
            flag(p["phase_id"], "invalid_enum_observed_autonomy_mode", p.get("observed_autonomy_mode"), phase=p)
        if p.get("boundary_event") not in tax.VALID_BOUNDARY_EVENTS:
            flag(p["phase_id"], "invalid_enum_boundary_event", p.get("boundary_event"), phase=p)
        if p.get("confidence") not in tax.VALID_CONFIDENCE:
            flag(p["phase_id"], "invalid_enum_confidence", p.get("confidence"), phase=p)
        family = p.get("task_phase_family")
        if family is not None and family not in tax.VALID_TASK_PHASE_FAMILIES:
            flag(p["phase_id"], "invalid_enum_task_phase_family", family, phase=p)

    # -- consistency review: approval boundary_event with non-L4 mode --
    for p in phases_sorted:
        if p.get("boundary_event") == "approval" and p.get("observed_autonomy_mode") != "L4":
            flag(p["phase_id"], "review_approval_not_L4",
                 f"boundary_event=approval but mode={p.get('observed_autonomy_mode')}", phase=p)

    # -- consistency review: commit/push/PR rationale labeled L1 or L3 --
    for p in phases_sorted:
        rationale = p.get("rationale") or ""
        if COMMIT_PUSH_PR_PATTERN.search(rationale) and p.get("observed_autonomy_mode") in ("L1", "L3"):
            flag(p["phase_id"], "review_commit_push_pr_rationale_L1_or_L3",
                 f"rationale mentions commit/push/PR/merge/deploy but mode={p.get('observed_autonomy_mode')}", phase=p)

    # -- consistency review: user_supplied_plan outside L1 with exact-plan language --
    for p in phases_sorted:
        rationale = p.get("rationale") or ""
        if (p.get("boundary_event") == "user_supplied_plan" and p.get("observed_autonomy_mode") != "L1"
                and EXACT_PLAN_PATTERN.search(rationale)):
            flag(p["phase_id"], "review_user_supplied_plan_not_L1",
                 f"boundary_event=user_supplied_plan, rationale suggests an exact/step-by-step plan, "
                 f"but mode={p.get('observed_autonomy_mode')}", phase=p)

    return findings


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--cohort", type=Path)
    g.add_argument("--all-completed", action="store_true")
    args = ap.parse_args()

    sessions = _load_jsonl(ANN_DIR / "sessions.jsonl")
    phases = _load_jsonl(ANN_DIR / "phases.jsonl")
    transitions = _load_jsonl(ANN_DIR / "transitions.jsonl")

    if args.cohort:
        scope = set(json.loads(args.cohort.read_text()))
        sessions = [s for s in sessions if s["session_id"] in scope]

    phases_by_sid = defaultdict(list)
    for p in phases:
        phases_by_sid[p["session_id"]].append(p)
    transitions_by_sid = defaultdict(list)
    for t in transitions:
        transitions_by_sid[t["session_id"]].append(t)

    all_findings = []
    for s in sessions:
        sid = s["session_id"]
        all_findings.extend(audit_session(s, phases_by_sid.get(sid, []), transitions_by_sid.get(sid, [])))

    by_category = defaultdict(int)
    for f in all_findings:
        by_category[f["category"]] += 1

    report = {
        "sessions_audited": len(sessions),
        "total_findings": len(all_findings),
        "findings_by_category": dict(sorted(by_category.items(), key=lambda kv: -kv[1])),
        "findings": all_findings,
    }
    (AF / "reports").mkdir(exist_ok=True)
    out_path = AF / "reports" / "sonnet_first_100_audit.json"
    out_path.write_text(json.dumps(report, indent=2, default=str))

    print(f"Audited {len(sessions)} sessions.")
    print(f"Total findings: {len(all_findings)}")
    for cat, n in report["findings_by_category"].items():
        print(f"  {cat}: {n}")
    print(f"\nFull report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
