import json
from pathlib import Path

import pandas as pd
import pytest

from src.data_access import DataPaths, DataSourceError, build_decision_timeline, scan_collab_logs, validate_sources


def _write_required_tree(root: Path) -> DataPaths:
    paths = DataPaths.from_root(root)
    paths.swe.mkdir(parents=True)
    paths.collab_leaderboard.mkdir(parents=True)
    paths.collab_logs.mkdir(parents=True)
    for name in ("sessions.parquet", "conversations.parquet", "session_logs.parquet", "repositories.parquet"):
        pd.DataFrame({"x": [1]}).to_parquet(paths.swe / name)
    for name in ("participants.json", "sessions.json", "tasks.json", "scores.json", "ratings.json"):
        (paths.collab_leaderboard / name).write_text("{}" if name == "ratings.json" else "[]")
    return paths


def test_validate_sources_does_not_require_commits(tmp_path):
    validate_sources(_write_required_tree(tmp_path))


def test_validate_sources_lists_required_missing_files(tmp_path):
    with pytest.raises(DataSourceError, match="conversations.parquet"):
        validate_sources(DataPaths.from_root(tmp_path))


def test_scan_collab_logs_distinguishes_missing_sentinel(tmp_path):
    paths = _write_required_tree(tmp_path)
    valid = paths.collab_logs / "valid"
    missing = paths.collab_logs / "missing"
    valid.mkdir(); missing.mkdir()
    (valid / "extracted_log.jsonl").write_text(json.dumps({"role": "user", "type": "message", "content": "hi"}) + "\n")
    (missing / "extracted_log.jsonl").write_text(json.dumps({"no_extracted_log_reason": "Wrong log file submission."}) + "\n")

    result = scan_collab_logs(paths).set_index("session_id")
    assert bool(result.loc["valid", "log_available"]) is True
    assert bool(result.loc["missing", "log_available"]) is False
    assert result.loc["missing", "missing_log_reason"] == "Wrong log file submission."



def test_decision_timeline_collapses_agent_work_between_user_turns():
    events = pd.DataFrame([
        {"order": 0, "role": "user", "event_type": "user_prompt", "content": "build it", "tool_name": "", "signal": "non_pushback"},
        {"order": 1, "role": "assistant", "event_type": "assistant_response", "content": "working", "tool_name": "", "signal": ""},
        {"order": 2, "role": "assistant", "event_type": "tool_call", "content": "", "tool_name": "edit", "signal": ""},
        {"order": 3, "role": "assistant", "event_type": "tool_result", "content": "ok", "tool_name": "", "signal": ""},
        {"order": 4, "role": "user", "event_type": "user_prompt", "content": "tests fail", "tool_name": "", "signal": "failure_report"},
        {"order": 5, "role": "assistant", "event_type": "assistant_response", "content": "I will diagnose", "tool_name": "", "signal": ""},
    ])
    timeline = build_decision_timeline(events)
    assert timeline[["human_turn", "agent_response", "tool_events", "signal"]].to_dict("records") == [
        {"human_turn": "build it", "agent_response": "working", "tool_events": 2, "signal": ""},
        {"human_turn": "tests fail", "agent_response": "I will diagnose", "tool_events": 0, "signal": "failure_report"},
    ]
