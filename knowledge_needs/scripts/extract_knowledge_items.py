"""Split each instance's user-side knowledge (problem_statement + hints_text) into typed knowledge items.

Calls `user_4b5ab5fd -p` with tools disabled. Resumable: skips instance_ids already completed in the output file.
Usage: extract_knowledge_items.py --ids outputs/sample20_ids.csv --out annotations/knowledge_items_v3_sample20.jsonl
"""
import argparse
import csv
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from annotate_needed_info import call_claude, norm, parse_json

ROOT = Path(__file__).resolve().parents[1]
PROMPT_VERSION = "knowledge_items_v3"
TYPES = {"INTENT", "OBSERVATION", "REPRODUCTION", "CONDITION", "ENVIRONMENT", "DOMAIN",
         "CODE_STRUCTURE", "ROOT_CAUSE", "FIX_IDEA"}


def build_user_message(r):
    return (f"<full_statement>\n{r['problem_statement']}\n</full_statement>\n\n"
            f"<hints>\n{r['hints_text'] or '(none)'}\n</hints>\n")


def validate(obj, r):
    src = {"full_statement": norm(r["problem_statement"]), "hints": norm(r["hints_text"])}
    items = obj.get("items")
    if not isinstance(items, list) or not items:
        return ["no items"]
    errs = []
    for k, it in enumerate(items):
        if it.get("knowledge_type") not in TYPES:
            errs.append(f"item {k}: type {it.get('knowledge_type')}")
        if it.get("source") not in src:
            errs.append(f"item {k}: source {it.get('source')}")
        elif norm(it.get("evidence")) not in src[it["source"]] or not norm(it.get("evidence")):
            errs.append(f"item {k}: quote not found in {it.get('source')}")
        if not (it.get("content") or "").strip():
            errs.append(f"item {k}: empty content")
    return errs


def work(job):
    r, system, model, retries = job
    last, raw = None, None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            env = call_claude(system, build_user_message(r), model)
            raw = env.get("result", "")
            obj = parse_json(raw)
            errs = validate(obj, r)
            if not errs or attempt == retries:
                return {"instance_id": r["instance_id"], "annotation": obj, "validation_errors": errs,
                        "attempt": attempt, "prompt_version": PROMPT_VERSION, "model_name": model,
                        "run_timestamp": datetime.now(timezone.utc).isoformat(),
                        "seconds": round(time.time() - t0, 1), "usage": env.get("usage"),
                        "cost_usd_reported": env.get("total_cost_usd")}
            last = errs
        except Exception as e:  # malformed output or CLI failure: retry, then log
            last = [f"{type(e).__name__}: {e}"]
    return {"instance_id": r["instance_id"], "annotation": None, "validation_errors": last,
            "attempt": retries, "prompt_version": PROMPT_VERSION, "model_name": model,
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
    inst = {}
    for line in open(ROOT / "outputs" / "instances.jsonl"):
        r = json.loads(line)
        if r["split"] == "test_id":
            inst[r["instance_id"]] = r
    out = ROOT / a.out
    done = {json.loads(l)["instance_id"] for l in open(out) if json.loads(l).get("annotation")} if out.exists() else set()
    todo = [(inst[i], system, a.model, a.retries) for i in ids if i not in done]
    print(f"{len(todo)} to run, {len(done)} already done", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex, out.open("a") as f:
        for rec in ex.map(work, todo):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(rec["instance_id"], "ok" if rec["annotation"] and not rec["validation_errors"] else rec["validation_errors"], file=sys.stderr)
