"""Grep-check knowledge-item source labels against the repository at the pre-fix commit.

For each item, extract code-like identifiers from its content and evidence and look them up with
`git grep` at base_commit. Repo-sourced items (REPO_CODE / REPO_ARTIFACT) with no identifier found
are flagged; non-repo items whose identifiers are all found in the repo are flagged as possible mislabels.
A hit only shows the symbol exists in the repo, not that the item's claim is readable there.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPOS = ROOT.parent / "data" / "repos"

ID_RE = re.compile(r"`([^`]{2,80})`|\b([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b"
                   r"|\b([a-z][a-z0-9]*_[a-z0-9_]+)\b|\b([A-Z][a-z0-9]+[A-Z][A-Za-z0-9]+)\b|\b([A-Za-z_]\w*)\(")
STOP = {"e.g", "i.e", "etc"}


def identifiers(text):
    out = set()
    for m in ID_RE.finditer(text or ""):
        tok = next(g for g in m.groups() if g)
        tok = tok.strip().rstrip("()").split("(")[0]
        if len(tok) < 3 or tok.lower() in STOP or " " in tok:
            continue
        out.add(tok.split(".")[-1] if tok.count(".") > 2 else tok)  # long dotted paths: grep the last part
    return out


def in_repo(repo_dir, sha, tok):
    r = subprocess.run(["git", "-C", str(repo_dir), "grep", "-q", "-F", "-w", tok, sha, "--"],
                       capture_output=True)
    return r.returncode == 0



if __name__ == "__main__":
    labels_path = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "annotations/item_labels_v4_sample20.jsonl")
    inst = {}
    for l in open(ROOT / "outputs" / "instances.jsonl"):
        r = json.loads(l)
        if r["split"] == "test_id":
            inst[r["instance_id"]] = r
    commits = {iid: (repo, sha) for repo, sha, iid in json.load(open(REPOS / "pilot_commits.json"))}
    items = pd.read_csv(ROOT / "outputs" / "knowledge_items_v3_all448_items.csv")

    rows = []
    for l in open(labels_path):
        rec = json.loads(l)
        if not rec["annotation"]:
            continue
        iid = rec["instance_id"]
        repo, sha = commits[iid]
        repo_dir = REPOS / repo.replace("/", "__")
        its = items[items.instance_id == iid].set_index("item_id")
        for lab in rec["annotation"]["labels"]:
            it = its.loc[lab["item_id"]]
            toks = identifiers(f"{it.content} {it.evidence}")
            found = sorted(t for t in toks if in_repo(repo_dir, sha, t))
            rows.append({"instance_id": iid, "item_id": lab["item_id"], "knowledge_type": it.knowledge_type,
                         "content": it.content, **{k: lab[k] for k in ("source", "in_vague", "relevance", "leaks_answer", "confidence")},
                         "n_identifiers": len(toks), "n_found": len(found), "found": "|".join(found)})
    d = pd.DataFrame(rows)
    d["repo_label"] = d.source.isin(["REPO_CODE", "REPO_ARTIFACT"])
    d["check"] = "no_identifiers"
    d.loc[d.n_identifiers > 0, "check"] = "partly_found"
    d.loc[(d.n_identifiers > 0) & (d.n_found == d.n_identifiers), "check"] = "all_found"
    d.loc[(d.n_identifiers > 0) & (d.n_found == 0), "check"] = "none_found"
    d.to_csv(ROOT / "outputs" / "item_labels_v4_sample20_verified.csv", index=False)
    print(pd.crosstab(d.source, d.check, margins=True))
    print("\nrepo-labelled but no identifier found in repo:")
    for r in d[d.repo_label & (d.check == "none_found")].itertuples():
        print(f"  {r.instance_id[:26]:26} #{r.item_id:<2} {r.source:13} | {r.content[:110]}")
    print("\nnon-repo label but all identifiers found in repo:")
    for r in d[~d.repo_label & (d.check == "all_found")].itertuples():
        print(f"  {r.instance_id[:26]:26} #{r.item_id:<2} {r.source:10} {r.knowledge_type:14} | {r.content[:100]} [{r.found}]")
