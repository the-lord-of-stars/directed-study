"""Merge issue/hints items and fix items into one table per test instance.

Output columns: uid (instance_id#origin-item_id), instance_id, origin (issue|fix), item_id, content,
knowledge_type, source, evidence, duplicate_of (uid of the issue item a fix item restates, else empty),
mentions_gold, R1_fail_to_pass_name, R2_neutral_code_structure, keep.
  R1: source == fail_to_pass and knowledge_type == CODE_STRUCTURE (bare failing-test names)
  R2: knowledge_type == CODE_STRUCTURE, not from test_patch (new tests are not in the pre-fix repo), and
      names no gold file/function -> neutral structure the agent can read from the repo itself
keep = not a duplicate and no rule fired.
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from rule_filter import gold_names, mentions  # noqa: E402
CORE = ["instance_id", "item_id", "content", "knowledge_type", "source", "evidence"]

iss = pd.read_csv(ROOT / "outputs" / "knowledge_items_v3_all448_items.csv", usecols=CORE)  # drops stray model keys
fix = pd.read_csv(ROOT / "outputs" / "fix_items_v6_all448_items.csv")
iss["origin"], fix["origin"] = "issue", "fix"
d = pd.concat([iss, fix], ignore_index=True)
d["uid"] = d.instance_id + "#" + d.origin + "-" + d.item_id.astype(str)
d["duplicate_of"] = ""
m = d.matched_issue_item.notna()
d.loc[m, "duplicate_of"] = d.loc[m, "instance_id"] + "#issue-" + d.loc[m, "matched_issue_item"].astype(int).astype(str)
d["R1_fail_to_pass_name"] = (d.source == "fail_to_pass") & (d.knowledge_type == "CODE_STRUCTURE")
gold = {json.loads(l)["instance_id"]: gold_names(json.loads(l)["edited_functions"])
        for l in open(ROOT / "outputs" / "fix_sources_test448.jsonl")}
d["mentions_gold"] = [mentions(f"{c} {e}", gold[i]) for i, c, e in zip(d.instance_id, d.content, d.evidence.fillna(""))]
d["R2_neutral_code_structure"] = ((d.knowledge_type == "CODE_STRUCTURE") & ~d.R1_fail_to_pass_name
                                  & (d.source != "test_patch") & ~d.mentions_gold)
d["keep"] = (d.duplicate_of == "") & ~d.R1_fail_to_pass_name & ~d.R2_neutral_code_structure
meta = pd.read_json(ROOT / "outputs" / "fix_sources_test448.jsonl", lines=True)[["instance_id", "repo", "base_commit"]]
d = d.merge(meta, on="instance_id", how="left")
cols = ["uid", "instance_id", "repo", "base_commit", "origin", "item_id", "content", "knowledge_type", "source", "evidence",
        "duplicate_of", "mentions_gold", "R1_fail_to_pass_name", "R2_neutral_code_structure", "keep"]
d = d[cols].sort_values(["instance_id", "origin", "item_id"], key=lambda s: s.map({"issue": 0, "fix": 1}) if s.name == "origin" else s)
d.to_csv(ROOT / "outputs" / "knowledge_items_merged_test448.csv", index=False)
print(f"rows {len(d)}, instances {d.instance_id.nunique()}, duplicates {int((d.duplicate_of != '').sum())}, "
      f"R1 {int(d.R1_fail_to_pass_name.sum())}, R2 {int(d.R2_neutral_code_structure.sum())}, keep {int(d.keep.sum())}")
k = d[d.keep]
print("kept per instance:", k.groupby("instance_id").size().describe()[["mean", "50%", "min", "max"]].round(1).to_dict())
print(k.knowledge_type.value_counts().to_dict())
