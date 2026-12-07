"""Label existing knowledge items with source, in_vague, relevance, and answer leakage (prompt v4).

Input: knowledge items from knowledge_items_v3 (one record per instance). Calls `user_4b5ab5fd -p`, tools disabled.
Resumable: skips instance_ids already completed in the output file.
Usage: label_items.py --ids outputs/sample20_ids.csv --out annotations/item_labels_v4_sample20.jsonl
"""
import argparse
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from annotate_needed_info import call_claude, parse_json

ROOT = Path(__file__).resolve().parents[1]
PROMPT_VERSION = "item_labels_v4"
ITEMS_FILE = ROOT / "annotations" / "knowledge_items_v3_all448.jsonl"
ALLOWED = {"source": {"REPO_CODE", "REPO_ARTIFACT", "EXTERNAL", "CHAT_ONLY", "MEMORY"},
           "in_vague": {"FULL", "PARTIAL", "NONE"},
           "relevance": {"DECISIVE", "HELPFUL", "IRRELEVANT"},
           "confidence": {"High", "Medium", "Low"}}


def load_items():
    recs = {}
    for l in open(ITEMS_FILE):  # append-only across reruns: keep the last successful record
        r = json.loads(l)
        if r["annotation"] or r["instance_id"] not in recs:
            recs[r["instance_id"]] = r
    return {i: r["annotation"]["items"] for i, r in recs.items() if r["annotation"]}


def build_user_message(r, items):
    lines = "\n".join(f"[{k + 1}] ({it['knowledge_type']}) {it['content']}" for k, it in enumerate(items))
    return (f"<vague_issue>\n{r['vague_issue']}\n</vague_issue>\n\n"
            f"<gold_functions>\n" + "\n".join(r["edited_functions"]) + "\n</gold_functions>\n\n"
            f"<gold_patch>\n{r['patch']}\n</gold_patch>\n\n"
            f"<knowledge_items>\n{lines}\n</knowledge_items>\n")


def validate(obj, n):
    labels = obj.get("labels")
    if not isinstance(labels, list):
        return ["no labels"]
    errs = []
    ids = [x.get("item_id") for x in labels]
    if sorted(ids) != list(range(1, n + 1)):
        errs.append(f"item_ids {sorted(i for i in ids if isinstance(i, int))[:5]}... != 1..{n}")
    for x in labels:
        for k, ok in ALLOWED.items():
            if x.get(k) not in ok:
                errs.append(f"item {x.get('item_id')}: {k}={x.get(k)}")
        if not isinstance(x.get("leaks_answer"), bool):
            errs.append(f"item {x.get('item_id')}: leaks_answer")
    return errs


def work(job):
    r, items, system, model, retries = job
    last, raw = None, None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            env = call_claude(system, build_user_message(r, items), model)
            raw = env.get("result", "")
            obj = parse_json(raw)
            errs = validate(obj, len(items))
            if not errs or attempt == retries:
                return {"instance_id": r["instance_id"], "annotation": obj, "validation_errors": errs,
                        "n_items": len(items), "attempt": attempt, "prompt_version": PROMPT_VERSION,
                        "model_name": model, "run_timestamp": datetime.now(timezone.utc).isoformat(),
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
    ap.add_argument("--retries", type=int, default=2)
    a = ap.parse_args()
    system = (ROOT / "prompts" / f"{PROMPT_VERSION}.md").read_text()
    items = load_items()
    inst = {}
    for line in open(ROOT / "outputs" / "instances.jsonl"):
        r = json.loads(line)
        if r["split"] == "test_id":
            inst[r["instance_id"]] = r
    ids = [x["instance_id"] for x in csv.DictReader(open(ROOT / a.ids))]
    out = ROOT / a.out
    done = {json.loads(l)["instance_id"] for l in open(out) if json.loads(l).get("annotation")} if out.exists() else set()
    todo = [(inst[i], items[i], system, a.model, a.retries) for i in ids if i not in done]
    print(f"{len(todo)} to run, {len(done)} already done", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex, out.open("a") as f:
        for rec in ex.map(work, todo):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(rec["instance_id"], "ok" if rec["annotation"] and not rec["validation_errors"] else rec["validation_errors"], file=sys.stderr)
