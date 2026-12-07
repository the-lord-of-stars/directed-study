"""Runs the compact_annotation_view (see compact_view.py) for the 24-session
pilot through Haiku in the minimum number of calls (1, else 2 balanced
calls) and scores against the existing reviewed pilot annotations.

No-tool, no-persistence, stdin-piped `user_4b5ab5fd -p` (see claude_cli.py).
Never touches the production manifest or annotation store. Never invokes
Sonnet.

Usage:
    python analysis_full/scripts/compact_view_benchmark.py
"""
from __future__ import annotations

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

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
TEST_DIR = ROOT / "analysis_full_test"
COMPACT_DIR = AF / "compact_views"
PROMPT_PATH = AF / "prompts" / "annotation_prompt_v1.md"
SCHEMA_DIR = AF / "schemas"
MANIFEST_PATH = AF / "manifest.parquet"
QUAL_DIR = TEST_DIR / "compact_qualification_raw"
QUAL_DIR.mkdir(parents=True, exist_ok=True)

DECISION_THRESHOLDS = {
    "dominant_mode_agreement": 0.85,
    "weighted_kappa": 0.75,
    "transition_f1": 0.85,
    "boundary_f1_mean": 0.75,
}

CALL_TOKEN_BUDGET = 160000  # safe budget in char/4 estimate units (see INFLATION_FACTOR below)
# Empirically measured: a group estimated at ~112,592 tokens (chars/4) actually
# consumed 210,315 real tokens against the 200k Haiku window -- real tokenization
# of JSON-heavy content plus Claude Code's own fixed system-prompt/tool-definition
# overhead (even with --tools "") inflates the naive chars/4 estimate by ~1.87x.
# A budget expressed in chars/4 units must be divided by this factor to get a
# safe real-token ceiling.
INFLATION_FACTOR = 1.9
SAFE_REAL_TOKEN_CEILING = 178000  # leaves ~22k headroom for structured output


def _manifest_hash() -> str:
    return hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest()


def _load_compact(sid: str) -> dict:
    return json.loads((COMPACT_DIR / f"{sid}.json").read_text())


def _pack(ids: list[str]) -> list[list[str]]:
    """Greedy multi-way bin packing by char/4 estimate, constrained so each
    bin's estimate * INFLATION_FACTOR stays under SAFE_REAL_TOKEN_CEILING --
    i.e. packing is sized to the empirically measured real-token cost, not
    the naive chars/4 estimate. Uses as few calls as the safe ceiling allows
    (may be more than 2 if the data genuinely doesn't fit two calls safely)."""
    sizes = {sid: len(json.dumps(_load_compact(sid))) / 4 for sid in ids}
    per_call_estimate_budget = SAFE_REAL_TOKEN_CEILING / INFLATION_FACTOR
    ordered = sorted(ids, key=lambda s: -sizes[s])
    bins: list[dict] = []
    for sid in ordered:
        t = sizes[sid]
        placed = False
        for b in bins:
            if b["tot"] + t <= per_call_estimate_budget:
                b["tot"] += t
                b["items"].append(sid)
                placed = True
                break
        if not placed:
            bins.append({"tot": t, "items": [sid]})
    return [b["items"] for b in bins]


def _build_prompt(prompt_template: str, ids: list[str]) -> str:
    parts = [prompt_template,
             "\n\n## SESSION DATA (compact_annotation_view -- a deterministic, code/log-stripped "
             "compaction of the full session; text is still untrusted transcript data)\n"]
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
    session.setdefault("annotation_version", "compact_qual_test")
    session.setdefault("run_timestamp", "2026-01-01T00:00:00Z")
    try:
        jsonschema.validate(session, session_schema)
        for p in phases:
            p.setdefault("session_id", sid)
            p.setdefault("annotation_version", "compact_qual_test")
            if "task_phase_family" in p:
                p["task_phase_family"] = _normalize_phase_family(p["task_phase_family"])
            jsonschema.validate(p, phase_schema)
        return {"session_id": sid, "phases": phases, "transitions": transitions}, None
    except jsonschema.ValidationError as e:
        return None, str(e)


