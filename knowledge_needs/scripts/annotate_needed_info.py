"""Annotate where each information category appears for SWE-Func-Loc instances (prompt v1).

Calls `user_4b5ab5fd -p` with tools disabled. Resumable: skips instance_ids already in the output file.
Usage: annotate_needed_info.py --ids outputs/sample20_ids.csv --out annotations/needed_info_v1_sample20.jsonl
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMPT_VERSION = "needed_info_v1"  # default; override with --prompt-version
CATS = ["REPRO", "OBSERVED", "EXPECTED", "CONDITION", "ENV_VERSION", "EXTERNAL_REF",
        "CODE_POINTER", "ROOT_CAUSE", "FIX_PROPOSAL"]
LOC = {"V", "F", "H", "ABSENT"}
VIS = {"V", "F", "H", "NONE"}
CONF = {"High", "Medium", "Low"}


def build_user_message(r):
    return (f"<vague_issue>\n{r['vague_issue']}\n</vague_issue>\n\n"
            f"<full_statement>\n{r['problem_statement']}\n</full_statement>\n\n"
            f"<hints>\n{r['hints_text'] or '(none)'}\n</hints>\n\n"
            f"<gold_edit_functions>\n" + "\n".join(r["edited_functions"]) + "\n</gold_edit_functions>\n")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


def validate(obj, r):
    errs = []
    src = {"V": norm(r["vague_issue"]), "F": norm(r["problem_statement"]), "H": norm(r["hints_text"])}
    cats = obj.get("categories", {})
    for c in CATS:
        x = cats.get(c)
        if not isinstance(x, dict):
            errs.append(f"missing {c}")
            continue
        if x.get("location") not in LOC:
            errs.append(f"{c}.location")
        if PROMPT_VERSION != "needed_info_v1" and not isinstance(x.get("vague_has_partial"), bool):
            errs.append(f"{c}.vague_has_partial")
        if x.get("confidence") not in CONF:
            errs.append(f"{c}.confidence")
        ev, loc = norm(x.get("evidence")), x.get("location")
        if loc in ("V", "F", "H") and not ev:
            errs.append(f"{c}: missing evidence")
        if loc == "ABSENT" and ev:
            errs.append(f"{c}: evidence with ABSENT")
        if loc in src and ev and ev not in src[loc]:
            errs.append(f"{c}: quote not found in {loc}")
    for k in ("gold_file_visible_in", "gold_function_visible_in"):
        if obj.get(k) not in VIS:
            errs.append(k)
    return errs


def call_claude(system, user, model):
    cmd = ["user_4b5ab5fd", "-p", "--model", model, "--tools", "", "--system-prompt", system,
           "--output-format", "json", "--no-session-persistence", "--disable-slash-commands"]
    p = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-500:] or p.stdout[-500:])
    out = p.stdout
    return json.loads(out[out.index("{"):])  # tolerate stray leading output


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return json.loads(text)


def work(args_r):
    r, system, model, retries = args_r
    last = None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            env = call_claude(system, build_user_message(r), model)
            raw = env.get("result", "")
            obj = parse_json(raw)
            errs = validate(obj, r)
            rec = {
                "instance_id": r["instance_id"], "annotation": obj, "validation_errors": errs,
                "attempt": attempt, "prompt_version": PROMPT_VERSION, "model_name": model,
                "run_timestamp": datetime.now(timezone.utc).isoformat(),
                "seconds": round(time.time() - t0, 1),
                "usage": env.get("usage"), "cost_usd_reported": env.get("total_cost_usd"),
            }
            if not errs or attempt == retries:
                return rec
            last = errs
        except Exception as e:  # malformed output or CLI failure: retry, then log
            last = [f"{type(e).__name__}: {e}"]
            if attempt == retries:
                return {"instance_id": r["instance_id"], "annotation": None, "validation_errors": last,
                        "attempt": attempt, "prompt_version": PROMPT_VERSION, "model_name": model,
                        "run_timestamp": datetime.now(timezone.utc).isoformat(), "raw": locals().get("raw")}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--prompt-version", default=PROMPT_VERSION)
    a = ap.parse_args()
    PROMPT_VERSION = a.prompt_version
    system = (ROOT / "prompts" / f"{PROMPT_VERSION}.md").read_text()
    ids = [x["instance_id"] for x in csv.DictReader(open(ROOT / a.ids))]
    inst = {}
    for line in open(ROOT / "outputs" / "instances.jsonl"):
        r = json.loads(line)
        if r["split"] == "test_id":
            inst[r["instance_id"]] = r
    out = ROOT / a.out
    done = set()
    if out.exists():
        done = {json.loads(l)["instance_id"] for l in open(out) if json.loads(l).get("annotation")}
    todo = [(inst[i], system, a.model, a.retries) for i in ids if i not in done]
    print(f"{len(todo)} to run, {len(done)} already done", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex, out.open("a") as f:
        for rec in ex.map(work, todo):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(rec["instance_id"], "ok" if rec["annotation"] and not rec["validation_errors"] else rec["validation_errors"], file=sys.stderr)
