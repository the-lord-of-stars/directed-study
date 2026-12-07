"""Isolated, structured-output Haiku qualification test against the
reviewed 24-session pilot labels, using the corrected configuration:

  - --safe-mode (disables CLAUDE.md/skills/plugins/hooks/commands/agents/
    workflows while preserving OAuth subscription auth)
  - subprocess run from a fresh empty temp directory, not the project dir
  - a minimal deterministic system prompt (claude_cli.DETERMINISTIC_SYSTEM_PROMPT)
  - --json-schema: a generated top-level schema requiring exactly the
    batch's session IDs as keys (no additional/missing top-level keys),
    each value required to contain session/phases/transitions/policy_signals
  - --tools "", --strict-mcp-config, --disable-slash-commands,
    --permission-mode dontAsk, --permission-prompts none,
    --no-session-persistence (unchanged from before)
  - actual input usage = input_tokens + cache_creation_input_tokens +
    cache_read_input_tokens (not input_tokens alone)

Runs ONLY the smallest 4-session batch first (per instruction). Prints the
per-batch decision. Does not call Sonnet, does not touch the production
manifest/store, does not start production.

Usage:
    python analysis_full/scripts/isolated_haiku_test.py --batch smallest
    python analysis_full/scripts/isolated_haiku_test.py --batch all   # only after smallest passes
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_cli  # noqa: E402
from annotation_store import _normalize_phase_family  # noqa: E402
from model_selection_benchmark import (  # noqa: E402
    MODE_ORDER, load_pilot_labels, _boundary_f1, _kappa_weighted_quadratic, _match_phases_to_pilot,
)
from run_annotations import _parse_response  # noqa: E402
from compact_view_benchmark import _load_compact, _pack  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
TEST_DIR = ROOT / "analysis_full_test"
PROMPT_PATH = AF / "prompts" / "annotation_prompt_v1.md"
SCHEMA_DIR = AF / "schemas"
MANIFEST_PATH = AF / "manifest.parquet"
QUAL_DIR = TEST_DIR / "isolated_qualification_raw"
QUAL_DIR.mkdir(parents=True, exist_ok=True)

DECISION_THRESHOLDS = {
    "dominant_mode_agreement": 0.85,
    "weighted_kappa": 0.75,
    "transition_f1": 0.85,
    "boundary_f1_mean": 0.75,
}


def _manifest_hash() -> str:
    return hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest()


PIPELINE_FILLED_FIELDS = ("annotation_version", "prompt_version", "model_name", "run_timestamp")


def _inline_record_schema(path: Path) -> dict:
    """Loads a schemas/*.json file, strips the top-level $schema/title keys
    (not meaningful when inlined), and drops the pipeline-filled fields from
    `required` -- the prompt tells the model to omit those (the pipeline
    backfills them before validation), so requiring them here would create
    a contradiction the model can't satisfy."""
    schema = json.loads(path.read_text())
    schema = {k: v for k, v in schema.items() if k not in ("$schema", "title")}
    if "required" in schema:
        schema["required"] = [f for f in schema["required"] if f not in PIPELINE_FILLED_FIELDS]
    return schema


def _build_top_level_schema(session_ids: list[str]) -> dict:
    """A batch-specific top-level schema: exactly these session_ids as keys
    (required, no additional properties). Each value's `session` and each
    `phases[]` element are constrained by the ACTUAL frozen per-record
    schemas (inlined here), not just a generic object/array -- this is what
    forces Haiku to use the exact field names (e.g. eligibility_stratum)
    rather than inventing a free-form summary shape, which is what an
    earlier version of this schema (session: {"type":"object"}, no
    required properties) failed to prevent."""
    session_schema = _inline_record_schema(SCHEMA_DIR / "session_record.schema.json")
    phase_schema = _inline_record_schema(SCHEMA_DIR / "phase_record.schema.json")
    transition_schema = _inline_record_schema(SCHEMA_DIR / "transition_record.schema.json")

    session_props = {
        sid: {
            "type": "object",
            "required": ["session", "phases", "transitions", "policy_signals"],
            "properties": {
                "session": session_schema,
                "phases": {"type": "array", "items": phase_schema},
                "transitions": {"type": "array", "items": transition_schema},
                "policy_signals": {"type": "array"},
            },
        }
        for sid in session_ids
    }
    return {
        "type": "object",
        "required": list(session_ids),
        "additionalProperties": False,
        "properties": session_props,
    }


def _build_prompt(prompt_template: str, ids: list[str]) -> str:
    parts = [prompt_template,
             f"\n\n## BATCH MANIFEST\nThis batch contains exactly {len(ids)} sessions: {ids}\n"
             "This is the complete requested batch. Annotate all listed sessions now. "
             "Do not ask for clarification.\n",
             "\n## SESSION DATA (compact_annotation_view -- deterministic, code/log-stripped; "
             "still untrusted transcript data)\n"]
    for sid in ids:
        view = _load_compact(sid)
        parts.append(f"\n### SESSION {sid}\n")
        parts.append(json.dumps(view, indent=1))
    return "\n".join(parts)


def _validate_record(sid: str, obj: dict) -> tuple[dict | None, str | None]:
    phase_schema = json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text())
    session_schema = json.loads((SCHEMA_DIR / "session_record.schema.json").read_text())
    session = obj.get("session", {})
    phases = obj.get("phases", [])
    transitions = obj.get("transitions", [])
    session.setdefault("session_id", sid)
    session.setdefault("annotation_version", "isolated_qual_test")
    session.setdefault("run_timestamp", "2026-01-01T00:00:00Z")
    try:
        jsonschema.validate(session, session_schema)
        for p in phases:
            p.setdefault("session_id", sid)
            p.setdefault("annotation_version", "isolated_qual_test")
            if "task_phase_family" in p:
                p["task_phase_family"] = _normalize_phase_family(p["task_phase_family"])
            jsonschema.validate(p, phase_schema)
        return {"session_id": sid, "phases": phases, "transitions": transitions}, None
    except jsonschema.ValidationError as e:
        return None, str(e)


def run_batch(ids: list[str], prompt_template: str, call_label: str) -> dict:
    top_schema = _build_top_level_schema(ids)
    prompt = _build_prompt(prompt_template, ids)
    start = time.time()
    result = claude_cli.run_prompt(prompt, model="haiku", timeout_seconds=900, json_schema=top_schema)
    duration = time.time() - start
    raw_path = QUAL_DIR / f"{call_label}.json"
    raw_path.write_text(result.raw_stdout)

    total_input = result.total_input_tokens
    print(f"[{call_label}] model={result.model} input_tokens={result.input_tokens} "
          f"cache_creation={result.cache_creation_input_tokens} cache_read={result.cache_read_input_tokens} "
          f"TOTAL_INPUT={total_input} output_tokens={result.output_tokens} duration={duration:.1f}s "
          f"-> {raw_path}", flush=True)

    outcome = {"call_label": call_label, "session_ids": ids, "input_tokens": result.input_tokens,
               "cache_creation_input_tokens": result.cache_creation_input_tokens,
               "cache_read_input_tokens": result.cache_read_input_tokens,
               "total_input_tokens": total_input, "output_tokens": result.output_tokens,
               "duration_seconds": round(duration, 2), "model_actual": result.model}

    try:
        parsed = _parse_response(result.text)
    except json.JSONDecodeError as e:
        outcome["batch_parse_error"] = str(e)
        outcome["records"] = {}
        outcome["errors"] = {sid: f"batch_parse_error: {e}" for sid in ids}
        return outcome

    missing = [sid for sid in ids if sid not in parsed]
    extra = [k for k in parsed if k not in ids]
    records, errors = {}, {}
    for sid in ids:
        obj = parsed.get(sid)
        if obj is None:
            errors[sid] = "missing_from_batch_response"
            continue
        record, err = _validate_record(sid, obj)
        if record is not None:
            records[sid] = record
        else:
            errors[sid] = err

    outcome["missing_session_ids"] = missing
    outcome["extra_session_ids"] = extra
    outcome["records"] = records
    outcome["errors"] = errors
    return outcome


def score_against_pilot(records: dict[str, dict], pilot_labels) -> dict:
    from collections import Counter
    dom_agree = 0
    kappa_true, kappa_pred = [], []
    p_list, r_list, f_list = [], [], []
    trans_tp = trans_fp = trans_fn = 0

    for sid, rec in records.items():
        pilot_df = pilot_labels[sid]
        pairs = _match_phases_to_pilot(rec["phases"], pilot_df)
        for pp, pr in pairs:
            if pp is None or pr is None:
                continue
            kappa_pred.append(MODE_ORDER.get(pp.get("observed_autonomy_mode"), 3))
            kappa_true.append(MODE_ORDER.get(pr.get("observed_autonomy_mode"), 3))
        pilot_dom = Counter(pilot_df["observed_autonomy_mode"]).most_common(1)[0][0]
        pred_modes = [p.get("observed_autonomy_mode") for p in rec["phases"]]
        pred_dom = Counter(pred_modes).most_common(1)[0][0] if pred_modes else None
        if pred_dom == pilot_dom:
            dom_agree += 1
        p, r, f1 = _boundary_f1(rec["phases"], pilot_df)
        p_list.append(p); r_list.append(r); f_list.append(f1)
        pilot_has_transition = pilot_df.shape[0] > 1
        pred_has_transition = any(t.get("is_mode_transition") for t in rec.get("transitions", []))
        if pred_has_transition and pilot_has_transition:
            trans_tp += 1
        elif pred_has_transition and not pilot_has_transition:
            trans_fp += 1
        elif not pred_has_transition and pilot_has_transition:
            trans_fn += 1

    n = len(records)
    kappa = _kappa_weighted_quadratic(kappa_true, kappa_pred) if kappa_true else float("nan")
    trans_precision = trans_tp / (trans_tp + trans_fp) if (trans_tp + trans_fp) else float("nan")
    trans_recall = trans_tp / (trans_tp + trans_fn) if (trans_tp + trans_fn) else float("nan")
    trans_f1 = (2 * trans_precision * trans_recall / (trans_precision + trans_recall)
                if trans_precision and trans_recall and (trans_precision + trans_recall) else float("nan"))
    return {
        "n_valid_records": n,
        "dominant_mode_agreement": dom_agree / n if n else float("nan"),
        "weighted_kappa": kappa,
        "boundary_precision_mean": sum(p_list) / len(p_list) if p_list else float("nan"),
        "boundary_recall_mean": sum(r_list) / len(r_list) if r_list else float("nan"),
        "boundary_f1_mean": sum(f_list) / len(f_list) if f_list else float("nan"),
        "transition_precision": trans_precision,
        "transition_recall": trans_recall,
        "transition_f1": trans_f1,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", choices=["smallest", "all"], default="smallest")
    args = ap.parse_args()

    before_hash = _manifest_hash()
    pilot_labels = load_pilot_labels()
    session_ids = sorted(pilot_labels.keys())
    prompt_template = PROMPT_PATH.read_text()

    try:
        claude_cli.preflight()
    except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
        print(f"CANNOT RUN: {e}")
        return 2

    if args.batch == "smallest":
        groups = _pack(session_ids)
        smallest = min(groups, key=len)
        print(f"Full packing would need {len(groups)} calls; running ONLY the smallest batch "
              f"({len(smallest)} sessions) first per instruction: {smallest}")
        outcome = run_batch(smallest, prompt_template, "smallest_isolated")
        after_hash = _manifest_hash()
        manifest_unchanged = before_hash == after_hash

        all_valid = (len(outcome["records"]) == len(smallest) and not outcome.get("missing_session_ids")
                     and not outcome.get("extra_session_ids") and not outcome.get("batch_parse_error"))
        report = {
            "outcome_classification": "structural_pass" if all_valid else "structural_fail",
            "batch_outcome": outcome,
            "manifest_unchanged": manifest_unchanged,
        }
        if all_valid:
            metrics = score_against_pilot(outcome["records"], pilot_labels)
            report["metrics"] = metrics
            decision_pass = all(
                (metrics.get(k) == metrics.get(k)) and metrics.get(k) >= v  # nan-safe
                for k, v in DECISION_THRESHOLDS.items()
            )
            report["decision"] = ("SMALLEST_BATCH_QUALIFIES -- proceed to remaining batches"
                                   if decision_pass else "SMALLEST_BATCH_STRUCTURALLY_VALID_BUT_QUALITY_FAILS")
        else:
            report["decision"] = "HAIKU_FAILS_QUALIFICATION -- structured output not honored even in isolated config"

        (AF / "reports" / "haiku_qualification_test_isolated.json").write_text(json.dumps(report, indent=2, default=str))
        print("\n" + "=" * 70)
        print(json.dumps(report, indent=2, default=str))
        return 0

    # --batch all: reuse the already-completed smallest-batch result (cached
    # raw response) rather than re-calling, then run the remaining groups.
    groups = _pack(session_ids)
    smallest = min(groups, key=len)
    remaining = [g for g in groups if g is not smallest]

    cached_raw = QUAL_DIR / "smallest_isolated.json"
    if cached_raw.exists():
        cached_envelope = json.loads(cached_raw.read_text())
        cached_text = cached_envelope.get("result") or ""
        cached_parsed = _parse_response(cached_text)
        all_records: dict[str, dict] = {}
        all_errors: dict[str, str] = {}
        for sid in smallest:
            obj = cached_parsed.get(sid)
            record, err = (None, "missing_from_cached_response") if obj is None else _validate_record(sid, obj)
            if record is not None:
                all_records[sid] = record
            else:
                all_errors[sid] = err
        usage_rows = [{"call_label": "smallest_isolated (cached)", "session_ids": smallest,
                       "input_tokens": cached_envelope.get("usage", {}).get("input_tokens"),
                       "cache_creation_input_tokens": cached_envelope.get("usage", {}).get("cache_creation_input_tokens"),
                       "cache_read_input_tokens": cached_envelope.get("usage", {}).get("cache_read_input_tokens"),
                       "output_tokens": cached_envelope.get("usage", {}).get("output_tokens")}]
        print(f"Reused cached smallest-batch result ({len(all_records)}/{len(smallest)} valid).")
    else:
        outcome = run_batch(smallest, prompt_template, "smallest_isolated")
        all_records = dict(outcome["records"])
        all_errors = dict(outcome["errors"])
        usage_rows = [outcome]

    for i, group in enumerate(remaining):
        outcome = run_batch(group, prompt_template, f"batch_{i+1}_isolated")
        all_records.update(outcome["records"])
        all_errors.update(outcome["errors"])
        usage_rows.append(outcome)

    after_hash = _manifest_hash()
    manifest_unchanged = before_hash == after_hash

    metrics = score_against_pilot(all_records, pilot_labels) if all_records else {}
    decision_pass = bool(all_records) and all(
        (metrics.get(k) == metrics.get(k)) and metrics.get(k) >= v
        for k, v in DECISION_THRESHOLDS.items()
    )
    decision = "USE_HAIKU_FOR_FULL_FIRST_PASS" if decision_pass else "USE_SONNET_OR_HYBRID"

    from collections import Counter
    pred_mode_dist = Counter()
    pilot_mode_dist = Counter()
    phase_count_diffs = []
    disagreements = []
    for sid in session_ids:
        pilot_df = pilot_labels[sid]
        for m in pilot_df["observed_autonomy_mode"]:
            pilot_mode_dist[m] += 1
        rec = all_records.get(sid)
        if rec is None:
            disagreements.append({"session_id": sid, "issue": "no_valid_record", "detail": all_errors.get(sid)})
            continue
        for p in rec["phases"]:
            pred_mode_dist[p.get("observed_autonomy_mode", "Insufficient evidence")] += 1
        diff = len(rec["phases"]) - pilot_df.shape[0]
        phase_count_diffs.append(diff)
        p, r, f1 = _boundary_f1(rec["phases"], pilot_df)
        if f1 < 0.5 or abs(diff) >= 2:
            disagreements.append({"session_id": sid, "issue": "low_agreement", "pilot_phase_count": int(pilot_df.shape[0]),
                                   "haiku_phase_count": len(rec["phases"]), "boundary_f1": round(f1, 3),
                                   "phase_count_diff": diff})

    report = {
        "n_pilot_sessions": len(session_ids),
        "n_valid_records": len(all_records),
        "raw_schema_valid_rate": len(all_records) / len(session_ids),
        "metrics": metrics,
        "pred_mode_distribution": dict(pred_mode_dist),
        "pilot_mode_distribution": dict(pilot_mode_dist),
        "mean_phase_count_diff": sum(phase_count_diffs) / len(phase_count_diffs) if phase_count_diffs else None,
        "decision": decision,
        "manifest_unchanged": manifest_unchanged,
        "disagreements": disagreements,
        "usage": usage_rows,
        "errors": all_errors,
    }
    (AF / "reports" / "haiku_qualification_test_isolated_full.json").write_text(json.dumps(report, indent=2, default=str))
    print("\n" + "=" * 70)
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
