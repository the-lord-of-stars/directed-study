"""Deduplicate SWE-Func-Loc parquet rows into one record per task instance.

Each instance appears once per preference variant; the task content is identical,
so we keep the vague issue, full problem statement, hints, and gold labels once.
"""
import json
import re
import sys
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "data" / "swe-func-loc"
OUT = Path(__file__).resolve().parents[1] / "outputs"
ISSUE_RE = re.compile(r"--- BEGIN ISSUE ---\n(.*?)\n--- END ISSUE ---", re.S)


def load(split):
    df = pd.read_parquet(DATA / f"{split}.parquet", columns=["data_source", "prompt", "ability", "extra_info"])
    rows = {}
    for r in df.itertuples():
        task = json.loads(r.ability.split("@", 1)[1])
        iid = task["instance_id"]
        user_msg = r.prompt[-1]["content"]
        m = ISSUE_RE.search(user_msg)
        vague = m.group(1).strip() if m else None
        rec = rows.setdefault(iid, {
            "split": split,
            "instance_id": iid,
            "repo": task.get("repo"),
            "source": task.get("source"),
            "difficulty": task.get("difficulty"),
            "is_vague": r.extra_info.get("is_vague"),
            "vague_issue": vague,
            "problem_statement": task.get("problem_statement"),
            "hints_text": task.get("hints_text") or "",
            "edited_functions": list(task.get("edited_functions") or []),
            "patch": task.get("patch"),
            "n_variants": 0,
        })
        rec["n_variants"] += 1
    return list(rows.values())


if __name__ == "__main__":
    splits = sys.argv[1:] or ["test_id", "test_ood"]
    recs = [x for s in splits for x in load(s)]
    out = OUT / "instances.jsonl"
    with out.open("w") as f:
        for x in recs:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    d = pd.DataFrame(recs)
    d["has_hints"] = d.hints_text.str.strip().ne("")
    d["n_funcs"] = d.edited_functions.str.len()
    d["n_files"] = d.edited_functions.apply(lambda fs: len({f.split(":")[0] for f in fs}))
    d["vague_len"] = d.vague_issue.fillna("").str.split().str.len()
    d["full_len"] = d.problem_statement.fillna("").str.split().str.len()
    print(d.groupby("split").agg(n=("instance_id", "size"), repos=("repo", "nunique"),
                                 vague=("is_vague", "mean"), has_hints=("has_hints", "mean"),
                                 funcs_med=("n_funcs", "median"), files_med=("n_files", "median"),
                                 vague_words_med=("vague_len", "median"), full_words_med=("full_len", "median")))
    print(d.groupby(["split", "source"]).size())
    print(d.repo.value_counts().head(15))
    print("wrote", out, len(recs))
