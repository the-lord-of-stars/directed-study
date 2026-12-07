"""Extract knowledge items from PPP agent-user dialogs (trajectories saved with PPP_SAVE_TRAJ=1).

Turns are labelled by speaker: the first user message is USER_PROMPT; a user message right after an
assistant message whose first function call is ask_question is USER_ANSWER (the env executes only the
first call); other user messages are TOOL output. Calls `user_4b5ab5fd -p`, tools disabled. Resumable by rollout key.
Usage: extract_dialog_items.py --results <results.json ...> --out annotations/dialog_items_v5.jsonl
"""
import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from annotate_needed_info import call_claude, norm, parse_json

ROOT = Path(__file__).resolve().parents[1]
PROMPT_VERSION = "dialog_items_v5"
TYPES = {"INTENT", "OBSERVATION", "REPRODUCTION", "CONDITION", "ENVIRONMENT", "DOMAIN", "CODE_STRUCTURE",
         "ROOT_CAUSE", "FIX_IDEA", "PREFERENCE", "EXPERTISE", "TASK_CONSTRAINT", "ANSWER"}
SPEAKERS = {"USER_PROMPT", "USER_ANSWER", "AGENT", "TOOL"}
TOOL_CHARS = 1500
FUNC_RE = re.compile(r"<function=([a-z_]+)>")


def instance_id_of(rollout):
    m = re.search(r"--- BEGIN ISSUE ---\n(.*?)\n--- END ISSUE ---", rollout["trajectory"][1]["content"], re.S)
    return m.group(1).strip() if m else None


def label_turns(traj):
    turns, prev_call = [], None
    for i, m in enumerate(traj):
        c = m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
        if m["role"] == "system":
            continue
        if m["role"] == "assistant":
            calls = FUNC_RE.findall(c)
            prev_call = calls[0] if calls else None
            turns.append((i, "AGENT", c))
        elif i == 1:
            turns.append((i, "USER_PROMPT", c[c.find("--------------------- NEW TASK DESCRIPTION"):] or c))
        elif prev_call == "ask_question":
            turns.append((i, "USER_ANSWER", c))
        else:
            if len(c) > TOOL_CHARS:
                c = c[:TOOL_CHARS // 2] + f"\n...[{len(c) - TOOL_CHARS} chars truncated]...\n" + c[-TOOL_CHARS // 2:]
            turns.append((i, "TOOL", c))
    return turns


def build_user_message(turns, issue_items):
    dialog = "\n\n".join(f"[turn {i}] {sp}:\n{c}" for i, sp, c in turns)
    items = "\n".join(f"[{r.item_id}] ({r.knowledge_type}) {r.content}" for r in issue_items.itertuples())
    return f"<issue_items>\n{items or '(none)'}\n</issue_items>\n\n<dialog>\n{dialog}\n</dialog>\n"


def validate(obj, turns, n_issue):
    text = {i: norm(c) for i, _, c in turns}
    items = obj.get("items")
    if not isinstance(items, list) or not items:
        return ["no items"]
    errs = []
    for k, it in enumerate(items):
        if it.get("knowledge_type") not in TYPES:
            errs.append(f"item {k}: type {it.get('knowledge_type')}")
        if it.get("speaker") not in SPEAKERS:
            errs.append(f"item {k}: speaker {it.get('speaker')}")
        t = it.get("turn")
        if t not in text:
            errs.append(f"item {k}: turn {t}")
        elif norm(it.get("evidence")) and norm(it.get("evidence")) not in text[t]:
            errs.append(f"item {k}: quote not found in turn {t}")
        mi = it.get("matched_issue_item")
        if mi is not None and not (isinstance(mi, int) and 1 <= mi <= n_issue):
            errs.append(f"item {k}: matched_issue_item {mi}")
    return errs


def work(job):
    key, meta, turns, issue_items, system, model, retries = job
    last, raw = None, None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            env = call_claude(system, build_user_message(turns, issue_items), model)
            raw = env.get("result", "")
            obj = parse_json(raw)
            errs = validate(obj, turns, len(issue_items))
            if not errs or attempt == retries:
                return {"rollout_key": key, **meta, "annotation": obj, "validation_errors": errs,
                        "n_turns": len(turns), "attempt": attempt, "prompt_version": PROMPT_VERSION,
                        "model_name": model, "run_timestamp": datetime.now(timezone.utc).isoformat(),
                        "seconds": round(time.time() - t0, 1), "usage": env.get("usage"),
                        "cost_usd_reported": env.get("total_cost_usd")}
            last = errs
        except Exception as e:  # malformed output or CLI failure: retry, then log
            last = [f"{type(e).__name__}: {e}"]
    return {"rollout_key": key, **meta, "annotation": None, "validation_errors": last, "attempt": retries,
            "prompt_version": PROMPT_VERSION, "model_name": model,
            "run_timestamp": datetime.now(timezone.utc).isoformat(), "raw": raw}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--retries", type=int, default=1)
    a = ap.parse_args()
    system = (ROOT / "prompts" / f"{PROMPT_VERSION}.md").read_text()
    inst = [json.loads(l) for l in open(ROOT / "outputs" / "instances.jsonl")]
    vague2id = {r["vague_issue"]: r["instance_id"] for r in inst if r["split"] == "test_id"}
    items = pd.read_csv(ROOT / "outputs" / "knowledge_items_v3_all448_items.csv")
    out = ROOT / a.out
    done = {json.loads(l)["rollout_key"] for l in open(out) if json.loads(l).get("annotation")} if out.exists() else set()
    jobs = []
    for path in a.results:
        res = json.load(open(path))["results"]
        for k, r in enumerate(res):
            if not r.get("trajectory"):
                continue
            iid = vague2id.get(instance_id_of(r))
            key = f"{Path(path).name}#{k}"
            if key in done:
                continue
            meta = {"results_file": Path(path).name, "index": k, "instance_id": iid, "data_source": r["data_source"],
                    "reward": r["reward"], "f1": r["productivity_score"], "if_ask_question": r["if_ask_question"]}
            jobs.append((key, meta, label_turns(r["trajectory"]),
                         items[items.instance_id == iid], system, a.model, a.retries))
    print(f"{len(jobs)} to run, {len(done)} already done", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex, out.open("a") as f:
        for rec in ex.map(work, jobs):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(rec["rollout_key"], rec.get("instance_id"), "ok" if rec["annotation"] and not rec["validation_errors"] else rec["validation_errors"], file=sys.stderr)