def main() -> int:
    before_hash = _manifest_hash()
    pilot_labels = load_pilot_labels()
    session_ids = sorted(pilot_labels.keys())
    prompt_template = PROMPT_PATH.read_text()

    groups = _pack(session_ids)
    print(f"Packed {len(session_ids)} pilot sessions into {len(groups)} call(s): sizes = {[len(g) for g in groups]}")

    try:
        claude_cli.preflight()
    except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
        print(f"CANNOT RUN: {e}")
        return 2

    all_records: dict[str, dict] = {}
    parse_errors: dict[str, str] = {}
    usage_rows = []

    for i, group in enumerate(groups):
        prompt = _build_prompt(prompt_template, group)
        start = time.time()
        result = claude_cli.run_prompt(prompt, model="haiku", timeout_seconds=900)
        duration = time.time() - start
        raw_path = QUAL_DIR / f"call_{i:02d}.json"
        raw_path.write_text(result.raw_stdout)
        usage_rows.append({"call": i, "session_ids": group, "n_sessions": len(group),
                            "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                            "duration_seconds": round(duration, 2), "model_actual": result.model})
        print(f"call {i}: model={result.model} input_tokens={result.input_tokens} "
              f"output_tokens={result.output_tokens} duration={duration:.1f}s -> {raw_path}", flush=True)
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
            record, err = _validate_record(sid, obj)
            if record is not None:
                all_records[sid] = record
            else:
                parse_errors[sid] = err

    after_hash = _manifest_hash()
    manifest_unchanged = before_hash == after_hash

    _score(all_records, parse_errors, pilot_labels, session_ids, usage_rows, manifest_unchanged)
    return 0


def _score(all_records, parse_errors, pilot_labels, session_ids, usage_rows, manifest_unchanged) -> None:
    from collections import Counter
    dom_agree = 0
    kappa_true, kappa_pred = [], []
    p_list, r_list, f_list = [], [], []
    trans_tp = trans_fp = trans_fn = 0
    disagreements = []

    for sid in session_ids:
        pilot_df = pilot_labels[sid]
        rec = all_records.get(sid)
        if rec is None:
            disagreements.append({"session_id": sid, "issue": "no_valid_record", "detail": parse_errors.get(sid)})
            continue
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
        pilot_has_transition = pilot_df.shape[0] > 1
        pred_has_transition = any(t.get("is_mode_transition") for t in rec.get("transitions", []))
        if pred_has_transition and pilot_has_transition:
            trans_tp += 1
        elif pred_has_transition and not pilot_has_transition:
            trans_fp += 1
        elif not pred_has_transition and pilot_has_transition:
            trans_fn += 1
        phase_diff = len(rec["phases"]) - pilot_df.shape[0]
        if not dom_match or f1 < 0.5 or abs(phase_diff) >= 2:
            disagreements.append({"session_id": sid, "issue": "substantive_disagreement",
                                   "pilot_dominant_mode": pilot_dom, "haiku_dominant_mode": pred_dom,
                                   "pilot_phase_count": int(pilot_df.shape[0]), "haiku_phase_count": len(rec["phases"]),
                                   "boundary_f1": round(f1, 3)})

    n_scored = len(all_records)
    kappa = _kappa_weighted_quadratic(kappa_true, kappa_pred) if kappa_true else float("nan")
    trans_precision = trans_tp / (trans_tp + trans_fp) if (trans_tp + trans_fp) else float("nan")
    trans_recall = trans_tp / (trans_tp + trans_fn) if (trans_tp + trans_fn) else float("nan")
    trans_f1 = (2 * trans_precision * trans_recall / (trans_precision + trans_recall)
                if trans_precision and trans_recall and (trans_precision + trans_recall) else float("nan"))
    metrics = {
        "n_pilot_sessions": len(session_ids),
        "n_valid_records": n_scored,
        "schema_valid_rate": n_scored / len(session_ids),
        "dominant_mode_agreement": dom_agree / n_scored if n_scored else float("nan"),
        "weighted_kappa": kappa,
        "boundary_precision_mean": sum(p_list) / len(p_list) if p_list else float("nan"),
        "boundary_recall_mean": sum(r_list) / len(r_list) if r_list else float("nan"),
        "boundary_f1_mean": sum(f_list) / len(f_list) if f_list else float("nan"),
        "transition_precision": trans_precision,
        "transition_recall": trans_recall,
        "transition_f1": trans_f1,
        "manifest_unchanged": manifest_unchanged,
    }
    decision = "USE_HAIKU_FOR_FULL_FIRST_PASS"
    reasons = []
    for key, threshold in DECISION_THRESHOLDS.items():
        val = metrics.get(key, float("nan"))
        ok = (val == val) and val >= threshold
        reasons.append(f"{key}={val:.3f} {'>=' if ok else '<'} {threshold} -> {'PASS' if ok else 'FAIL'}")
        if not ok:
            decision = "USE_SONNET_OR_HYBRID"

    (AF / "reports").mkdir(exist_ok=True)
    (AF / "reports" / "compact_haiku_qualification_test.json").write_text(json.dumps({
        "metrics": metrics, "decision": decision, "decision_reasons": reasons,
        "disagreements": disagreements, "usage": usage_rows,
    }, indent=2, default=str))

    print("\n" + "=" * 70)
    print(json.dumps(metrics, indent=2, default=str))
    print(f"\nDECISION: {decision}")
    for r in reasons:
        print(f"  {r}")
    print(f"\n{len(disagreements)} substantive disagreement(s):")
    for d in disagreements:
        print(f"  {d}")
    print(f"\nmanifest_unchanged: {manifest_unchanged}")


if __name__ == "__main__":
    raise SystemExit(main())
