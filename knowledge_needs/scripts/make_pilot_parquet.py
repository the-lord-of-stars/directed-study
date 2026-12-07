"""Write a SWE-Func-Loc parquet with only the 20 pilot instances, for a PPP dialog run.

Usage: make_pilot_parquet.py <test_id.parquet> <sample20_ids.csv> <out.parquet> [preference ...]
Default preference: no_preference (one row per instance).
"""
import csv
import sys

import pandas as pd

src, ids_csv, out = sys.argv[1:4]
prefs = sys.argv[4:] or ["no_preference"]
ids = {r["instance_id"] for r in csv.DictReader(open(ids_csv))}
d = pd.read_parquet(src)
iid = d.extra_info.apply(lambda e: e["index"].split("code_func_loc_test-")[-1])
pref = d.data_source.str.split("+").str[1]
sub = d[iid.isin(ids) & pref.isin(prefs)]
sub.to_parquet(out)
print(len(sub), "rows ->", out)
