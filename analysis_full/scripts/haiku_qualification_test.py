"""Minimal Haiku qualification test against the existing reviewed 24-session
pilot set (Codex-produced, human-reviewed -- treated as reference labels;
NOT re-derived here). This is a go/no-go check for whether Haiku alone is
adequate for full-dataset first-pass annotation, not a re-run of the pilot.

Because the 24 sessions' combined normalized content (~833k tokens) does not
fit Haiku's 200k-token context window in one or two calls, sessions are
greedily bin-packed into the minimum number of whole-session, no-split
groups that each fit a safe per-call budget (default 170k tokens, leaving
headroom for the prompt template + output). No session's content is ever
split across two calls.

Each call is a single fresh, no-tool `user_4b5ab5fd -p` invocation
(--tools "", --strict-mcp-config, --disable-slash-commands,
--permission-mode dontAsk, --permission-prompts none,
--no-session-persistence; prompt via stdin) -- see claude_cli.py. Raw
responses are saved before parsing. Each session's record is validated and
scored independently: one malformed record never invalidates the other
sessions in the same call.

Never touches the production manifest or annotation store; never invokes
Sonnet. Outputs go under analysis_full_test/ and
analysis_full/reports/haiku_qualification_test.{md,json}.

Usage:
    python analysis_full/scripts/haiku_qualification_test.py
    python analysis_full/scripts/haiku_qualification_test.py --token-budget 170000
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_cli  # noqa: E402
from annotation_store import _normalize_phase_family  # noqa: E402
from model_selection_benchmark import (  # noqa: E402
    MODE_ORDER, PILOT_CSV, load_pilot_labels, _boundary_f1, _kappa_weighted_quadratic,
    _match_phases_to_pilot,
)
from run_annotations import (  # noqa: E402
    _load_normalized, _parse_response, _split_into_chunks, _chunk_prompt, _reconciliation_prompt,
)

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
TEST_DIR = ROOT / "analysis_full_test"
PROMPT_PATH = AF / "prompts" / "annotation_prompt_v1.md"
SCHEMA_DIR = AF / "schemas"
QUAL_DIR = TEST_DIR / "qualification_raw"
MANIFEST_PATH = AF / "manifest.parquet"

QUAL_DIR.mkdir(parents=True, exist_ok=True)

DECISION_THRESHOLDS = {
    "dominant_mode_agreement": 0.85,
    "weighted_kappa": 0.75,
    "transition_f1": 0.85,
    "boundary_f1_mean": 0.75,
}


def _manifest_hash() -> str:
    return hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest()


def _pack_groups(session_ids: list[str], token_budget: int) -> tuple[list[list[str]], dict[str, float], list[str]]:
    """Bin-packs sessions that fit the budget whole. Sessions that exceed the
    budget even alone are returned separately (`oversized`) rather than
    packed into an over-budget group -- they go through the chunk+reconcile
    path instead of a single oversized call."""
    sizes = {sid: len(json.dumps(_load_normalized(sid))) / 4 for sid in session_ids}  # ~chars/4 = tokens
    oversized = [sid for sid in session_ids if sizes[sid] > token_budget]
    packable = [sid for sid in session_ids if sizes[sid] <= token_budget]
    ordered = sorted(packable, key=lambda s: -sizes[s])
    groups: list[dict] = []
    for sid in ordered:
        t = sizes[sid]
        placed = False
        for g in groups:
            if g["tot"] + t <= token_budget:
                g["tot"] += t
                g["items"].append(sid)
                placed = True
                break
        if not placed:
            groups.append({"tot": t, "items": [sid]})
    return [g["items"] for g in groups], sizes, oversized


def _build_group_prompt(prompt_template: str, session_ids: list[str]) -> str:
    parts = [prompt_template, "\n\n## SESSION DATA\n"]
    for sid in session_ids:
        norm = _load_normalized(sid)
        parts.append(f"\n### SESSION {sid}\n")
        parts.append(json.dumps(norm, indent=1))
    return "\n".join(parts)


def _validate_session_record(sid: str, obj: dict) -> tuple[dict | None, str | None, bool]:
    """Returns (record_for_scoring_or_None, error_or_None, raw_schema_valid).
    raw_schema_valid reflects validity BEFORE task_phase_family normalization,
    to report raw vs post-normalization validity separately."""
    phase_schema = json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text())
    session_schema = json.loads((SCHEMA_DIR / "session_record.schema.json").read_text())
    session = obj.get("session", {})
    phases = obj.get("phases", [])
    transitions = obj.get("transitions", [])
    session.setdefault("session_id", sid)
    session.setdefault("annotation_version", "haiku_qual_test")
    session.setdefault("run_timestamp", "2026-01-01T00:00:00Z")

    raw_valid = True
    try:
        jsonschema.validate(session, session_schema)
        for p in phases:
            jsonschema.validate(p, phase_schema)
    except jsonschema.ValidationError:
        raw_valid = False

    try:
        jsonschema.validate(session, session_schema)
        for p in phases:
            p.setdefault("session_id", sid)
            p.setdefault("annotation_version", "haiku_qual_test")
            if "task_phase_family" in p:
                p["task_phase_family"] = _normalize_phase_family(p["task_phase_family"])
            jsonschema.validate(p, phase_schema)
        return ({"session_id": sid, "schema_valid": True, "phases": phases, "transitions": transitions},
                None, raw_valid)
    except jsonschema.ValidationError as e:
        return None, str(e), raw_valid


def _run_oversized_session(sid: str, prompt_template: str, token_budget: int, call_offset: int) -> tuple[
        dict | None, str | None, bool, list[dict]]:
    """Chunk+reconcile path for a single session too large to fit the input
    budget alone (mirrors the production hierarchical path in
    run_annotations.py). Returns (record_or_None, error_or_None, raw_valid, usage_rows)."""
    normalized = _load_normalized(sid)
    char_budget = int(token_budget * 4 * 0.85)  # headroom below the token budget, converted to chars
    chunks = _split_into_chunks(normalized, char_budget=char_budget)
    usage_rows = []
    chunk_results = []

    for c_idx, chunk in enumerate(chunks):
        prompt = _chunk_prompt(prompt_template, sid, chunk, len(chunks))
        start = time.time()
        result = claude_cli.run_prompt(prompt, model="haiku", timeout_seconds=900)
        duration = time.time() - start
        raw_path = QUAL_DIR / f"oversized_{sid[:12]}_chunk{c_idx:02d}_call{call_offset:02d}.json"
        raw_path.write_text(result.raw_stdout)
        usage_rows.append({"call": f"{call_offset}.chunk{c_idx}", "purpose": "oversized_chunk",
                            "session_ids": [sid], "n_sessions": 1, "input_tokens": result.input_tokens,
                            "output_tokens": result.output_tokens, "duration_seconds": round(duration, 2),
                            "model_actual": result.model, "raw_path": str(raw_path)})
        print(f"[oversized:{sid}] chunk {c_idx}/{len(chunks)}: input_tokens={result.input_tokens} "
              f"output_tokens={result.output_tokens} duration={duration:.1f}s -> {raw_path}", flush=True)
        try:
            parsed = _parse_response(result.text)
            obj = parsed.get(sid, parsed)
            chunk_results.append({"chunk_index": c_idx, "turn_lo": chunk["turn_lo"], "turn_hi": chunk["turn_hi"],
                                   "phases": obj.get("phases", [])})
        except json.JSONDecodeError as e:
            return None, f"oversized_chunk_{c_idx}_parse_error: {e}", False, usage_rows

    recon_prompt = _reconciliation_prompt(prompt_template, sid, chunk_results)
    start = time.time()
    result = claude_cli.run_prompt(recon_prompt, model="haiku", timeout_seconds=900)
    duration = time.time() - start
    raw_path = QUAL_DIR / f"oversized_{sid[:12]}_reconciliation_call{call_offset:02d}.json"
    raw_path.write_text(result.raw_stdout)
    usage_rows.append({"call": f"{call_offset}.reconciliation", "purpose": "oversized_reconciliation",
                        "session_ids": [sid], "n_sessions": 1, "input_tokens": result.input_tokens,
                        "output_tokens": result.output_tokens, "duration_seconds": round(duration, 2),
                        "model_actual": result.model, "raw_path": str(raw_path)})
    print(f"[oversized:{sid}] reconciliation: input_tokens={result.input_tokens} "
          f"output_tokens={result.output_tokens} duration={duration:.1f}s -> {raw_path}", flush=True)
    try:
        parsed = _parse_response(result.text)
        obj = parsed.get(sid, parsed)
    except json.JSONDecodeError as e:
        return None, f"oversized_reconciliation_parse_error: {e}", False, usage_rows

    record, err, raw_valid = _validate_session_record(sid, obj)
    if record is not None:
        record["annotation_context_method"] = "hierarchical"
    return record, err, raw_valid, usage_rows


def _run_calls(groups: list[list[str]], prompt_template: str, call_offset: int, purpose: str) -> tuple[
        dict[str, dict], dict[str, str], int, int, list[dict]]:
    """Runs one call per group, saves raw output before parsing, validates
    each session independently. Returns (records, parse_errors, raw_valid_count,
    post_norm_valid_count, usage_rows)."""
    records: dict[str, dict] = {}
    parse_errors: dict[str, str] = {}
    raw_valid_count = 0
    post_norm_valid_count = 0
    usage_rows = []

    for j, group in enumerate(groups):
        i = call_offset + j
        prompt = _build_group_prompt(prompt_template, group)
        start = time.time()
        result = claude_cli.run_prompt(prompt, model="haiku", timeout_seconds=900)
        duration = time.time() - start
        raw_path = QUAL_DIR / f"{purpose}_call_{i:02d}.json"
        raw_path.write_text(result.raw_stdout)  # save raw response BEFORE parsing
        usage_row = {"call": i, "purpose": purpose, "session_ids": list(group), "n_sessions": len(group),
                     "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                     "duration_seconds": round(duration, 2), "model_actual": result.model, "raw_path": str(raw_path)}
        usage_rows.append(usage_row)
        print(f"[{purpose}] call {i}: model={result.model} input_tokens={result.input_tokens} "
              f"output_tokens={result.output_tokens} duration={duration:.1f}s sessions={group} -> {raw_path}",
              flush=True)

        try:
            parsed = _parse_response(result.text)
        except json.JSONDecodeError as e:
            for sid in group:
                parse_errors[sid] = f"call_{i}_batch_json_parse_error: {e}"
            continue

        for sid in group:
            obj = parsed.get(sid)
            if obj is None:
                parse_errors[sid] = f"call_{i}: missing_from_batch_response"
                continue
            record, err, raw_valid = _validate_session_record(sid, obj)
            if raw_valid:
                raw_valid_count += 1
            if record is not None:
                post_norm_valid_count += 1
                record["input_tokens"] = result.input_tokens
                record["output_tokens"] = result.output_tokens
                record["duration_seconds"] = duration
                records[sid] = record
            else:
                parse_errors[sid] = err

    return records, parse_errors, raw_valid_count, post_norm_valid_count, usage_rows


def run_qualification_test(token_budget: int, max_retries: int = 2) -> int:
    before_hash = _manifest_hash()

    pilot_labels = load_pilot_labels()
    session_ids = sorted(pilot_labels.keys())
    prompt_template = PROMPT_PATH.read_text()

    groups, sizes, oversized = _pack_groups(session_ids, token_budget)
    total_tokens = sum(sizes.values())
    prompt_tokens = len(prompt_template) / 4

    print(f"Pilot sessions: {len(session_ids)}")
    print(f"Combined estimated session-content tokens: {int(total_tokens)}")
    print(f"Prompt/taxonomy/schema template tokens: {int(prompt_tokens)}")
    print(f"Haiku context window: 200000 tokens; per-call INPUT budget: {token_budget} "
          f"(reserves ~{200000 - token_budget} tokens of headroom for structured output)")
    print(f"Largest single session: {max(sizes.values()):.0f} tokens ({max(sizes, key=sizes.get)})")
    if oversized:
        print(f"Sessions too large to fit the {token_budget}-token budget even alone "
              f"(routed through chunk+reconcile instead of being split arbitrarily): {oversized}")
    print(f"Packed into {len(groups)} whole-session call(s): sizes = {[len(g) for g in groups]}")
    for i, g in enumerate(groups):
        group_tokens = sum(sizes[s] for s in g) + prompt_tokens
        fits = group_tokens <= token_budget
        print(f"  call {i}: {len(g)} sessions, ~{int(group_tokens)} est. input tokens, "
              f"fits_{token_budget}_budget={fits}, sessions={g}")
        assert fits, f"packing invariant violated for call {i}"  # oversized sessions are excluded above, so this must hold

    try:
        claude_cli.preflight()
    except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
        print(f"CANNOT RUN: {e}")
        return 2

    print(f"\nExecuting {len(groups)} whole-session call(s) + {len(oversized)} chunked-session "
          f"pipeline(s) against Haiku now...", flush=True)
    all_records, parse_errors, raw_valid_count, post_norm_valid_count, usage_rows = _run_calls(
        groups, prompt_template, call_offset=0, purpose="primary")

    for k, sid in enumerate(oversized):
        record, err, raw_valid, o_usage = _run_oversized_session(sid, prompt_template, token_budget, call_offset=k)
        usage_rows.extend(o_usage)
        if raw_valid:
            raw_valid_count += 1
        if record is not None:
            post_norm_valid_count += 1
            all_records[sid] = record
        else:
            parse_errors[sid] = err

    # Retry pass: only missing/invalid sessions, not the whole set.
    attempt = 0
    while parse_errors and attempt < max_retries:
        attempt += 1
        missing = sorted(parse_errors.keys())
        print(f"\nRetry pass {attempt}: {len(missing)} session(s) missing/invalid: {missing}", flush=True)
        retry_groups, _, retry_oversized = _pack_groups(missing, token_budget)
        r_records, r_errors, r_raw_valid, r_post_valid, r_usage = _run_calls(
            retry_groups, prompt_template, call_offset=100 * attempt, purpose=f"retry{attempt}")
        for sid in retry_oversized:
            rec, err, raw_valid, o_usage = _run_oversized_session(sid, prompt_template, token_budget,
                                                                    call_offset=100 * attempt)
            r_usage.extend(o_usage)
            if raw_valid:
                r_raw_valid += 1
            if rec is not None:
                r_post_valid += 1
                r_records[sid] = rec
            else:
                r_errors[sid] = err
        raw_valid_count += r_raw_valid
        post_norm_valid_count += r_post_valid
        usage_rows.extend(r_usage)
        for sid, rec in r_records.items():
            all_records[sid] = rec
            parse_errors.pop(sid, None)
        for sid, err in r_errors.items():
            parse_errors[sid] = err  # overwrite with latest error

    for sid in session_ids:
        if sid not in all_records and sid not in parse_errors:
            parse_errors[sid] = "not_present_in_any_call_output"

    after_hash = _manifest_hash()
    manifest_unchanged = before_hash == after_hash

    _score_and_report(all_records, parse_errors, pilot_labels, session_ids, raw_valid_count,
                       post_norm_valid_count, usage_rows, manifest_unchanged)
    return 0


def _score_and_report(all_records: dict[str, dict], parse_errors: dict[str, str],
                       pilot_labels: dict[str, pd.DataFrame], session_ids: list[str],
                       raw_valid_count: int, post_norm_valid_count: int, usage_rows: list[dict],
                       manifest_unchanged: bool) -> None:
    n_total = len(session_ids)
    dom_agree = 0
    kappa_true, kappa_pred = [], []
    p_list, r_list, f_list = [], [], []
    trans_tp = trans_fp = trans_fn = 0
    pred_mode_counts = {m: 0 for m in ("L1", "L2", "L3", "L4", "L5", "Insufficient evidence")}
    true_mode_counts = {m: 0 for m in ("L1", "L2", "L3", "L4", "L5", "Insufficient evidence")}
    phase_count_diffs = []
    disagreements = []

    from collections import Counter
    for sid in session_ids:
        pilot_df = pilot_labels[sid]
        for m in pilot_df["observed_autonomy_mode"]:
            true_mode_counts[m if m in true_mode_counts else "Insufficient evidence"] += 1
        rec = all_records.get(sid)
        if rec is None:
            disagreements.append({"session_id": sid, "issue": "no_valid_record", "detail": parse_errors.get(sid)})
            continue

        for p in rec["phases"]:
            pred_mode_counts[p.get("observed_autonomy_mode", "Insufficient evidence")
                              if p.get("observed_autonomy_mode") in pred_mode_counts else "Insufficient evidence"] += 1

        pairs = _match_phases_to_pilot(rec["phases"], pilot_df)
        for pp, pr in pairs:
            if pp is None or pr is None:
                continue
            kappa_pred.append(MODE_ORDER.get(pp.get("observed_autonomy_mode"), 3))
            kappa_true.append(MODE_ORDER.get(pr.get("observed_autonomy_mode"), 3))

        pilot_dom = Counter(pilot_df["observed_autonomy_mode"]).most_common(1)[0][0]
        pred_modes = [p.get("observed_autonomy_mode") for p in rec["phases"]]
        pred_dom = Counter(pred_modes).most_common(1)[0][0] if pred_modes else None
        dom_match = pred_dom == pilot_dom
        if dom_match:
            dom_agree += 1

        p, r, f1 = _boundary_f1(rec["phases"], pilot_df)
        p_list.append(p); r_list.append(r); f_list.append(f1)

        phase_diff = len(rec["phases"]) - pilot_df.shape[0]
        phase_count_diffs.append(phase_diff)

        pilot_has_transition = pilot_df.shape[0] > 1
        pred_has_transition = any(t.get("is_mode_transition") for t in rec.get("transitions", []))
        if pred_has_transition and pilot_has_transition:
            trans_tp += 1
        elif pred_has_transition and not pilot_has_transition:
            trans_fp += 1
        elif not pred_has_transition and pilot_has_transition:
            trans_fn += 1

        if not dom_match or f1 < 0.5 or abs(phase_diff) >= 2:
            disagreements.append({
                "session_id": sid, "issue": "substantive_disagreement",
                "pilot_dominant_mode": pilot_dom, "haiku_dominant_mode": pred_dom,
                "pilot_phase_count": int(pilot_df.shape[0]), "haiku_phase_count": len(rec["phases"]),
                "boundary_f1": round(f1, 3),
            })

    n_scored = len(all_records)
    kappa = _kappa_weighted_quadratic(kappa_true, kappa_pred) if kappa_true else float("nan")
    trans_precision = trans_tp / (trans_tp + trans_fp) if (trans_tp + trans_fp) else float("nan")
    trans_recall = trans_tp / (trans_tp + trans_fn) if (trans_tp + trans_fn) else float("nan")
    trans_f1 = (2 * trans_precision * trans_recall / (trans_precision + trans_recall)
                if trans_precision and trans_recall and (trans_precision + trans_recall) else float("nan"))
    dom_agreement = dom_agree / n_scored if n_scored else float("nan")
    boundary_f1_mean = sum(f_list) / len(f_list) if f_list else float("nan")

    metrics = {
        "n_pilot_sessions": n_total,
        "n_valid_records": n_scored,
        "raw_schema_valid_rate": raw_valid_count / n_total,
        "post_normalization_schema_valid_rate": post_norm_valid_count / n_total,
        "dominant_mode_agreement": dom_agreement,
        "weighted_kappa": kappa,
        "boundary_precision_mean": sum(p_list) / len(p_list) if p_list else float("nan"),
        "boundary_recall_mean": sum(r_list) / len(r_list) if r_list else float("nan"),
        "boundary_f1_mean": boundary_f1_mean,
        "transition_precision": trans_precision,
        "transition_recall": trans_recall,
        "transition_f1": trans_f1,
        "pred_mode_distribution": pred_mode_counts,
        "pilot_mode_distribution": true_mode_counts,
        "mean_phase_count_diff": sum(phase_count_diffs) / len(phase_count_diffs) if phase_count_diffs else float("nan"),
        "manifest_unchanged": manifest_unchanged,
    }

    decision = "USE_HAIKU_FOR_FULL_FIRST_PASS"
    reasons = []
    for key, threshold in DECISION_THRESHOLDS.items():
        val = metrics.get(key, float("nan"))
        ok = (val == val) and val >= threshold  # nan-safe
        reasons.append(f"{key}={val:.3f} {'>=' if ok else '<'} {threshold} -> {'PASS' if ok else 'FAIL'}")
        if not ok:
            decision = "USE_SONNET_OR_HYBRID"

    (AF / "reports").mkdir(exist_ok=True)
    (AF / "reports" / "haiku_qualification_test.json").write_text(json.dumps({
        "metrics": metrics, "decision": decision, "decision_reasons": reasons,
        "disagreements": disagreements, "usage": usage_rows, "parse_errors": parse_errors,
    }, indent=2, default=str))

    lines = ["# Haiku Qualification Test (24-session pilot, reference labels from prior Codex-produced/human-reviewed annotations)\n"]
    lines.append("This is a go/no-go qualification test for using Haiku as the full-dataset first-pass "
                  "annotator, NOT a re-run of the pilot. Reference labels are the existing reviewed "
                  "`swe_chat_phase_annotations.csv`.\n")
    lines.append("\n## Metrics\n")
    for k, v in metrics.items():
        lines.append(f"- **{k}**: {v}")
    lines.append(f"\n## Decision: {decision}\n")
    for r in reasons:
        lines.append(f"- {r}")
    lines.append(f"\n## Substantive disagreements ({len(disagreements)})\n")
    for d in disagreements:
        lines.append(f"- {json.dumps(d, default=str)}")
    lines.append(f"\n## Per-call usage\n")
    for u in usage_rows:
        lines.append(f"- {json.dumps(u, default=str)}")
    (AF / "reports" / "haiku_qualification_test.md").write_text("\n".join(lines))

    print("\n" + "=" * 70)
    print(json.dumps(metrics, indent=2, default=str))
    print(f"\nDECISION: {decision}")
    for r in reasons:
        print(f"  {r}")
    print(f"\n{len(disagreements)} substantive disagreement(s) logged.")
    print(f"manifest_unchanged: {manifest_unchanged}")
    print("Wrote analysis_full/reports/haiku_qualification_test.{md,json}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--token-budget", type=int, default=155000,
                     help="max estimated input tokens (prompt+taxonomy+schemas+sessions) per call; "
                          "output headroom is reserved by staying well under the 200k window")
    ap.add_argument("--max-retries", type=int, default=2)
    args = ap.parse_args()
    return run_qualification_test(args.token_budget, args.max_retries)


if __name__ == "__main__":
    raise SystemExit(main())
