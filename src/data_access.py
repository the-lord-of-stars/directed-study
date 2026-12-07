from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd


class DataSourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class DataPaths:
    root: Path
    swe: Path
    collab: Path
    collab_logs: Path
    collab_leaderboard: Path

    @classmethod
    def from_root(cls, root: Path) -> "DataPaths":
        root = Path(root).resolve()
        collab = root / "data" / "collabskill"
        return cls(root, root / "data" / "swe-chat", collab,
                   collab / "interaction_logs", collab / "leaderboard_data")


def validate_sources(paths: DataPaths) -> None:
    required = [
        *(paths.swe / name for name in ("sessions.parquet", "conversations.parquet", "session_logs.parquet", "repositories.parquet")),
        *(paths.collab_leaderboard / name for name in ("participants.json", "sessions.json", "tasks.json", "scores.json", "ratings.json")),
        paths.collab_logs,
    ]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise DataSourceError("Required data sources are missing:\n" + "\n".join(missing))


def _json_frame(path: Path) -> pd.DataFrame:
    value = json.loads(path.read_text())
    return pd.json_normalize(value if isinstance(value, list) else [])


def load_swe_sessions(paths: DataPaths) -> pd.DataFrame:
    return duckdb.sql(f"SELECT * FROM read_parquet('{paths.swe / 'sessions.parquet'}')").df()


def load_collab_metadata(paths: DataPaths) -> dict[str, pd.DataFrame]:
    result = {name: _json_frame(paths.collab_leaderboard / f"{name}.json")
              for name in ("participants", "sessions", "tasks", "scores")}
    ratings = json.loads((paths.collab_leaderboard / "ratings.json").read_text())
    result["human_ratings"] = pd.json_normalize(ratings.get("humans", []))
    result["agent_ratings"] = pd.json_normalize(ratings.get("agents", []))
    return result


def scan_collab_logs(paths: DataPaths) -> pd.DataFrame:
    rows = []
    for path in sorted(paths.collab_logs.glob("*/extracted_log.jsonl")):
        records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        session_id = path.parent.name
        if len(records) == 1 and "no_extracted_log_reason" in records[0]:
            rows.append({"session_id": session_id, "log_available": False,
                         "missing_log_reason": records[0]["no_extracted_log_reason"],
                         "event_count": 0, "user_events": 0, "assistant_events": 0, "tool_events": 0})
            continue
        roles = pd.Series([r.get("role", "") for r in records])
        rows.append({"session_id": session_id, "log_available": True, "missing_log_reason": None,
                     "event_count": len(records), "user_events": int((roles == "user").sum()),
                     "assistant_events": int((roles == "assistant").sum()),
                     "tool_events": int((roles == "tool").sum())})
    return pd.DataFrame(rows)


def _bands(series: pd.Series) -> pd.Series:
    ranked = series.rank(method="first")
    try:
        return pd.qcut(ranked, 3, labels=["Short", "Medium", "Long"])
    except ValueError:
        return pd.Series("Medium", index=series.index)


def build_swe_summary(paths: DataPaths) -> pd.DataFrame:
    sessions = paths.swe / "sessions.parquet"
    conv = paths.swe / "conversations.parquet"
    repos = paths.swe / "repositories.parquet"
    query = f"""
    WITH events AS (
      SELECT session_id,
        count(*) AS event_count,
        count(*) FILTER (WHERE role='user' AND is_conversational) AS user_events,
        count(*) FILTER (WHERE role='assistant' AND is_conversational) AS assistant_events,
        count(*) FILTER (WHERE turn_type IN ('tool_call','tool_result') OR tool_name IS NOT NULL) AS tool_events,
        count(*) FILTER (WHERE prompt_pushback IN ('correction', 'failure_report', 'rejection', 'takeover', 'pushback')) AS pushback_events,
        count(*) FILTER (WHERE turn_type='user_prompt' AND content IS NOT NULL AND content NOT LIKE 'This session is being continued%' AND content NOT LIKE '[Request interrupted%') AS real_user_prompts,
        count(*) FILTER (WHERE role='assistant' AND turn_type='assistant_response') AS assistant_responses
      FROM read_parquet('{conv}') GROUP BY session_id
    )
    SELECT 'SWE-chat' AS dataset, s.session_id, s.user_id, s.agent,
      coalesce(s.repo_id, 'Unavailable') AS context,
      coalesce(e.event_count, 0) AS event_count, coalesce(e.user_events, 0) AS user_events,
      coalesce(e.assistant_events, 0) AS assistant_events, coalesce(e.tool_events, 0) AS tool_events,
      e.pushback_events > 0 AS pushback_present, cast(s.session_success AS VARCHAR) AS outcome,
      coalesce(e.real_user_prompts, 0) AS real_user_prompts, coalesce(e.assistant_responses, 0) AS assistant_responses,
      true AS log_available, s.repo_id, r.repo_type_domain, s.prompt_count, s.turn_count,
      s.tool_call_count, s.unique_tools_count, s.user_persona, s.session_success
    FROM read_parquet('{sessions}') s
    LEFT JOIN events e USING (session_id)
    LEFT JOIN read_parquet('{repos}') r USING (repo_id)
    """
    df = duckdb.sql(query).df()
    df["interaction_band"] = _bands(df["event_count"])
    return df


