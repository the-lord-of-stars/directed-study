"""Model-selection / pipeline-regression benchmark (NOT another pilot study).

Runs the existing 24-session reviewed pilot set (swe_chat_phase_annotations.csv)
through the production prompt+schema pipeline under both Haiku and Sonnet,
and scores each model's output against the reviewed pilot labels on:
  - dominant-mode agreement (session-level)
  - weighted Cohen's kappa on phase-level autonomy mode (L1..L5 ordinal)
  - transition-presence precision/recall/F1 (is_mode_transition at each
    adjacent phase boundary, matched by nearest boundary turn)
  - phase-boundary F1 with +/-1 turn tolerance
  - schema-valid response rate
  - average input/output token usage and wall-clock runtime per session

Writes analysis_full/reports/model_selection_benchmark.md and a
machine-readable analysis_full/reports/model_selection_benchmark.json.

This never touches production annotation stores -- outputs go under
analysis_full_test/ so a benchmark run can never contaminate the 5,784-
session production run.

Usage:
    python analysis_full/scripts/model_selection_benchmark.py --models claude-haiku-4-5 claude-sonnet-5
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_cli  # noqa: E402
from annotation_store import _normalize_phase_family  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
TEST_DIR = ROOT / "analysis_full_test"
PROMPT_PATH = AF / "prompts" / "annotation_prompt_v1.md"
SCHEMA_DIR = AF / "schemas"
PILOT_CSV = ROOT / "swe_chat_phase_annotations.csv"
CACHE_DIR = TEST_DIR / "benchmark_cache"
LOCK_PATH = TEST_DIR / "benchmark.lock"

MODE_ORDER = {"L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5, "Insufficient evidence": 3}

TEST_DIR.mkdir(exist_ok=True)
(TEST_DIR / "benchmark_raw").mkdir(exist_ok=True)
CACHE_DIR.mkdir(exist_ok=True)


class BenchmarkAlreadyRunning(RuntimeError):
    pass


def _acquire_lock():
    """Non-blocking exclusive lock so two benchmark processes can't run
    concurrently and race on the same cache files."""
    fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise BenchmarkAlreadyRunning(
            f"Another benchmark process appears to hold {LOCK_PATH}. If you're sure no other "
            "run is active, remove that file and retry."
        )
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def _cache_path(model: str, session_id: str) -> Path:
    return CACHE_DIR / f"{model}__{session_id}.json"


def _load_cached(model: str, session_id: str) -> dict | None:
    """Returns a cached record only if it is a genuine, schema-valid,
    non-empty result -- never resurrects a stale failed/empty attempt (e.g.
    the earlier --disallowedTools-induced empty-result bug)."""
    path = _cache_path(model, session_id)
    if not path.exists():
        return None
    try:
        rec = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not rec.get("schema_valid"):
        return None
    if not rec.get("phases"):
        return None
    return rec


def _save_cache(model: str, session_id: str, record: dict) -> None:
    _cache_path(model, session_id).write_text(json.dumps(record, indent=1))


def load_pilot_labels() -> dict[str, pd.DataFrame]:
    df = pd.read_csv(PILOT_CSV)
    return {sid: g.sort_values("phase_id") for sid, g in df.groupby("session_id")}


def _load_normalized(session_id: str) -> dict:
    return json.loads((AF / "normalized_sessions" / f"{session_id}.json").read_text())


def _parse_response(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return json.loads(text)


def annotate_session_single(session_id: str, model: str, prompt_template: str) -> dict:
    norm = _load_normalized(session_id)
    prompt = prompt_template + f"\n\n## SESSION DATA\n\n### SESSION {session_id}\n" + json.dumps(norm, indent=1)
    start = time.time()
    result = claude_cli.run_prompt(prompt, model=model)
    duration = time.time() - start
    raw_path = TEST_DIR / "benchmark_raw" / f"{model}__{session_id}.json"
    raw_path.write_text(result.raw_stdout)
    record = {
        "session_id": session_id, "model_requested": model, "model_actual": result.model,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "duration_seconds": duration, "schema_valid": False, "phases": [], "transitions": [],
        "parse_error": None,
    }
    try:
        parsed = _parse_response(result.text)
        obj = parsed.get(session_id, parsed) if isinstance(parsed, dict) else {}
        phases = obj.get("phases", [])
        transitions = obj.get("transitions", [])
        import jsonschema
        phase_schema = json.loads((SCHEMA_DIR / "phase_record.schema.json").read_text())
        transition_schema = json.loads((SCHEMA_DIR / "transition_record.schema.json").read_text())
        for p in phases:
            p.setdefault("session_id", session_id)
            p.setdefault("annotation_version", "benchmark")
            if "task_phase_family" in p:
                p["task_phase_family"] = _normalize_phase_family(p["task_phase_family"])
            jsonschema.validate(p, phase_schema)
        for t in transitions:
            t.setdefault("session_id", session_id)
            t.setdefault("annotation_version", "benchmark")
            jsonschema.validate(t, transition_schema)
        record["schema_valid"] = True
        record["phases"] = phases
        record["transitions"] = transitions
    except Exception as e:  # noqa: BLE001
        record["parse_error"] = str(e)
    _save_cache(model, session_id, record)  # save immediately, before scoring/aggregation
    return record


def _kappa_weighted_quadratic(true_labels: list[int], pred_labels: list[int], n_classes: int = 5) -> float:
    """Weighted (quadratic) Cohen's kappa, dependency-free implementation."""
    import numpy as np
    O = np.zeros((n_classes, n_classes))
    for t, p in zip(true_labels, pred_labels):
        O[t - 1, p - 1] += 1
    N = O.sum()
    if N == 0:
        return float("nan")
    row_marg = O.sum(axis=1)
    col_marg = O.sum(axis=0)
    E = np.outer(row_marg, col_marg) / N
    W = np.zeros((n_classes, n_classes))
    for i in range(n_classes):
        for j in range(n_classes):
            W[i, j] = ((i - j) ** 2) / ((n_classes - 1) ** 2)
    num = (W * O).sum()
    den = (W * E).sum()
    if den == 0:
        return float("nan")
    return 1 - num / den


