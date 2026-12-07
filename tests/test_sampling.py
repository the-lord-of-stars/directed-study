import pandas as pd

from src.sampling import SampleConfig, filter_interaction_rich, resolve_uploaded_sample, select_diverse_sample


def _summary():
    rows = []
    for dataset, count in (("SWE-chat", 8), ("CollabSkill", 6)):
        for i in range(count):
            rows.append({
                "dataset": dataset, "session_id": f"{dataset}-{i}",
                "user_id": f"u{i % 3}", "agent": ["Codex", "Claude", "Gemini"][i % 3],
                "context": f"domain-{i % 2}", "event_count": i + 2,
                "user_events": i % 4 + 1, "assistant_events": i + 1, "tool_events": i,
                "pushback_present": i % 2 == 0, "outcome": float(i % 5), "log_available": True,
            })
    return pd.DataFrame(rows)


def test_sample_is_deterministic():
    cfg = SampleConfig(swe_count=4, collab_count=3, seed=42)
    first = select_diverse_sample(_summary(), cfg)["session_id"].tolist()
    second = select_diverse_sample(_summary(), cfg)["session_id"].tolist()
    assert first == second


def test_sample_respects_dataset_targets():
    result = select_diverse_sample(_summary(), SampleConfig(4, 3, 42))
    assert result.groupby("dataset").size().to_dict() == {"CollabSkill": 3, "SWE-chat": 4}
    assert result["selection_reason"].str.len().gt(0).all()



def test_uploaded_sample_resolves_only_known_sessions():
    sessions = _summary()
    uploaded = pd.DataFrame({
        "dataset": ["SWE-chat", "SWE-chat", "CollabSkill"],
        "session_id": ["SWE-chat-1", "missing", "CollabSkill-2"],
    })
    result = resolve_uploaded_sample(sessions, uploaded)
    assert result[["dataset", "session_id"]].to_dict("records") == [
        {"dataset": "SWE-chat", "session_id": "SWE-chat-1"},
        {"dataset": "CollabSkill", "session_id": "CollabSkill-2"},
    ]


def test_uploaded_sample_requires_identifiers():
    with __import__("pytest").raises(ValueError, match="dataset.*session_id"):
        resolve_uploaded_sample(_summary(), pd.DataFrame({"session_id": ["x"]}))


def test_interaction_rich_filter_requires_real_back_and_forth():
    summary = _summary()
    summary["real_user_prompts"] = [3 if i % 2 == 0 else 1 for i in range(len(summary))]
    summary["assistant_responses"] = 2
    result = filter_interaction_rich(summary)
    assert len(result) == 7
    assert result.real_user_prompts.ge(3).all()
    assert result.assistant_responses.ge(2).all()
