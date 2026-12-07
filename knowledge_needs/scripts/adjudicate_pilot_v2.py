"""Claude's adjudication of human-v0 vs LLM-v2 disagreements on the 20-instance pilot.

Judged against the full statement/hints and the v2 rules (precision rule; EXPECTED vs FIX_PROPOSAL).
verdict: llm = v2 label right, human = manual label right, both = defensible either way, neither.
This is a second look by the same annotator who made the v0 labels, not independent gold.
"""
import pandas as pd
from pathlib import Path

V = {  # (instance prefix, category): (verdict, note)
    ("astropy__astropy-13033", "REPRO"): ("llm", "repro code is in full text; v0 label used truncated text"),
    ("astropy__astropy-13033", "ENV_VERSION"): ("llm", "astropy 5.0.3 in full text"),
    ("django__django-13670", "CONDITION"): ("llm", "precise condition only in full"),
    ("django__django-13670", "CODE_POINTER"): ("llm", "vague names the gold function only; gold excluded from CODE_POINTER"),
    ("django__django-14580", "CODE_POINTER"): ("llm", "reporter names django.db.migrations.writer"),
    ("django__django-11451", "REPRO"): ("neither", "assertNumQueries mention is context, not a repro"),
    ("django__django-11451", "CONDITION"): ("llm", "precision rule"),
    ("django__django-11451", "EXTERNAL_REF"): ("llm", "#20760 is in full only"),
    ("django__django-11451", "CODE_POINTER"): ("llm", "exact line only in full"),
    ("django__django-11163", "REPRO"): ("human", "call model_to_dict(instance, fields=[]) is in full; V+partial violates rule"),
    ("django__django-11163", "CODE_POINTER"): ("llm", "exact line only in full"),
    ("django__django-16493", "OBSERVED"): ("llm", "precision rule"),
    ("django__django-16493", "CODE_POINTER"): ("llm", "deconstruct logic described only in full"),
    ("django__django-10973", "EXTERNAL_REF"): ("human", "python 3.5 subprocess.run note"),
    ("django__django-10973", "CODE_POINTER"): ("neither", "module path django.db.backends.postgres.client is in full -> F"),
    ("django__django-10973", "FIX_PROPOSAL"): ("both", "vague names the mechanism; V+partial violates rule"),
    ("django__django-14608", "CONDITION"): ("human", "analogy to forms is EXTERNAL_REF, not condition"),
    ("django__django-14608", "CODE_POINTER"): ("llm", "FormSets is public API"),
    ("django__django-14608", "FIX_PROPOSAL"): ("human", "restates the feature; EXPECTED per v2 rule"),
    ("django__django-13821", "CONDITION"): ("both", "version threshold"),
    ("django__django-13821", "ROOT_CAUSE"): ("both", "rationale, not a bug cause"),
    ("django__django-13112", "EXPECTED"): ("human", "a crash description is not expected behaviour"),
    ("matplotlib__matplotlib-20488", "OBSERVED"): ("human", "traceback in full is the precise version"),
    ("matplotlib__matplotlib-20488", "CONDITION"): ("both", "CI-only failure"),
    ("matplotlib__matplotlib-20488", "ENV_VERSION"): ("llm", "numpy version is in hints"),
    ("matplotlib__matplotlib-20488", "EXTERNAL_REF"): ("llm", "#18458 in full"),
    ("matplotlib__matplotlib-20488", "ROOT_CAUSE"): ("both", "speculative numpy change"),
    ("mwaskom__seaborn-3069", "OBSERVED"): ("both", "describes current behaviour"),
    ("mwaskom__seaborn-3069", "CONDITION"): ("both", "inferred nominal scales"),
    ("pallets__flask-5014", "OBSERVED"): ("both", "'things do not work'"),
    ("pallets__flask-5014", "FIX_PROPOSAL"): ("human", "ValueError is the desired behaviour -> EXPECTED"),
    ("psf__requests-1766", "REPRO"): ("llm", "curl command shows behaviour"),
    ("psf__requests-1766", "OBSERVED"): ("both", "server sensitivity"),
    ("psf__requests-1766", "CONDITION"): ("llm", "only some servers"),
    ("psf__requests-1766", "ROOT_CAUSE"): ("human", "RFC quote is EXTERNAL_REF/EXPECTED"),
    ("pydata__xarray-3095", "EXPECTED"): ("both", "implied: keep dtype"),
    ("pydata__xarray-3095", "EXTERNAL_REF"): ("llm", "commit link in hints"),
    ("pydata__xarray-3095", "ROOT_CAUSE"): ("llm", "hint gives the introducing commit, not an explanation"),
    ("pylint-dev__pylint-4970", "REPRO"): ("llm", "vague states the trigger"),
    ("pylint-dev__pylint-4970", "OBSERVED"): ("llm", "vague states the symptom"),
    ("pytest-dev__pytest-7521", "EXPECTED"): ("llm", "reproducer asserts expected \\r"),
    ("pytest-dev__pytest-7521", "CONDITION"): ("llm", "capfd.readouterr specifically"),
    ("pytest-dev__pytest-7521", "EXTERNAL_REF"): ("both", "bisect commit is ENV_VERSION more than ref"),
    ("pytest-dev__pytest-7521", "CODE_POINTER"): ("llm", "commit title is in hints"),
    ("scikit-learn__scikit-learn-11310", "OBSERVED"): ("human", "print lines are REPRO, not observed output"),
    ("sphinx-doc__sphinx-8056", "CODE_POINTER"): ("llm", "napoleon extension named in full"),
    ("sphinx-doc__sphinx-9367", "CONDITION"): ("llm", "vague states the 1-element case"),
}

if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    d = pd.DataFrame([{"instance_id": k[0], "category": k[1], "verdict": v[0], "note": v[1]} for k, v in V.items()])
    d.to_csv(ROOT / "outputs" / "pilot_adjudication_v2.csv", index=False)
    vc = d.verdict.value_counts()
    print(vc.to_dict())
    n_cells, n_agree = 180, 180 - len(d)
    ok = n_agree + vc.get("llm", 0) + vc.get("both", 0)
    print(f"v2 acceptable on {ok}/{n_cells} = {ok/n_cells:.1%} (agree with v0, or adjudicated llm/both)")
    hum = n_agree + vc.get("human", 0) + vc.get("both", 0)
    print(f"v0 manual acceptable on {hum}/{n_cells} = {hum/n_cells:.1%}")
