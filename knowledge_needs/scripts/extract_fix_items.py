"""Split each instance's fix (patch, test_patch, FAIL_TO_PASS) into typed knowledge items (prompt v6),
linking each to the matching issue item from knowledge_items_v3 when one exists.

Calls `user_4b5ab5fd -p`, tools disabled. Resumable: skips instance_ids already completed in the output file.
Usage: extract_fix_items.py --ids outputs/sample20_ids.csv --out annotations/fix_items_v6_sample20.jsonl
"""
import argparse
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from annotate_needed_info import call_claude, norm, parse_json

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT.parent / "data" / "swe-func-loc"
PROMPT_VERSION = "fix_items_v6"
TYPES = {"INTENT", "OBSERVATION", "REPRODUCTION", "CONDITION", "ENVIRONMENT", "DOMAIN",
         "CODE_STRUCTURE", "ROOT_CAUSE", "FIX_IDEA"}


def load_tasks(ids):
    """Full ability JSON (test_patch, FAIL_TO_PASS are not in instances.jsonl) for the requested ids.
    Uses the compact outputs/fix_sources_*.jsonl export when present (e.g. in a cloud checkout without parquet)."""
    tasks = {}
    for f in sorted((ROOT / "outputs").glob("fix_sources_*.jsonl")):
        for l in open(f):
            t = json.loads(l)
            if t["instance_id"] in ids:
                tasks.setdefault(t["instance_id"], t)
    if len(tasks) == len(ids):
        return tasks
    for f in ("test_id.parquet", "train_12n1.parquet"):
        for a in pd.read_parquet(DATA / f, columns=["ability"]).ability:
            t = json.loads(a.split("@", 1)[1])
            if t["instance_id"] in ids and t["instance_id"] not in tasks:
                tasks[t["instance_id"]] = t
        if len(tasks) == len(ids):
            break
    return tasks


def sources(t):
    f2p = t.get("FAIL_TO_PASS") or "[]"
    f2p = "\n".join(json.loads(f2p) if isinstance(f2p, str) else f2p)
    return {"patch": t.get("patch") or "", "test_patch": t.get("test_patch") or "", "fail_to_pass": f2p}


def build_user_message(src, issue_items):
    items = "\n".join(f"[{r.item_id}] ({r.knowledge_type}) {r.content}" for r in issue_items.itertuples())
    return (f"<issue_items>\n{items or '(none)'}\n</issue_items>\n\n<patch>\n{src['patch']}\n</patch>\n\n"
            f"<test_patch>\n{src['test_patch']}\n</test_patch>\n\n<fail_to_pass>\n{src['fail_to_pass']}\n</fail_to_pass>\n")


def validate(obj, src, n_issue):
    text = {k: norm(v) for k, v in src.items()}
    items = obj.get("items")
    if not isinstance(items, list) or not items:
        return ["no items"]
    errs = []
    for k, it in enumerate(items):
        if it.get("knowledge_type") not in TYPES:
            errs.append(f"item {k}: type {it.get('knowledge_type')}")
        s, ev = it.get("source"), norm(it.get("evidence"))
        if s not in text:
            errs.append(f"item {k}: source {s}")
        elif not ev or ev not in text[s]:
            errs.append(f"item {k}: quote not found in {s}")
        mi = it.get("matched_issue_item")
        if mi is not None and not (isinstance(mi, int) and 1 <= mi <= n_issue):
            errs.append(f"item {k}: matched_issue_item {mi}")
    return errs


def work(job):
    iid, src, issue_items, system, model, retries = job
    last, raw = None, None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            env = call_claude(system, build_user_message(src, issue_items), model)
            raw = env.get("result", "")
            obj = parse_json(raw)
            errs = validate(obj, src, len(issue_items))
            if not errs or attempt == retries:
                return {"instance_id": iid, "annotation": obj, "validation_errors": errs, "attempt": attempt,
                        "prompt_version": PROMPT_VERSION, "model_name": model,
                        "run_timestamp": datetime.now(timezone.utc).isoformat(),
                        "seconds": round(time.time() - t0, 1), "usage": env.get("usage"),
                        "cost_usd_reported": env.get("total_cost_usd")}
            last = errs
        except Exception as e:  # malformed output or CLI failure: retry, then log
            last = [f"{type(e).__name__}: {e}"]
    return {"instance_id": iid, "annotation": None, "validation_errors": last, "attempt": retries,
            "prompt_version": PROMPT_VERSION, "model_name": model,
            "run_timestamp": datetime.now(timezone.utc).isoformat(), "raw": raw}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--retries", type=int, default=1)
    a = ap.parse_args()
    system = (ROOT / "prompts" / f"{PROMPT_VERSION}.md").read_text()
    ids = [x["instance_id"] for x in csv.DictReader(open(ROOT / a.ids))]
    out = ROOT / a.out
    done = {json.loads(l)["instance_id"] for l in open(out) if json.loads(l).get("annotation")} if out.exists() else set()
    ids = [i for i in ids if i not in done]
    tasks = load_tasks(set(ids))
    items = pd.read_csv(ROOT / "outputs" / "knowledge_items_v3_all448_items.csv")
    jobs = [(i, sources(tasks[i]), items[items.instance_id == i], system, a.model, a.retries) for i in ids]
    print(f"{len(jobs)} to run, {len(done)} already done", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex, out.open("a") as f:
        for rec in ex.map(work, jobs):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(rec["instance_id"], "ok" if rec["annotation"] and not rec["validation_errors"] else rec["validation_errors"], file=sys.stderr)
