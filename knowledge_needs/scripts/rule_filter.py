"""Rule-based filter over all knowledge items (issue/hints items + fix items).

Rules (drop):
  R1 bare failing-test names: source == fail_to_pass and knowledge_type == CODE_STRUCTURE
  R2 repo-findable code structure: knowledge_type == CODE_STRUCTURE, at least one identifier, every
     identifier found by `git grep -w` at base_commit, and the item names no gold file/function
Needs the repos fetched at base_commit under ../data/repos (see data/repos/*_commits.json).
Usage: rule_filter.py [ids.csv]   (default: all instances that have a fetched commit)
"""
import csv
import re
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

from verify_repo_sources import identifiers

ROOT = Path(__file__).resolve().parents[1]
REPOS = ROOT.parent / "data" / "repos"
CORE = ["instance_id", "item_id", "content", "knowledge_type", "source", "evidence"]


def load_items():
    iss = pd.read_csv(ROOT / "outputs" / "knowledge_items_v3_all448_items.csv", usecols=CORE)
    fix = pd.read_csv(ROOT / "outputs" / "fix_items_v6_all448_items.csv")
    iss["origin"], fix["origin"] = "issue", "fix"
    return pd.concat([iss, fix], ignore_index=True)


def gold_names(funcs):
    """Gold file paths/basenames and the edited function names (last part of the qualified name).
    File stems and class names are left out: they are too common (e.g. `models`, `Command`) to signal a diagnosis."""
    names = set()
    for f in funcs:
        path, _, qual = f.partition(":")
        names |= {path, Path(path).name}
        parts = qual.split(".") if qual else []
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]  # a constructor edit is named by its class
        if parts:
            names.add(parts[-1])
    return {n for n in names if len(n) > 2}


def mentions(text, names):
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in names)


class Grep:
    def __init__(self):
        self.cache = {}

    def __call__(self, repo_dir, sha, tok):
        key = (str(repo_dir), sha, tok)
        if key not in self.cache:
            r = subprocess.run(["git", "-C", str(repo_dir), "grep", "-q", "-F", "-w", tok, sha, "--"], capture_output=True)
            self.cache[key] = r.returncode == 0
        return self.cache[key]


if __name__ == "__main__":
    commits = {}
    for f in REPOS.glob("*_commits.json"):
        commits.update({iid: (repo, sha) for repo, sha, iid in json.load(open(f))})
    ids = [r["instance_id"] for r in csv.DictReader(open(ROOT / sys.argv[1]))] if len(sys.argv) > 1 else sorted(commits)
    gold = {json.loads(l)["instance_id"]: json.loads(l)["edited_functions"] for l in open(ROOT / "outputs" / "fix_sources_test448.jsonl")}
    items = load_items()
    items = items[items.instance_id.isin(ids)].copy()
    grep = Grep()
    r2, toks_found = [], []
    for row in items.itertuples():
        g = gold_names(gold[row.instance_id])
        text = f"{row.content} {row.evidence}"
        mentions_gold = mentions(text, g)
        if row.knowledge_type != "CODE_STRUCTURE" or mentions_gold:
            r2.append(False); toks_found.append(""); continue
        repo, sha = commits[row.instance_id]
        toks = identifiers(text)
        hits = [t for t in toks if grep(REPOS / repo.replace("/", "__"), sha, t)]
        r2.append(bool(toks) and len(hits) == len(toks)); toks_found.append("|".join(sorted(hits)))
    items["R1_fail_to_pass_name"] = (items.source == "fail_to_pass") & (items.knowledge_type == "CODE_STRUCTURE")
    items["R2_repo_findable_structure"] = r2
    items["grep_hits"] = toks_found
    items["dropped"] = items.R1_fail_to_pass_name | items.R2_repo_findable_structure
    tag = Path(sys.argv[1]).stem if len(sys.argv) > 1 else "fetched"
    items.to_csv(ROOT / "outputs" / f"rule_filter_{tag}.csv", index=False)
    print(f"tasks {items.instance_id.nunique()}, items {len(items)}")
    print(f"R1 drops {int(items.R1_fail_to_pass_name.sum())}, R2 drops {int((items.R2_repo_findable_structure & ~items.R1_fail_to_pass_name).sum())}, kept {int((~items.dropped).sum())}")
    print(pd.crosstab(items.knowledge_type, items.dropped, margins=True))
