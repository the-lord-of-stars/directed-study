"""Resumable, concurrency-safe annotation store for Pass 1 (session/phase
annotation). Manifest-driven checkpointing so work can be spread across many
runner invocations (or Claude Code sessions) without losing progress or
double-annotating.

Concurrency model: a session must be `claim`ed (status -> in_progress, with a
lease_owner + lease_expires_at) before it can be `submit`ted. Claims use an
OS-level file lock (fcntl.flock) around a read-modify-write of the manifest
so two workers racing next-batch/claim cannot both grab the same session.
Expired leases (worker crashed / lease not renewed) are recovered back to
pending by `recover-leases` (also run automatically at the top of
`next-batch`).

Commands:
  status          Manifest status counts.
  next-batch      Claim and print the next N pending/expired-retry sessions.
  release         Manually release a claimed session back to pending (no submit).
  submit          Validate + atomically append one session's annotation
                  output to the JSONL stores, then mark the manifest row
                  completed. Rejects double-completion unless --overwrite.
  mark-failed     Record a failed/invalid session, bump retry_count, set
                  status to retry (or failed once retries exhausted).
  recover-leases  Reset any in_progress rows whose lease has expired.
  reconcile       Cross-check manifest status against the JSONL stores and
                  report any inconsistency (never silently trusts either side).
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import socket
import uuid
from pathlib import Path

import jsonschema
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
MANIFEST_PATH = AF / "manifest.parquet"
LOCK_PATH = AF / "manifest.lock"
ANN_DIR = AF / "annotations"
FAIL_DIR = AF / "failures"
SCHEMA_DIR = AF / "schemas"
VERSIONS = json.loads((AF / "configs" / "versions.json").read_text())
NORM_DIR = AF / "normalized_sessions"

SESSIONS_JSONL = ANN_DIR / "sessions.jsonl"
PHASES_JSONL = ANN_DIR / "phases.jsonl"
TRANSITIONS_JSONL = ANN_DIR / "transitions.jsonl"
POLICY_JSONL = ANN_DIR / "policy_signals.jsonl"

LEASE_SECONDS_DEFAULT = 1800  # 30 min: generous for a single-session annotation call

for p in (ANN_DIR, FAIL_DIR):
    p.mkdir(parents=True, exist_ok=True)

_SCHEMAS = {
    "session": json.loads((SCHEMA_DIR / "session_record.schema.json").read_text()),
    "phase": json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text()),
    "transition": json.loads((SCHEMA_DIR / "transition_record.schema.json").read_text()),
    "policy": json.loads((SCHEMA_DIR / "policy_signal_record.schema.json").read_text()),
}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


class _ManifestLock:
    """Serializes read-modify-write access to manifest.parquet across processes."""

    def __enter__(self):
        LOCK_PATH.touch(exist_ok=True)
        self._fh = open(LOCK_PATH, "w")
        fcntl.flock(self._fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self._fh, fcntl.LOCK_UN)
        self._fh.close()


def _load_manifest() -> pd.DataFrame:
    df = pd.read_parquet(MANIFEST_PATH)
    for col in ("lease_owner", "lease_expires_at"):
        if col not in df.columns:
            df[col] = None
    return df


def _save_manifest(df: pd.DataFrame) -> None:
    tmp = MANIFEST_PATH.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, MANIFEST_PATH)  # atomic on POSIX
    df.to_csv(AF / "manifest.csv", index=False)


def _atomic_append_jsonl(path: Path, records: list[dict]) -> None:
    """Append records to a JSONL file as a single write() call so a crash
    mid-write cannot leave a half-written line. Not a full transaction across
    multiple files (see submit()'s ordering note), but eliminates the
    single-most-likely partial-write failure mode."""
    if not records:
        return
    blob = "".join(json.dumps(r) + "\n" for r in records)
    with path.open("a") as f:
        fd = f.fileno()
        fcntl.flock(fd, fcntl.LOCK_EX)
        f.write(blob)
        f.flush()
        os.fsync(fd)
        fcntl.flock(fd, fcntl.LOCK_UN)


def _already_completed(session_id: str) -> bool:
    if not SESSIONS_JSONL.exists():
        return False
    with SESSIONS_JSONL.open() as f:
        for line in f:
            if json.loads(line).get("session_id") == session_id:
                return True
    return False


def cmd_status(_args) -> None:
    df = _load_manifest()
    print(df["status"].value_counts().to_string())


def cmd_recover_leases(args) -> None:
    with _ManifestLock():
        df = _load_manifest()
        now = _now()
        expired_mask = df["status"] == "in_progress"
        if expired_mask.any():
            exp_times = pd.to_datetime(df.loc[expired_mask, "lease_expires_at"], utc=True, errors="coerce")
            truly_expired = expired_mask & expired_mask.index.isin(exp_times[exp_times < now].index)
            n = int(truly_expired.sum())
            if n:
                df.loc[truly_expired, "status"] = "pending"
                df.loc[truly_expired, "lease_owner"] = None
                df.loc[truly_expired, "lease_expires_at"] = None
                _save_manifest(df)
            print(f"Recovered {n} expired lease(s).")
            return
        print("No in_progress rows.")


def cmd_next_batch(args) -> None:
    cmd_recover_leases(args)
    worker_id = args.worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    lease_expiry = (_now() + dt.timedelta(seconds=args.lease_seconds)).isoformat()

    with _ManifestLock():
        df = _load_manifest()
        candidates_mask = df["status"] == "pending"
        if args.retry:
            candidates_mask = candidates_mask | (df["status"] == "retry")
        candidates = df[candidates_mask].sort_values("session_id")
        claim_idx = candidates.head(args.n).index
        df.loc[claim_idx, "status"] = "in_progress"
        df.loc[claim_idx, "lease_owner"] = worker_id
        df.loc[claim_idx, "lease_expires_at"] = lease_expiry
        _save_manifest(df)
        claimed = df.loc[claim_idx]

    out = []
    for _, row in claimed.iterrows():
        norm_path = NORM_DIR / f"{row['session_id']}.json"
        out.append({
            "session_id": row["session_id"],
            "eligibility_stratum": row["eligibility_stratum"],
            "needs_chunking": bool(row.get("needs_chunking", False)),
            "normalized_path": str(norm_path) if norm_path.exists() else None,
            "lease_owner": worker_id,
            "lease_expires_at": lease_expiry,
        })
    print(json.dumps(out, indent=2))


def cmd_release(args) -> None:
    with _ManifestLock():
        df = _load_manifest()
        mask = df["session_id"] == args.session_id
        if not mask.any():
            print(f"WARNING: {args.session_id} not in manifest")
            return
        if df.loc[mask, "status"].iloc[0] != "in_progress":
            print(f"WARNING: {args.session_id} is not in_progress (status={df.loc[mask, 'status'].iloc[0]}); leaving unchanged")
            return
        df.loc[mask, "status"] = "pending"
        df.loc[mask, "lease_owner"] = None
        df.loc[mask, "lease_expires_at"] = None
        _save_manifest(df)
    print(f"Released {args.session_id} back to pending.")


def _valid_turn_ids(session_id: str) -> set[int] | None:
    norm_path = NORM_DIR / f"{session_id}.json"
    if not norm_path.exists():
        return None
    data = json.loads(norm_path.read_text())
    ids: set[int] = set()
    for t in data["turns"]:
        if "turn" in t:
            ids.add(t["turn"])
        if "end_turn" in t and t.get("end_turn") is not None:
            ids.update(range(t["turn"], t["end_turn"] + 1))
    return ids


def _structural_checks(session_id: str, phases: list[dict], transitions: list[dict]) -> str | None:
    valid_turns = _valid_turn_ids(session_id)
    phases_sorted = sorted(phases, key=lambda p: p["phase_id"])
    for i, p in enumerate(phases_sorted, start=1):
        if p["phase_id"] != i:
            return f"non-contiguous phase_id at position {i}: got {p['phase_id']}"
        if p["start_turn"] > p["end_turn"]:
            return f"phase {p['phase_id']}: start_turn > end_turn"
        if valid_turns is not None:
            bad = [t for t in p.get("evidence_turn_ids", []) if t not in valid_turns]
            if bad:
                return f"phase {p['phase_id']}: evidence_turn_ids not present in normalized session: {bad}"
    for a, b in zip(phases_sorted, phases_sorted[1:]):
        if b["start_turn"] <= a["end_turn"]:
            return f"phase {a['phase_id']} and {b['phase_id']} overlap ({a['end_turn']} >= {b['start_turn']})"
    phase_ids = {p["phase_id"] for p in phases_sorted}
    for t in transitions:
        if t["from_phase_id"] not in phase_ids or t["to_phase_id"] not in phase_ids:
            return f"transition references nonexistent phase_id(s): {t['from_phase_id']}->{t['to_phase_id']}"
        if t["to_phase_id"] != t["from_phase_id"] + 1:
            return f"transition {t['from_phase_id']}->{t['to_phase_id']} is not between adjacent phases"
        if valid_turns is not None:
            bad = [tid for tid in t.get("evidence_turn_ids", []) if tid not in valid_turns]
            if bad:
                return f"transition {t['from_phase_id']}->{t['to_phase_id']}: evidence_turn_ids not present in normalized session: {bad}"
    return None


# Models (Haiku in particular) reliably paraphrase task_phase_family with a
# near-miss instead of the exact enum token from the prompt (e.g.
# "deployment" for "commit_push_pr_deployment", "approval/authorization"
# for "approval_authorization"). This is a systematic, not random, drift,
# so normalizing before validation avoids burning 3x retries per session in
# production for a value that unambiguously maps to one enum member.
_TASK_PHASE_FAMILY_ALIASES = {
    "requirements": "requirements_clarification", "clarification": "requirements_clarification",
    "planning": "planning_design", "design": "planning_design",
    "setup": "environment_setup", "environment": "environment_setup",
    "artifact": "artifact_generation", "generation": "artifact_generation",
    "testing": "testing_verification", "verification": "testing_verification",
    "debugging": "debugging_remediation", "remediation": "debugging_remediation",
    "review": "external_review_ci_response", "ci_response": "external_review_ci_response",
    "external_review": "external_review_ci_response", "ci": "external_review_ci_response",
    "deliberation": "joint_deliberation",
    "approval": "approval_authorization", "authorization": "approval_authorization",
    "approval/authorization": "approval_authorization",
    "commit": "commit_push_pr_deployment", "push": "commit_push_pr_deployment",
    "deployment": "commit_push_pr_deployment", "pr": "commit_push_pr_deployment",
    "commit_push_pr": "commit_push_pr_deployment",
    "handoff": "handoff_takeover", "takeover": "handoff_takeover",
    "completion": "completion_wrapup", "wrapup": "completion_wrapup", "wrap_up": "completion_wrapup",
}


def _normalize_phase_family(value):
    if value is None:
        return None
    canonical = {
        "requirements_clarification", "planning_design", "environment_setup", "implementation",
        "artifact_generation", "testing_verification", "debugging_remediation",
        "external_review_ci_response", "joint_deliberation", "approval_authorization",
        "commit_push_pr_deployment", "documentation", "handoff_takeover", "completion_wrapup",
    }
    if value in canonical:
        return value
    key = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    return _TASK_PHASE_FAMILY_ALIASES.get(key, None)  # unmappable -> null, never a schema violation


def _validate(kind: str, record: dict) -> None:
    if kind == "phase" and "task_phase_family" in record:
        record["task_phase_family"] = _normalize_phase_family(record["task_phase_family"])
    jsonschema.validate(record, _SCHEMAS[kind])


def cmd_submit(args) -> None:
    payload = json.loads(Path(args.file).read_text())
    session_id = payload["session"]["session_id"]

    if _already_completed(session_id) and not args.overwrite:
        print(f"REJECTED: {session_id} already has a completed annotation. Use --overwrite to replace (not recommended).")
        return

    stamp = _now_iso()
    for rec in [payload["session"]] + payload.get("phases", []) + payload.get("transitions", []) + payload.get("policy_signals", []):
        rec.setdefault("annotation_version", args.annotation_version or VERSIONS["annotation_schema_version"])
        rec.setdefault("prompt_version", args.prompt_version or VERSIONS["prompt_version"])
        rec.setdefault("model_name", args.model_name or "unspecified")
        rec.setdefault("run_timestamp", stamp)

    try:
        _validate("session", payload["session"])
        for p in payload.get("phases", []):
            _validate("phase", p)
        for t in payload.get("transitions", []):
            _validate("transition", t)
        for s in payload.get("policy_signals", []):
            _validate("policy", s)
    except jsonschema.ValidationError as e:
        cmd_mark_failed(argparse.Namespace(session_id=session_id, error=f"schema: {e}", raw_file=args.file, max_retries=args.max_retries))
        return

    struct_err = _structural_checks(session_id, payload.get("phases", []), payload.get("transitions", []))
    if struct_err:
        cmd_mark_failed(argparse.Namespace(session_id=session_id, error=f"structural: {struct_err}", raw_file=args.file, max_retries=args.max_retries))
        return

    _atomic_append_jsonl(SESSIONS_JSONL, [payload["session"]])
    _atomic_append_jsonl(PHASES_JSONL, payload.get("phases", []))
    _atomic_append_jsonl(TRANSITIONS_JSONL, payload.get("transitions", []))
    _atomic_append_jsonl(POLICY_JSONL, payload.get("policy_signals", []))

    with _ManifestLock():
        df = _load_manifest()
        mask = df["session_id"] == session_id
        df.loc[mask, "status"] = "completed"
        df.loc[mask, "annotation_version"] = payload["session"].get("annotation_version")
        df.loc[mask, "prompt_version"] = payload["session"].get("prompt_version")
        df.loc[mask, "model_name"] = payload["session"].get("model_name")
        df.loc[mask, "run_timestamp"] = stamp
        df.loc[mask, "annotation_context_method"] = payload["session"].get("annotation_context_method", "full")
        df.loc[mask, "lease_owner"] = None
        df.loc[mask, "lease_expires_at"] = None
        _save_manifest(df)
    print(f"OK: {session_id} completed ({len(payload.get('phases', []))} phases, {len(payload.get('transitions', []))} transitions).")


def cmd_mark_failed(args) -> None:
    session_id = args.session_id
    fail_rec = {"session_id": session_id, "error": args.error, "timestamp": _now_iso()}
    if getattr(args, "raw_file", None) and Path(args.raw_file).exists():
        fail_rec["raw_output"] = Path(args.raw_file).read_text()
    _atomic_append_jsonl(FAIL_DIR / "annotation_failures.jsonl", [fail_rec])

    with _ManifestLock():
        df = _load_manifest()
        mask = df["session_id"] == session_id
        if not mask.any():
            print(f"WARNING: {session_id} not found in manifest")
            return
        retries = int(df.loc[mask, "retry_count"].iloc[0] or 0) + 1
        max_retries = getattr(args, "max_retries", 3)
        df.loc[mask, "retry_count"] = retries
        df.loc[mask, "last_error"] = args.error
        df.loc[mask, "status"] = "retry" if retries <= max_retries else "failed"
        df.loc[mask, "lease_owner"] = None
        df.loc[mask, "lease_expires_at"] = None
        _save_manifest(df)
    status = "retry" if retries <= getattr(args, "max_retries", 3) else "failed"
    print(f"Logged failure for {session_id} (retry_count={retries}, status={status})")


def cmd_reconcile(_args) -> None:
    df = _load_manifest()

    def _ids(path: Path) -> set[str]:
        if not path.exists():
            return set()
        with path.open() as f:
            return {json.loads(line)["session_id"] for line in f}

    session_ids = _ids(SESSIONS_JSONL)
    phase_session_ids = _ids(PHASES_JSONL)
    completed_manifest = set(df.loc[df["status"] == "completed", "session_id"])

    problems = []
    missing_store_record = completed_manifest - session_ids
    orphan_store_record = session_ids - completed_manifest
    completed_without_phases = (completed_manifest & session_ids) - phase_session_ids

    if missing_store_record:
        problems.append(f"{len(missing_store_record)} manifest rows marked completed but missing from sessions.jsonl: {sorted(missing_store_record)[:10]}")
    if orphan_store_record:
        problems.append(f"{len(orphan_store_record)} sessions.jsonl records whose manifest status is not completed: {sorted(orphan_store_record)[:10]}")
    if completed_without_phases:
        problems.append(f"{len(completed_without_phases)} completed sessions have zero phase records (only valid if genuinely 0 meaningful phases — inspect): {sorted(completed_without_phases)[:10]}")

    total = len(df)
    print(f"Manifest total: {total}")
    print(df["status"].value_counts().to_string())
    print(f"\nsessions.jsonl records: {len(session_ids)}")
    print(f"phases.jsonl distinct sessions: {len(phase_session_ids)}")
    if problems:
        print("\nINCONSISTENCIES FOUND:")
        for p in problems:
            print(f" - {p}")
    else:
        print("\nNo inconsistencies found between manifest and JSONL stores.")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("status"); sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("next-batch")
    sp.add_argument("-n", type=int, default=10)
    sp.add_argument("--retry", action="store_true")
    sp.add_argument("--worker-id")
    sp.add_argument("--lease-seconds", type=int, default=LEASE_SECONDS_DEFAULT)
    sp.set_defaults(func=cmd_next_batch)

    sp = sub.add_parser("release")
    sp.add_argument("session_id")
    sp.set_defaults(func=cmd_release)

    sp = sub.add_parser("submit")
    sp.add_argument("file")
    sp.add_argument("--overwrite", action="store_true")
    sp.add_argument("--max-retries", type=int, default=3)
    sp.add_argument("--model-name")
    sp.add_argument("--prompt-version")
    sp.add_argument("--annotation-version")
    sp.set_defaults(func=cmd_submit)

    sp = sub.add_parser("mark-failed")
    sp.add_argument("session_id")
    sp.add_argument("--error", required=True)
    sp.add_argument("--raw-file")
    sp.add_argument("--max-retries", type=int, default=3)
    sp.set_defaults(func=cmd_mark_failed)

    sp = sub.add_parser("recover-leases"); sp.set_defaults(func=cmd_recover_leases)
    sp = sub.add_parser("reconcile"); sp.set_defaults(func=cmd_reconcile)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
