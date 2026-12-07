"""Manual v0 labels for the 20-instance pilot: where each information category appears.

V = in the vague issue (agent already has it), F = only in the full problem statement,
H = only in hints_text, - = absent. A category is "needed" when it is F or H.
Labels are a single annotator's first pass (Claude, 2026-10-25) for taxonomy design, not gold.
"""
import csv
from pathlib import Path

CATS = ["REPRO", "OBSERVED", "EXPECTED", "CONDITION", "ENV_VERSION", "EXTERNAL_REF",
        "CODE_POINTER", "ROOT_CAUSE", "FIX_PROPOSAL"]

LABELS = {
    "astropy__astropy-13033":       "- V F F - - H H H",
    "django__django-13670":         "F F F V F V V - -",
    "django__django-14580":         "F V F H F - H H H",
    "django__django-11451":         "- F V V - V V F F",
    "django__django-11163":         "F V V V - F V F F",
    "django__django-16493":         "F V F F - F V F H",
    "django__django-10973":         "- - V - F F V - -",
    "django__django-14608":         "- - V - - F V - -",
    "django__django-13821":         "- - F - F F - - -",
    "django__django-13112":         "F F - F F - H H H",
    "matplotlib__matplotlib-20488": "V F - - F - F H -",
    "mwaskom__seaborn-3069":        "- - F - - F F - F",
    "pallets__flask-5014":          "- - V V - F - - -",
    "psf__requests-1766":           "- - F V - F - - -",
    "pydata__xarray-3095":          "F F - F F - F H -",
    "pylint-dev__pylint-4970":      "- - V V - F - - -",
    "pytest-dev__pytest-7521":      "F F - - F - F H -",
    "scikit-learn__scikit-learn-11310": "F - F V - F F - -",
    "sphinx-doc__sphinx-8056":      "F F F F F F - - -",
    "sphinx-doc__sphinx-9367":      "F V V - - F F - -",
}
# Gold function name (or its class) already readable before asking: in vague (V) or full statement (F).
GOLD_LEAK = {"django__django-11451": "V", "django__django-11163": "V", "matplotlib__matplotlib-20488": "F",
             "mwaskom__seaborn-3069": "F", "django__django-16493": "F", "scikit-learn__scikit-learn-11310": "F",
             "django__django-14580": "H", "django__django-13112": "H", "astropy__astropy-13033": "H"}

if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "outputs" / "needed_sets_sample20_v0.csv"
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["instance_id", *CATS, "needed_categories", "n_needed", "gold_name_visible_in"])
        for iid, s in LABELS.items():
            v = s.split()
            needed = [c for c, x in zip(CATS, v) if x in "FH"]
            w.writerow([iid, *v, "|".join(needed), len(needed), GOLD_LEAK.get(iid, "-")])
    import pandas as pd
    d = pd.read_csv(out)
    print(pd.DataFrame({c: d[c].value_counts() for c in CATS}).fillna(0).astype(int).T[["V", "F", "H", "-"]])
    print("n_needed:", d.n_needed.describe()[["mean", "min", "max"]].to_dict())
    print("gold visible:", d.gold_name_visible_in.value_counts().to_dict())
