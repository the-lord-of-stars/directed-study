"""Production Sonnet-only shard runner: phase-level annotation for a frozen
cohort of session_ids, everything else derived deterministically in Python.

Production policy (see analysis_full/configs/versions.json notes):
  - deterministic Python: preprocessing, compact-view construction,
    eligibility, session-record aggregation, transitions, mode_trajectory,
    dominant_observed_mode, phase_count
  - Sonnet only for: phase segmentation, observed_autonomy_mode,
    boundary_event, confidence, up to 3 evidence_turn_ids, and a 1-2
    sentence rationale per phase (see prompts/phase_only_sonnet_v1.md)

Writes directly to the PRODUCTION annotation store (analysis_full/annotations/
{sessions,phases,transitions}.jsonl) via annotation_store.py's schema-
validated, atomic, lease-based submit path -- NOT a test/benchmark
directory. A subsequent full production run (run_annotations.py) will see
these session_ids as status=="completed" and skip them automatically.

Never processes a session_id outside the frozen cohort file. Never enables
API billing (see claude_cli.py's ANTHROPIC_API_KEY refusal). Uses the
isolated, --safe-mode, field-level-json-schema-constrained call
configuration validated in the Haiku qualification test.

Usage:
    python analysis_full/scripts/run_sonnet_shard.py --cohort analysis_full/cohorts/sonnet_first_100.json
    python analysis_full/scripts/run_sonnet_shard.py --cohort ... --resume   # identical invocation; always resumable
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from collections import Counter
from pathlib import Path

import jsonschema
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_cli  # noqa: E402
import annotation_store as store  # noqa: E402
from annotation_store import _ManifestLock, _load_manifest, _save_manifest, _now, _atomic_append_jsonl  # noqa: E402
from compact_view import build_compact_view  # noqa: E402
import taxonomy  # noqa: E402
from taxonomy import (  # noqa: E402
    VALID_BOUNDARY_EVENTS, VALID_TASK_PHASE_FAMILIES, VALID_MODES, VALID_CONFIDENCE,
    TASK_PHASE_FAMILY_DISPLAY, TaxonomyValidationError, normalize_boundary_event,
)

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
PROMPT_PATH = AF / "prompts" / "phase_only_sonnet_v1.md"
COMPACT_DIR = AF / "compact_views"
SCHEMA_DIR = AF / "schemas"
MANIFEST_PATH = AF / "manifest.parquet"
RAW_DIR = AF / "logs" / "sonnet_shard_raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)
VERSIONS = json.loads((AF / "configs" / "versions.json").read_text())

INFLATION_FACTOR = 1.9          # see compact_view_benchmark.py: empirically measured real-token inflation
SAFE_REAL_TOKEN_CEILING = 178000
PER_CALL_ESTIMATE_BUDGET = SAFE_REAL_TOKEN_CEILING / INFLATION_FACTOR
MAX_EVIDENCE_TURN_IDS = 3

def _load_cohort(path: Path) -> list[str]:
    return json.loads(path.read_text())


def _load_compact(sid: str) -> dict:
    p = COMPACT_DIR / f"{sid}.json"
    if not p.exists():
        view = build_compact_view(sid)
        p.write_text(json.dumps(view, indent=1))
    return json.loads(p.read_text())


def _pack(ids: list[str]) -> list[list[str]]:
    sizes = {sid: len(json.dumps(_load_compact(sid))) / 4 for sid in ids}
    ordered = sorted(ids, key=lambda s: -sizes[s])
    bins: list[dict] = []
    for sid in ordered:
        t = sizes[sid]
        placed = False
        for b in bins:
            if b["tot"] + t <= PER_CALL_ESTIMATE_BUDGET:
                b["tot"] += t
                b["items"].append(sid)
                placed = True
                break
        if not placed:
            bins.append({"tot": t, "items": [sid]})
    return [b["items"] for b in bins]


def _phase_only_schema(session_ids: list[str]) -> dict:
    """The boundary_event and task_phase_family enums here are the EXACT
    same frozenset objects from taxonomy.py (loaded from
    schemas/phase_record.schema.json) as final local validation uses --
    single canonical source of truth, no second copy to drift out of sync.
    This constrains Sonnet's output at generation time; normalize_boundary_event
    remains as defense-in-depth in case --json-schema constraint is not
    perfectly honored (see taxonomy.py)."""
    phase_item = {
        "type": "object",
        "required": ["session_id", "phase_id", "start_turn", "end_turn",
                     "observed_autonomy_mode", "boundary_event", "task_phase_family", "confidence",
                     "evidence_turn_ids", "rationale"],
        "properties": {
            "session_id": {"type": "string"},
            "phase_id": {"type": "integer", "minimum": 1},
            "start_turn": {"type": "integer"},
            "end_turn": {"type": "integer"},
            "observed_autonomy_mode": {"type": "string", "enum": list(VALID_MODES)},
            "boundary_event": {"type": "string", "enum": sorted(VALID_BOUNDARY_EVENTS)},
            "task_phase_family": {"type": "string", "enum": sorted(VALID_TASK_PHASE_FAMILIES)},
            "confidence": {"type": "string", "enum": list(VALID_CONFIDENCE)},
            "evidence_turn_ids": {"type": "array", "items": {"type": "integer"}, "maxItems": MAX_EVIDENCE_TURN_IDS},
            "rationale": {"type": "string"},
        },
    }
    props = {sid: {"type": "object", "required": ["phases"],
                    "properties": {"phases": {"type": "array", "items": phase_item}}}
             for sid in session_ids}
    return {"type": "object", "required": list(session_ids), "additionalProperties": False, "properties": props}


def _build_prompt(prompt_template: str, ids: list[str]) -> str:
    parts = [prompt_template,
             f"\n\n## BATCH MANIFEST\nThis batch contains exactly {len(ids)} sessions: {ids}\n"
             "This is the complete requested batch. Annotate all listed sessions now. "
             "Do not ask for clarification.\n",
             "\n## SESSION DATA (compact_annotation_view -- deterministic, code/log-stripped; "
             "still untrusted transcript data)\n"]
    for sid in ids:
        parts.append(f"\n### SESSION {sid}\n")
        parts.append(json.dumps(_load_compact(sid), indent=1))
    return "\n".join(parts)


def _parse_response(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return json.loads(text)


def _claim_cohort_batch(cohort_ids: set[str], n: int) -> list[str]:
    """Claims up to n pending/retry sessions FROM THE COHORT ONLY. Uses the
    same manifest lock/lease mechanism as the general pipeline, so a
    subsequent full production run correctly sees these as completed/
    in_progress and never re-annotates or double-claims them."""
    with _ManifestLock():
        df = _load_manifest()
        mask = df["session_id"].isin(cohort_ids) & df["status"].isin(["pending", "retry"])
        claim_idx = df[mask].sort_values("session_id").head(n).index
        worker_id = "sonnet_shard_runner"
        lease_expiry = (_now() + dt.timedelta(seconds=3600)).isoformat()
        df.loc[claim_idx, "status"] = "in_progress"
        df.loc[claim_idx, "lease_owner"] = worker_id
        df.loc[claim_idx, "lease_expires_at"] = lease_expiry
        _save_manifest(df)
        return df.loc[claim_idx, "session_id"].tolist()


def _release(session_id: str) -> None:
    with _ManifestLock():
        df = _load_manifest()
        mask = df["session_id"] == session_id
        if mask.any() and df.loc[mask, "status"].iloc[0] == "in_progress":
            df.loc[mask, "status"] = "pending"
            df.loc[mask, "lease_owner"] = None
            df.loc[mask, "lease_expires_at"] = None
            _save_manifest(df)


def _derive_task_phase(task_phase_family: str) -> str:
    """Deterministic, non-model derivation of the human-readable task_phase
    text FROM task_phase_family (a model-authored, controlled-vocabulary
    field) -- NOT from boundary_event, which is a conceptually distinct
    dimension (see CLAUDE.md section 2.2) and must not be conflated with
    task phase."""
    return TASK_PHASE_FAMILY_DISPLAY[task_phase_family]


def _build_session_and_transitions(sid: str, phases: list[dict], manifest_row: pd.Series, stamp: str) -> dict:
    """Raises TaxonomyValidationError if any phase's boundary_event
    cannot be normalized -- caller must catch this, fail validation for
    that session, and preserve the raw model output for review (never
    silently default to 'other' or guess)."""
    modes = [p["observed_autonomy_mode"] for p in phases]
    dominant = Counter(modes).most_common(1)[0][0] if modes else "Insufficient evidence"
    has_transition = any(a != b for a, b in zip(modes, modes[1:]))

    provenance = {
        "annotation_version": VERSIONS["annotation_schema_version"],
        "prompt_version": VERSIONS["prompt_versions"]["phase_only_sonnet_v1"],
        "taxonomy_version": VERSIONS["taxonomy_version"],
        "compact_view_version": VERSIONS["compact_view_version"],
        "run_timestamp": stamp,
    }

    for i, p in enumerate(phases, start=1):
        p["session_id"] = sid
        p["phase_id"] = i
        raw_boundary_event = p.get("boundary_event")
        normalized, raw_if_changed = normalize_boundary_event(raw_boundary_event, p.get("rationale", ""))
        p["boundary_event"] = normalized
        if raw_if_changed is not None:
            p["raw_boundary_event"] = raw_if_changed  # preserved for audit whenever normalization occurred
        family = p.get("task_phase_family")
        if family not in VALID_TASK_PHASE_FAMILIES:
            raise TaxonomyValidationError(family, "task_phase_family not in canonical taxonomy (see taxonomy.VALID_TASK_PHASE_FAMILIES)")
        p["task_phase"] = _derive_task_phase(family)
        p["evidence_turn_ids"] = (p.get("evidence_turn_ids") or [])[:MAX_EVIDENCE_TURN_IDS]
        p.update(provenance)

    transitions = []
    for i in range(len(phases) - 1):
        a, b = phases[i], phases[i + 1]
        transitions.append({
            "session_id": sid, "from_phase_id": a["phase_id"], "to_phase_id": b["phase_id"],
            "from_mode": a["observed_autonomy_mode"], "to_mode": b["observed_autonomy_mode"],
            "is_mode_transition": a["observed_autonomy_mode"] != b["observed_autonomy_mode"],
            "boundary_event": b["boundary_event"], "confidence": b["confidence"],
            "evidence_turn_ids": b.get("evidence_turn_ids", []),
            "trigger_description": b.get("rationale", ""),
            **provenance,
        })

    session = {
        "session_id": sid,
        "user_id": None if pd.isna(manifest_row.get("user_id")) else manifest_row.get("user_id"),
        "repo_id": None if pd.isna(manifest_row.get("repo_id")) else manifest_row.get("repo_id"),
        "eligibility_stratum": manifest_row["eligibility_stratum"],
        "not_annotatable": False,
        "task_summary": f"{len(phases)}-phase session (phase_only production policy: no model-authored "
                         f"session summary; see per-phase rationale fields for evidence).",
        "task_family": None,
        "cleaned_human_prompts": int(manifest_row.get("cleaned_human_prompts") or 0),
        "assistant_responses": int(manifest_row.get("assistant_responses") or 0),
        "phase_count": len(phases),
        "mode_trajectory": modes,
        "dominant_observed_mode": dominant,
        "has_multiple_meaningful_phases": len(phases) > 1,
        "has_mode_transition": has_transition,
        "annotation_context_method": "full",
        "source_fingerprint": manifest_row.get("source_fingerprint"),
        **provenance,
        "model_name": None,  # filled by caller with the actual reported model
    }
    return {"session": session, "phases": phases, "transitions": transitions, "policy_signals": []}


def run_shard(cohort_path: Path, model: str, max_retries: int) -> int:
    cohort_ids = _load_cohort(cohort_path)
    cohort_set = set(cohort_ids)
    assert len(cohort_ids) == len(cohort_set), "cohort file contains duplicate session_ids"

    manifest = _load_manifest()
    manifest = manifest[manifest["session_id"].isin(cohort_set)].set_index("session_id")
    missing = cohort_set - set(manifest.index)
    if missing:
        print(f"REFUSING: {len(missing)} cohort session_id(s) not found in manifest: {sorted(missing)[:5]}...")
        return 2

    n_completed = int((manifest["status"] == "completed").sum())
    print(f"Cohort: {len(cohort_ids)} sessions frozen in {cohort_path}")
    print(f"Already completed in a prior run: {n_completed}/{len(cohort_ids)}")
    print(f"Sessions outside this cohort will not be touched (manifest scope restricted to cohort_ids).")

    try:
        claude_cli.preflight()
    except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
        print(f"STOPPING: {e}")
        print(f"\nResume command once resolved:\n    python analysis_full/scripts/run_sonnet_shard.py "
              f"--cohort {cohort_path} --model {model} --resume")
        return 2

    prompt_template = PROMPT_PATH.read_text()
    session_schema = json.loads((SCHEMA_DIR / "session_record.schema.json").read_text())
    phase_schema = json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text())
    transition_schema = json.loads((SCHEMA_DIR / "transition_record.schema.json").read_text())

    start_time = time.time()
    completed = 0
    retried = 0
    failed = 0
    calls = 0
    cum_input = cum_cache_creation = cum_cache_read = cum_output = 0
    schema_valid_total = 0
    schema_attempted_total = 0

    while True:
        claimed = _claim_cohort_batch(cohort_set, n=40)
        if not claimed:
            print("No pending/retry cohort sessions remain.")
            break

        batches = _pack(claimed)
        for batch in batches:
            calls += 1
            top_schema = _phase_only_schema(batch)
            prompt = _build_prompt(prompt_template, batch)
            print(f"\n[Batch call {calls}] sessions={batch}", flush=True)
            try:
                result = claude_cli.run_prompt(prompt, model=model, timeout_seconds=900, json_schema=top_schema)
            except (claude_cli.ClaudeUsageExhausted, claude_cli.ClaudeAuthError) as e:
                for sid in batch:
                    _release(sid)
                elapsed = time.time() - start_time
                print(f"\nSTOPPING CLEANLY: {e}")
                print(f"[Progress] {completed}/{len(cohort_ids)} | retries={retried} | failures={failed} "
                      f"| calls={calls} | elapsed={elapsed:.0f}s | ETA=n/a (stopped)")
                print(f"\nResume command (idempotent, skips completed):\n"
                      f"    python analysis_full/scripts/run_sonnet_shard.py --cohort {cohort_path} "
                      f"--model {model} --resume")
                return 3

            raw_path = RAW_DIR / f"call_{calls:04d}.json"
            raw_path.write_text(result.raw_stdout)

            cum_input += result.input_tokens or 0
            cum_cache_creation += result.cache_creation_input_tokens or 0
            cum_cache_read += result.cache_read_input_tokens or 0
            cum_output += result.output_tokens or 0

            print(f"  model={result.model} input={result.input_tokens} "
                  f"cache_creation={result.cache_creation_input_tokens} "
                  f"cache_read={result.cache_read_input_tokens} output={result.output_tokens} "
                  f"total_input(this call)={result.total_input_tokens}", flush=True)

            try:
                parsed = _parse_response(result.text)
            except json.JSONDecodeError as e:
                for sid in batch:
                    store.cmd_mark_failed(argparse.Namespace(session_id=sid, error=f"batch_parse_error: {e}",
                                                               raw_file=str(raw_path), max_retries=max_retries))
                    schema_attempted_total += 1
                    failed += 1
                _print_progress(completed, len(cohort_ids), retried, failed, calls, start_time,
                                 cum_input, cum_cache_creation, cum_cache_read, cum_output,
                                 schema_valid_total, schema_attempted_total)
                continue

            stamp = dt.datetime.now(dt.timezone.utc).isoformat()
            for sid in batch:
                schema_attempted_total += 1
                obj = parsed.get(sid)
                if obj is None:
                    store.cmd_mark_failed(argparse.Namespace(session_id=sid, error="missing_from_batch_response",
                                                               raw_file=str(raw_path), max_retries=max_retries))
                    failed += 1
                    continue
                phases = obj.get("phases", [])
                try:
                    for p in phases:
                        jsonschema.validate(p, {
                            "type": "object",
                            "required": ["observed_autonomy_mode", "boundary_event", "confidence"],
                            "properties": {
                                "observed_autonomy_mode": {"enum": list(VALID_MODES)},
                                "confidence": {"enum": list(VALID_CONFIDENCE)},
                            },
                        })
                except jsonschema.ValidationError as e:
                    store.cmd_mark_failed(argparse.Namespace(session_id=sid, error=f"phase_validation_error: {e}",
                                                               raw_file=str(raw_path), max_retries=max_retries))
                    failed += 1
                    continue

                try:
                    payload = _build_session_and_transitions(sid, phases, manifest.loc[sid], stamp)
                except TaxonomyValidationError as e:
                    store.cmd_mark_failed(argparse.Namespace(
                        session_id=sid,
                        error=f"taxonomy_validation_error: raw_value={e.raw_value!r} reason={e.reason}",
                        raw_file=str(raw_path), max_retries=max_retries))
                    failed += 1
                    continue
                payload["session"]["model_name"] = result.model or model
                for p in payload["phases"]:
                    p["model_name"] = result.model or model
                for t in payload["transitions"]:
                    t["model_name"] = result.model or model

                try:
                    jsonschema.validate(payload["session"], session_schema)
                    for p in payload["phases"]:
                        jsonschema.validate(p, phase_schema)
                    for t in payload["transitions"]:
                        jsonschema.validate(t, transition_schema)
                except jsonschema.ValidationError as e:
                    store.cmd_mark_failed(argparse.Namespace(session_id=sid, error=f"final_schema_error: {e}",
                                                               raw_file=str(raw_path), max_retries=max_retries))
                    failed += 1
                    continue

                tmp = AF / "logs" / f"_shard_submit_{sid}.json"
                tmp.write_text(json.dumps(payload))
                try:
                    import io, contextlib
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        store.cmd_submit(argparse.Namespace(
                            file=str(tmp), overwrite=False, max_retries=max_retries,
                            model_name=result.model or model,
                            prompt_version=VERSIONS["prompt_versions"]["phase_only_sonnet_v1"],
                            annotation_version=VERSIONS["annotation_schema_version"],
                        ))
                    ok = buf.getvalue().strip().startswith("OK:")
                finally:
                    tmp.unlink(missing_ok=True)

                if ok:
                    completed += 1
                    schema_valid_total += 1
                else:
                    failed += 1

            _print_progress(completed, len(cohort_ids), retried, failed, calls, start_time,
                             cum_input, cum_cache_creation, cum_cache_read, cum_output,
                             schema_valid_total, schema_attempted_total)

    return 0


def _print_progress(completed, total, retries, failures, calls, start_time, cum_in, cum_cc, cum_cr, cum_out,
                     valid, attempted) -> None:
    elapsed = time.time() - start_time
    rate = completed / elapsed if elapsed > 0 and completed else 0
    eta = (total - completed) / rate if rate > 0 else float("inf")
    eta_str = f"{eta:.0f}s" if eta != float("inf") else "n/a"
    schema_valid_rate = valid / attempted if attempted else float("nan")
    print(f"[Progress] {completed}/{total} | retries={retries} | failures={failures} | calls={calls} "
          f"| elapsed={elapsed:.0f}s | ETA={eta_str}", flush=True)
    print(f"  cumulative tokens: input={cum_in} cache_creation={cum_cc} cache_read={cum_cr} output={cum_out} "
          f"total_input={cum_in + cum_cc + cum_cr} | schema_valid_rate={schema_valid_rate:.3f}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", required=True, type=Path)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--resume", action="store_true", help="no-op flag for clarity; always resumable")
    args = ap.parse_args()
    return run_shard(args.cohort, args.model, args.max_retries)


if __name__ == "__main__":
    raise SystemExit(main())
