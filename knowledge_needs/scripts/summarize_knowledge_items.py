"""Flatten knowledge items to CSV and summarize type distributions."""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ORDER = ["INTENT", "OBSERVATION", "REPRODUCTION", "CONDITION", "ENVIRONMENT", "DOMAIN",
         "CODE_STRUCTURE", "ROOT_CAUSE", "FIX_IDEA"]
src = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "annotations/knowledge_items_v3_sample20.jsonl")
recs = {}
for l in open(src):  # keep the last successful record per instance (file is append-only across reruns)
    r = json.loads(l)
    if r["annotation"] or r["instance_id"] not in recs:
        recs[r["instance_id"]] = r
recs = list(recs.values())
print("instances with items:", sum(bool(r["annotation"]) for r in recs), "of", len(recs),
      "| with quote warnings:", sum(bool(r["annotation"] and r["validation_errors"]) for r in recs))
rows = [{"instance_id": r["instance_id"], "item_id": k + 1, **it} for r in recs if r["annotation"]
        for k, it in enumerate(r["annotation"]["items"])]
d = pd.DataFrame(rows)
d.to_csv(ROOT / "outputs" / (src.stem + "_items.csv"), index=False)
n_inst = d.instance_id.nunique()
per = d.groupby("instance_id").size()
print(f"instances {n_inst}, items {len(d)}, per instance mean {per.mean():.1f} median {per.median()} range {per.min()}-{per.max()}")
t = pd.DataFrame({
    "items": d.knowledge_type.value_counts(),
    "instances_with": d.groupby("knowledge_type").instance_id.nunique(),
    "from_full": d[d.source == "full_statement"].knowledge_type.value_counts(),
    "from_hints": d[d.source == "hints"].knowledge_type.value_counts(),
}).reindex(ORDER).fillna(0).astype(int)
t["instances_with_%"] = (100 * t.instances_with / n_inst).round(0).astype(int)
print(t)
print("\nsource totals:", d.source.value_counts().to_dict())
combo = d.groupby("instance_id").knowledge_type.apply(lambda s: "".join("x" if k in set(s) else "." for k in ORDER))
if n_inst > 40:
    sys.exit(0)
print("\nper-instance type presence (" + " ".join(k[:4] for k in ORDER) + "):")
for i, c in combo.items():
    print(f"  {i[:32]:32} {'    '.join(c)}")
