from __future__ import annotations

import hashlib
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class SampleConfig:
    swe_count: int = 24
    collab_count: int = 16
    seed: int = 42


def _stable_tie(seed: int, session_id: str) -> str:
    return hashlib.sha256(f"{seed}:{session_id}".encode()).hexdigest()


def assign_sampling_strata(summary: pd.DataFrame) -> pd.DataFrame:
    df = summary.copy()
    if "interaction_band" not in df:
        df["interaction_band"] = "Medium"
        for _, idx in df.groupby("dataset").groups.items():
            ranked = pd.to_numeric(df.loc[idx, "event_count"], errors="coerce").fillna(0).rank(method="first")
            if len(ranked) >= 3:
                df.loc[idx, "interaction_band"] = pd.qcut(ranked, 3, labels=["Short", "Medium", "Long"]).astype(str)
    for col in ("agent", "context", "interaction_band"):
        df[col] = df[col].astype("string").fillna("Unavailable")
    df["pushback_stratum"] = df["pushback_present"].map({True: "Present", False: "Absent"}).fillna("Unavailable")
    counts = df.groupby(["dataset", "user_id"], dropna=False)["session_id"].transform("count")
    df["user_coverage"] = counts.gt(1).map({True: "Repeated user", False: "Single session"})
    numeric = pd.to_numeric(df["outcome"], errors="coerce")
    df["outcome_band"] = "Unavailable"
    for dataset, idx in df.groupby("dataset").groups.items():
        valid = numeric.loc[idx].dropna()
        if len(valid) >= 3:
            ranked = valid.rank(method="first")
            df.loc[valid.index, "outcome_band"] = pd.qcut(ranked, 3, labels=["Low", "Mid", "High"]).astype(str)
    return df




def filter_interaction_rich(summary: pd.DataFrame, min_user_prompts: int = 3, min_assistant_responses: int = 2) -> pd.DataFrame:
    required = {"real_user_prompts", "assistant_responses", "log_available"}
    missing = required.difference(summary.columns)
    if missing:
        raise ValueError(f"Summary lacks interaction-rich fields: {', '.join(sorted(missing))}")
    return summary[
        summary["log_available"].fillna(False)
        & pd.to_numeric(summary["real_user_prompts"], errors="coerce").fillna(0).ge(min_user_prompts)
        & pd.to_numeric(summary["assistant_responses"], errors="coerce").fillna(0).ge(min_assistant_responses)
    ].copy()

def resolve_uploaded_sample(sessions: pd.DataFrame, uploaded: pd.DataFrame) -> pd.DataFrame:
    required = {"dataset", "session_id"}
    if not required.issubset(uploaded.columns):
        raise ValueError("Uploaded CSV must contain dataset and session_id columns.")
    keys = uploaded[["dataset", "session_id"]].copy()
    keys["dataset"] = keys["dataset"].astype(str)
    keys["session_id"] = keys["session_id"].astype(str)
    keys = keys.drop_duplicates()
    source = sessions.copy()
    source["dataset"] = source["dataset"].astype(str)
    source["session_id"] = source["session_id"].astype(str)
    return keys.merge(source, on=["dataset", "session_id"], how="inner", sort=False)

def select_diverse_sample(summary: pd.DataFrame, config: SampleConfig) -> pd.DataFrame:
    df = assign_sampling_strata(summary)
    df = df[df["log_available"].fillna(False)].copy()
    dimensions = ["agent", "context", "interaction_band", "pushback_stratum", "outcome_band", "user_coverage"]
    selections = []
    for dataset, target in (("SWE-chat", config.swe_count), ("CollabSkill", config.collab_count)):
        pool = df[df["dataset"] == dataset].copy()
        covered = {d: set() for d in dimensions}
        chosen = set()
        for _ in range(min(target, len(pool))):
            candidates = []
            for idx, row in pool[~pool.index.isin(chosen)].iterrows():
                new = [d for d in dimensions if row[d] not in covered[d]]
                candidates.append((len(new), _stable_tie(config.seed, str(row["session_id"])), idx, new))
            _, _, idx, new = sorted(candidates, key=lambda x: (-x[0], x[1]))[0]
            row = pool.loc[idx].copy()
            row["covered_strata"] = ", ".join(f"{d}={row[d]}" for d in new) or "Adds depth within covered strata"
            row["selection_reason"] = f"Adds {len(new)} new coverage dimension(s)" if new else "Adds a deterministic within-stratum example"
            selections.append(row)
            chosen.add(idx)
            for d in dimensions:
                covered[d].add(row[d])
    return pd.DataFrame(selections).reset_index(drop=True)

