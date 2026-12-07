"""Build the full-coverage session processing manifest.

Reads every row of sessions.parquet (no sampling) and produces one manifest
row per session with:
  - stable identifiers (session_id, user_id, repo_id)
  - eligibility_stratum (per CLAUDE.md section 5.4)
  - cleaned prompt / response counts under the primary + two sensitivity rules
  - a rough token/length estimate for batching
  - a processing status column, defaulted to "pending" (or "not_annotatable"
    for sessions that fail the eligibility floor)

Idempotent: if manifest.parquet already exists, existing status/annotation
bookkeeping columns are preserved for session_ids already present; only new
session_ids (or, with --rebuild, everyone) get fresh derived columns.

Usage:
    python analysis_full/scripts/build_manifest.py
    python analysis_full/scripts/build_manifest.py --rebuild
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "swe-chat"
OUT_DIR = ROOT / "analysis_full"
MANIFEST_PATH = OUT_DIR / "manifest.parquet"
MANIFEST_CSV_PATH = OUT_DIR / "manifest.csv"

STATUS_COLS = [
    "status", "annotation_version", "prompt_version", "model_name",
    "run_timestamp", "retry_count", "last_error", "annotation_context_method",
]


def _real_prompt_filter() -> str:
    # A "cleaned human prompt": conversational user_prompt turn, non-empty,
    # not a continuation banner, not an interruption artifact, not a queued
    # duplicate. Mirrors src/data_access.py build_decision_timeline logic.
    return (
        "turn_type = 'user_prompt' AND is_conversational AND content IS NOT NULL "
        "AND trim(content) != '' "
        "AND content NOT LIKE 'This session is being continued%' "
        "AND content NOT LIKE '[Request interrupted%' "
        "AND content NOT LIKE 'Operation stopped by hook%'"
    )


def compute_session_stats() -> pd.DataFrame:
    conv = DATA / "conversations.parquet"
    sessions = DATA / "sessions.parquet"
    prompt_filter = _real_prompt_filter()
    query = f"""
    WITH stats AS (
      SELECT
        session_id,
        count(*) AS total_turns,
        count(*) FILTER (WHERE {prompt_filter}) AS cleaned_human_prompts,
        count(*) FILTER (WHERE role = 'assistant' AND turn_type = 'assistant_response'
                          AND content IS NOT NULL AND trim(content) != '') AS assistant_responses,
        count(*) FILTER (WHERE turn_type IN ('tool_use', 'tool_result')) AS tool_events,
        sum(coalesce(char_count, length(content), 0)) AS total_chars,
        sum(coalesce(char_count, length(content), 0)) FILTER (
            WHERE turn_type IN ('user_prompt', 'assistant_response', 'assistant_thinking')
        ) AS conversational_chars,
        max(timestamp) - min(timestamp) AS span
      FROM read_parquet('{conv}')
      GROUP BY session_id
    )
    SELECT s.session_id, s.user_id, s.repo_id, s.agent, s.strategy,
           s.created_at, s.turn_count, s.prompt_count, s.duration_seconds,
           s.tool_call_count, s.input_tokens, s.output_tokens,
           s.content_hash, s.transcript_path,
           coalesce(st.total_turns, 0) AS total_turns,
           coalesce(st.cleaned_human_prompts, 0) AS cleaned_human_prompts,
           coalesce(st.assistant_responses, 0) AS assistant_responses,
           coalesce(st.tool_events, 0) AS tool_events,
           coalesce(st.total_chars, 0) AS total_chars,
           coalesce(st.conversational_chars, 0) AS conversational_chars
    FROM read_parquet('{sessions}') s
    LEFT JOIN stats st USING (session_id)
    """
    return duckdb.sql(query).df()


def assign_eligibility(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    def stratum(row) -> str:
        if row["total_turns"] == 0 or (pd.isna(row["total_turns"])):
            return "empty_or_corrupt"
        if row["cleaned_human_prompts"] == 0 and row["assistant_responses"] == 0:
            return "empty_or_corrupt"
        if row["cleaned_human_prompts"] <= 1 or row["assistant_responses"] == 0:
            return "single_turn_or_no_agent_response"
        # interaction-rich threshold mirrors the pilot's cross-session eligibility rule
        if row["cleaned_human_prompts"] >= 3 and row["assistant_responses"] >= 2:
            if row["cleaned_human_prompts"] >= 8 or row["tool_events"] >= 40:
                return "interaction_rich"
            return "multi_turn_valid"
        return "short_valid"

    df["eligibility_stratum"] = df.apply(stratum, axis=1)

    # Sensitivity-rule flags for cross-session (section 5.4): primary >=3 prompts
    # & >=2 responses; sensitivity A >=2 prompts; sensitivity B >=4 prompts.
    df["eligible_primary"] = (df["cleaned_human_prompts"] >= 3) & (df["assistant_responses"] >= 2)
    df["eligible_sensitivity_min2"] = (df["cleaned_human_prompts"] >= 2) & (df["assistant_responses"] >= 1)
    df["eligible_sensitivity_min4"] = (df["cleaned_human_prompts"] >= 4) & (df["assistant_responses"] >= 2)

    # Phase annotation only requires >=1 meaningful turn pair (section 5.4).
    df["annotatable_for_phases"] = df["eligibility_stratum"] != "empty_or_corrupt"
    df["not_annotatable_reason"] = None
    df.loc[df["eligibility_stratum"] == "empty_or_corrupt", "not_annotatable_reason"] = "no_substantive_turns"
    return df


def estimate_tokens(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    # rough heuristic: ~4 chars/token for conversational text; tool trace
    # compression is applied later at normalization time so this is an
    # upper-bound pre-compression estimate used only for batching decisions.
    df["est_raw_tokens"] = (df["conversational_chars"].fillna(0) / 4).round().astype("int64")
    df["length_band"] = pd.cut(
        df["est_raw_tokens"],
        bins=[-1, 500, 3000, 15000, 60000, float("inf")],
        labels=["tiny", "short", "medium", "long", "very_long"],
    )
    df["needs_chunking"] = df["est_raw_tokens"] > 60000
    return df


def fingerprint(row) -> str:
    basis = f"{row['session_id']}|{row.get('content_hash', '')}|{row['total_turns']}|{row['cleaned_human_prompts']}"
    return hashlib.sha256(basis.encode()).hexdigest()[:16]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="Recompute derived columns for all sessions, discarding cached status.")
    args = ap.parse_args()

    stats = compute_session_stats()
    stats = assign_eligibility(stats)
    stats = estimate_tokens(stats)
    stats["source_fingerprint"] = stats.apply(fingerprint, axis=1)

    if MANIFEST_PATH.exists() and not args.rebuild:
        existing = pd.read_parquet(MANIFEST_PATH)
        keep_cols = ["session_id"] + [c for c in STATUS_COLS if c in existing.columns]
        merged = stats.merge(existing[keep_cols], on="session_id", how="left")
    else:
        merged = stats

    if "status" not in merged.columns or args.rebuild:
        merged["status"] = None
    merged["status"] = merged["status"].fillna(
        merged["annotatable_for_phases"].map(lambda ok: "pending" if ok else "not_annotatable")
    )
    for col in ["annotation_version", "prompt_version", "model_name", "run_timestamp", "last_error", "annotation_context_method"]:
        if col not in merged.columns:
            merged[col] = None
    if "retry_count" not in merged.columns:
        merged["retry_count"] = 0
    merged["retry_count"] = merged["retry_count"].fillna(0).astype(int)

    OUT_DIR.mkdir(exist_ok=True)
    merged.to_parquet(MANIFEST_PATH, index=False)
    merged.to_csv(MANIFEST_CSV_PATH, index=False)

    total = len(merged)
    print(f"Total sessions in sessions.parquet: {total}")
    print("\nEligibility stratum counts:")
    print(merged["eligibility_stratum"].value_counts().to_string())
    print("\nProcessing status counts:")
    print(merged["status"].value_counts().to_string())
    print("\nLength band counts (pre tool-compression estimate):")
    print(merged["length_band"].value_counts().to_string())
    print(f"\nSessions needing hierarchical chunking (>60k est tokens): {int(merged['needs_chunking'].sum())}")
    print(f"\nWrote {MANIFEST_PATH} and {MANIFEST_CSV_PATH}")


if __name__ == "__main__":
    main()