def build_collab_summary(paths: DataPaths) -> pd.DataFrame:
    meta = load_collab_metadata(paths)
    logs = scan_collab_logs(paths)
    sessions = meta["sessions"].copy()
    tasks = meta["tasks"].copy()
    participants = meta["participants"].copy()
    scores = meta["scores"].copy()
    if "_id" in tasks and "task_id" not in tasks:
        tasks["task_id"] = tasks["_id"]
    task_cols = [c for c in ["task_id", "dataset", "prompt", "name"] if c in tasks]
    sessions = sessions.merge(tasks[task_cols], on="task_id", how="left", suffixes=("", "_task")) if task_cols else sessions
    if "user_id" in participants:
        demographic_cols = [c for c in participants if c == "user_id" or c.startswith("demographics.")]
        sessions = sessions.merge(participants[demographic_cols], on="user_id", how="left")
    sessions = sessions.merge(logs, on="session_id", how="left")
    score_key = "autograde_score_id"
    if score_key in sessions and "_id" in scores:
        sessions = sessions.merge(scores[["_id", "overall_score"]], left_on=score_key, right_on="_id", how="left")
    result = pd.DataFrame({
        "dataset": "CollabSkill", "session_id": sessions["session_id"], "user_id": sessions.get("user_id"),
        "agent": sessions.get("agent_id", "Unavailable"),
        "context": sessions.get("dataset", sessions.get("task_id", "Unavailable")),
        "event_count": sessions.get("event_count", 0), "user_events": sessions.get("user_events", 0),
        "assistant_events": sessions.get("assistant_events", 0), "tool_events": sessions.get("tool_events", 0),
        "pushback_present": pd.NA, "outcome": sessions.get("overall_score", sessions.get("autograde_overall_score")),
        "log_available": sessions.get("log_available", False), "task_id": sessions.get("task_id"),
        "time_elapsed_seconds": sessions.get("time_elapsed_seconds"),
    })
    result["interaction_band"] = _bands(result["event_count"].fillna(0))
    return result


def load_swe_events(paths: DataPaths, session_id: str) -> pd.DataFrame:
    path = paths.swe / "conversations.parquet"
    con = duckdb.connect()
    return con.execute(f"""SELECT turn_number AS "order", role, turn_type AS event_type, content,
      coalesce(tool_name, '') AS tool_name, coalesce(prompt_pushback, '') AS signal
      FROM read_parquet('{path}') WHERE session_id = ? ORDER BY turn_number""", [session_id]).df()


def load_collab_events(paths: DataPaths, session_id: str) -> pd.DataFrame:
    path = paths.collab_logs / session_id / "extracted_log.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if len(records) == 1 and "no_extracted_log_reason" in records[0]:
        return pd.DataFrame(columns=["order", "role", "event_type", "content", "tool_name", "signal"])
    return pd.DataFrame({"order": [r.get("turn_id", i) for i, r in enumerate(records)],
                         "role": [r.get("role", "") for r in records],
                         "event_type": [r.get("type", "") for r in records],
                         "content": [r.get("content", "") for r in records],
                         "tool_name": [r.get("tool_name", "") for r in records], "signal": ""})



def build_decision_timeline(events: pd.DataFrame) -> pd.DataFrame:
    columns = ["turn", "human_turn", "agent_response", "tool_events", "signal"]
    if events.empty:
        return pd.DataFrame(columns=columns)
    ordered = events.sort_values("order").reset_index(drop=True)
    text = ordered["content"].fillna("").astype(str)
    real_user = (ordered["role"].eq("user") & ordered["event_type"].eq("user_prompt")
                 & text.str.strip().ne("")
                 & ~text.str.startswith("This session is being continued")
                 & ~text.str.startswith("Operation stopped by hook")
                 & ~text.str.startswith("[Request interrupted"))
    positions = ordered.index[real_user].tolist()
    rows = []
    for number, pos in enumerate(positions):
        stop = positions[number + 1] if number + 1 < len(positions) else len(ordered)
        chunk = ordered.iloc[pos + 1:stop]
        responses = chunk[(chunk["role"] == "assistant") & (chunk["event_type"] == "assistant_response") & chunk["content"].fillna("").astype(str).str.strip().ne("")]
        response = str(responses.iloc[-1]["content"]) if len(responses) else ""
        tool_mask = chunk["event_type"].isin(["tool_call", "tool_result"]) | chunk["tool_name"].fillna("").astype(str).str.strip().ne("")
        signal = str(ordered.loc[pos, "signal"] or "")
        if signal in ("non_pushback", "nan", "None"):
            signal = ""
        rows.append({"turn": ordered.loc[pos, "order"], "human_turn": text.loc[pos],
                     "agent_response": response, "tool_events": int(tool_mask.sum()), "signal": signal})
    return pd.DataFrame(rows, columns=columns)
