"""Compare LLM needed-info annotations with the manual v0 pilot labels and summarize cost."""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CATS = ["REPRO", "OBSERVED", "EXPECTED", "CONDITION", "ENV_VERSION", "EXTERNAL_REF",
        "CODE_POINTER", "ROOT_CAUSE", "FIX_PROPOSAL"]
ann_path = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "annotations/needed_info_v1_sample20.jsonl")

man = pd.read_csv(ROOT / "outputs" / "needed_sets_sample20_v0.csv").set_index("instance_id")
recs = [json.loads(l) for l in open(ann_path)]
ok = [r for r in recs if r["annotation"]]
print(f"records {len(recs)}, parsed {len(ok)}, with validation errors {sum(bool(r['validation_errors']) for r in ok)}")
for r in ok:
    if r["validation_errors"]:
        print("  ", r["instance_id"], r["validation_errors"])

rows = []
for r in ok:
    a = r["annotation"]
    for c in CATS:
        llm = a["categories"][c]["location"].replace("ABSENT", "-")
        hum = man.loc[r["instance_id"], c]
        rows.append({"instance_id": r["instance_id"], "cat": c, "llm": llm, "human": hum,
                     "conf": a["categories"][c]["confidence"],
                     "llm_needed": llm in "FH", "human_needed": hum in "FH"})
d = pd.DataFrame(rows)
d["exact"] = d.llm == d.human
d["needed_agree"] = d.llm_needed == d.human_needed
print("\nexact location agreement:", round(d.exact.mean(), 3), " needed/not-needed agreement:", round(d.needed_agree.mean(), 3))
print(d.groupby("cat")[["exact", "needed_agree"]].mean().round(2))
print("\nby LLM confidence:\n", d.groupby("conf")[["exact"]].agg(["mean", "size"]))
print("\nconfusion (rows=human, cols=llm):\n", pd.crosstab(d.human, d.llm))
dis = d[~d.exact]
dis.to_csv(ROOT / "outputs" / "pilot_disagreements_v1.csv", index=False)
print(f"\n{len(dis)} disagreements written to outputs/pilot_disagreements_v1.csv")

gold = pd.DataFrame([{"instance_id": r["instance_id"], "llm_func": r["annotation"]["gold_function_visible_in"].replace("NONE", "-"),
                      "human": man.loc[r["instance_id"], "gold_name_visible_in"]} for r in ok])
print("\ngold function visibility agreement:", round((gold.llm_func == gold.human).mean(), 3))
print(pd.crosstab(gold.human, gold.llm_func))

u = pd.DataFrame([{**(r.get("usage") or {}), "cost": r.get("cost_usd_reported"), "sec": r.get("seconds")} for r in ok])
tok = u[["input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"]].sum()
print("\ntokens total:", tok.to_dict())
print(f"reported cost total ${u.cost.sum():.3f}, per instance ${u.cost.mean():.4f}, est. 448 instances ${u.cost.mean()*448:.2f}")
print(f"seconds per instance (median) {u.sec.median()}")