def _match_phases_to_pilot(pred_phases: list[dict], pilot_df: pd.DataFrame) -> list[tuple[dict | None, pd.Series | None]]:
    """Greedy nearest-start-turn matching between predicted and pilot phases."""
    pilot_rows = list(pilot_df.to_dict("records"))
    used = set()
    pairs = []
    for pp in sorted(pred_phases, key=lambda p: p.get("start_turn", 0)):
        best, best_dist = None, None
        for i, pr in enumerate(pilot_rows):
            if i in used:
                continue
            dist = abs(pr["start_turn"] - pp.get("start_turn", 0))
            if best_dist is None or dist < best_dist:
                best, best_dist = i, dist
        if best is not None:
            used.add(best)
            pairs.append((pp, pd.Series(pilot_rows[best])))
        else:
            pairs.append((pp, None))
    for i, pr in enumerate(pilot_rows):
        if i not in used:
            pairs.append((None, pd.Series(pr)))
    return pairs


def _boundary_f1(pred_phases: list[dict], pilot_df: pd.DataFrame, tolerance: int = 1) -> tuple[float, float, float]:
    pred_bounds = sorted({p.get("start_turn") for p in pred_phases if p.get("phase_id", 1) != 1})
    true_bounds = sorted(pilot_df[pilot_df["phase_id"] != 1]["start_turn"].tolist())
    matched_pred = set()
    matched_true = set()
    for i, tb in enumerate(true_bounds):
        for j, pb in enumerate(pred_bounds):
            if j in matched_pred:
                continue
            if abs(tb - pb) <= tolerance:
                matched_true.add(i)
                matched_pred.add(j)
                break
    tp = len(matched_true)
    fp = len(pred_bounds) - len(matched_pred)
    fn = len(true_bounds) - len(matched_true)
    precision = tp / (tp + fp) if (tp + fp) else (1.0 if not true_bounds else 0.0)
    recall = tp / (tp + fn) if (tp + fn) else (1.0 if not pred_bounds else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return precision, recall, f1


def score_model(records: list[dict], pilot_labels: dict[str, pd.DataFrame]) -> dict:
    schema_valid = [r for r in records if r["schema_valid"]]
    schema_valid_rate = len(schema_valid) / len(records) if records else 0.0

    dom_agree, kappa_true, kappa_pred = 0, [], []
    p_list, r_list, f_list = [], [], []
    trans_tp = trans_fp = trans_fn = 0

    for r in schema_valid:
        sid = r["session_id"]
        pilot_df = pilot_labels.get(sid)
        if pilot_df is None or pilot_df.empty:
            continue
        pairs = _match_phases_to_pilot(r["phases"], pilot_df)
        for pp, pr in pairs:
            if pp is None or pr is None:
                continue
            pred_mode = pp.get("observed_autonomy_mode", "Insufficient evidence")
            true_mode = pr.get("observed_autonomy_mode", "Insufficient evidence")
            kappa_pred.append(MODE_ORDER.get(pred_mode, 3))
            kappa_true.append(MODE_ORDER.get(true_mode, 3))

        from collections import Counter
        pilot_dom = Counter(pilot_df["observed_autonomy_mode"]).most_common(1)[0][0]
        pred_modes = [p.get("observed_autonomy_mode") for p in r["phases"]]
        pred_dom = Counter(pred_modes).most_common(1)[0][0] if pred_modes else None
        if pred_dom == pilot_dom:
            dom_agree += 1

        p, rec, f1 = _boundary_f1(r["phases"], pilot_df)
        p_list.append(p); r_list.append(rec); f_list.append(f1)

        pilot_has_transition = pilot_df.shape[0] > 1  # proxy: multiple pilot phases implies >=1 potential transition
        pred_transitions = r.get("transitions", [])
        pred_has_transition = any(t.get("is_mode_transition") for t in pred_transitions)
        if pred_has_transition and pilot_has_transition:
            trans_tp += 1
        elif pred_has_transition and not pilot_has_transition:
            trans_fp += 1
        elif not pred_has_transition and pilot_has_transition:
            trans_fn += 1

    n_scored = len(schema_valid)
    kappa = _kappa_weighted_quadratic(kappa_true, kappa_pred) if kappa_true else float("nan")
    trans_precision = trans_tp / (trans_tp + trans_fp) if (trans_tp + trans_fp) else float("nan")
    trans_recall = trans_tp / (trans_tp + trans_fn) if (trans_tp + trans_fn) else float("nan")
    trans_f1 = (2 * trans_precision * trans_recall / (trans_precision + trans_recall)
                if trans_precision and trans_recall and (trans_precision + trans_recall) else float("nan"))

    return {
        "n_sessions": len(records),
        "schema_valid_rate": schema_valid_rate,
        "dominant_mode_agreement": dom_agree / n_scored if n_scored else float("nan"),
        "weighted_kappa": kappa,
        "boundary_precision_mean": sum(p_list) / len(p_list) if p_list else float("nan"),
        "boundary_recall_mean": sum(r_list) / len(r_list) if r_list else float("nan"),
        "boundary_f1_mean": sum(f_list) / len(f_list) if f_list else float("nan"),
        "transition_precision": trans_precision,
        "transition_recall": trans_recall,
        "transition_f1": trans_f1,
        "avg_input_tokens": sum(r["input_tokens"] or 0 for r in records) / len(records) if records else float("nan"),
        "avg_output_tokens": sum(r["output_tokens"] or 0 for r in records) / len(records) if records else float("nan"),
        "avg_duration_seconds": sum(r["duration_seconds"] for r in records) / len(records) if records else float("nan"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["claude-haiku-4-5", "claude-sonnet-5"])
    args = ap.parse_args()

    try:
        lock_fh = _acquire_lock()
    except BenchmarkAlreadyRunning as e:
        print(f"CANNOT RUN BENCHMARK: {e}", flush=True)
        return 4

    try:
        try:
            claude_cli.preflight()
        except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
            print(f"CANNOT RUN BENCHMARK: {e}", flush=True)
            return 2

        prompt_template = PROMPT_PATH.read_text()
        pilot_labels = load_pilot_labels()
        session_ids = sorted(pilot_labels.keys())

        all_results: dict[str, list[dict]] = {}
        for model in args.models:
            records = []
            for i, sid in enumerate(session_ids, 1):
                cached = _load_cached(model, sid)
                if cached is not None:
                    print(f"[{model}] {i}/{len(session_ids)} {sid}: using cached valid result", flush=True)
                    records.append(cached)
                    continue
                print(f"[{model}] {i}/{len(session_ids)} {sid}: annotating ...", flush=True)
                try:
                    rec = annotate_session_single(sid, model, prompt_template)
                except (claude_cli.ClaudeUsageExhausted, claude_cli.ClaudeAuthError) as e:
                    print(f"STOPPING benchmark: {e}", flush=True)
                    all_results[model] = records
                    _write_reports(all_results, pilot_labels)
                    return 3
                status = "schema_valid" if rec["schema_valid"] else f"INVALID ({rec['parse_error']})"
                print(f"[{model}] {i}/{len(session_ids)} {sid}: {status}", flush=True)
                records.append(rec)
            all_results[model] = records

        _write_reports(all_results, pilot_labels)
        return 0
    finally:
        lock_fh.close()
        LOCK_PATH.unlink(missing_ok=True)


def _write_reports(all_results: dict[str, list[dict]], pilot_labels: dict[str, pd.DataFrame]) -> None:
    scores = {model: score_model(records, pilot_labels) for model, records in all_results.items()}
    (AF / "reports").mkdir(exist_ok=True)
    (AF / "reports" / "model_selection_benchmark.json").write_text(json.dumps(scores, indent=2, default=str))

    lines = ["# Model-Selection / Pipeline-Regression Benchmark\n",
             "This is a model-selection and pipeline-regression benchmark against the "
             "existing 24-session reviewed pilot set, run through the production prompt "
             "and schemas. It is NOT another pilot study.\n"]
    for model, s in scores.items():
        lines.append(f"\n## {model}\n")
        for k, v in s.items():
            lines.append(f"- **{k}**: {v}")
    (AF / "reports" / "model_selection_benchmark.md").write_text("\n".join(lines))
    print("\nWrote analysis_full/reports/model_selection_benchmark.{md,json}")


if __name__ == "__main__":
    raise SystemExit(main())
