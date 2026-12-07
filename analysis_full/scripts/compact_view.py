"""Deterministic compact_annotation_view builder.

The full normalized_sessions/*.json representation (source-code bodies,
diffs, repeated tool output, up to 4000 chars per conversational turn) is
far too verbose to hand to an LLM for phase/autonomy annotation -- the
24-session pilot used a compact decision timeline, not raw transcripts, and
ran cheaply because of it. This module rebuilds that idea as a reusable,
deterministic (no LLM involved) compaction pass over the ALREADY-normalized
session (normalize_session.py's output), not a re-read of raw conversations.

Preserved:
  - session_id, user_id, repo_id, chronological turn ids
  - human prompts, verbatim up to a cap (rarely hit -- prompts are short)
  - concise assistant endpoint responses (capped, not summarized)
  - explicit intervention signals (question/correction/rejection/approval/
    takeover), detected via prompt_pushback/prompt_intent already present in
    the normalized data plus a small deterministic keyword scan
  - test/CI/failure/commit/push/PR/review tool events as structured
    {"turn", "event", "tool", "summary"} records
  - short, capped evidence excerpts, with every truncation recorded

Aggressively compressed/dropped: everything else (research-only reads,
repeated tool arguments, long log bodies beyond the cap).

This is deterministic string processing only -- no model call, so it is
fully reproducible and auditable against the untouched normalized session
via the preserved turn ids.

Usage:
    python analysis_full/scripts/compact_view.py --session-id <id>
    python analysis_full/scripts/compact_view.py --all --limit 24
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
NORM_DIR = AF / "normalized_sessions"
OUT_DIR = AF / "compact_views"
OUT_DIR.mkdir(exist_ok=True)

HUMAN_CAP = 1500
ASSISTANT_CAP = 400
TOOL_EVIDENCE_CAP = 150

FAIL_PATTERN = re.compile(r"\b(fail(ed|ure)?|error|exception|traceback|not found|denied)\b", re.IGNORECASE)
TEST_TOOL_PATTERN = re.compile(r"\b(pytest|jest|go test|cargo test|npm test|unittest|rspec|mocha|vitest)\b", re.IGNORECASE)
COMMIT_PATTERN = re.compile(r"\bgit commit\b", re.IGNORECASE)
PUSH_PATTERN = re.compile(r"\bgit push\b", re.IGNORECASE)
PR_PATTERN = re.compile(r"\b(pull request|pr created|gh pr create)\b", re.IGNORECASE)
CI_PATTERN = re.compile(r"\b(ci|github actions|workflow run|pipeline)\b", re.IGNORECASE)
REVIEW_PATTERN = re.compile(r"\b(review comment|pr comment|codecov|greptile|reviewer)\b", re.IGNORECASE)

# these mirror the dataset's own prompt_pushback taxonomy plus a light
# keyword net for approvals/takeovers, which the dataset doesn't pre-label
INTERVENTION_KEYWORDS = {
    "approval": re.compile(r"\b(commit push|please proceed|go ahead|looks good|lgtm|approved?|yes proceed|ship it)\b", re.IGNORECASE),
    "takeover": re.compile(r"\b(i('ll| will) (do|handle|fix) (it|this)|let me|i'm going to)\b", re.IGNORECASE),
    "rejection": re.compile(r"\b(no,? |don't|revert|undo|that's wrong|incorrect)\b", re.IGNORECASE),
    "question": re.compile(r"\?\s*$"),
}


def _cap(text: str, cap: int) -> tuple[str, bool, int]:
    text = text or ""
    if len(text) <= cap:
        return text, False, len(text)
    return text[:cap] + f"...[truncated, {len(text) - cap} more chars]", True, len(text)


def _classify_tool_event(detail: dict) -> tuple[str, str]:
    """Returns (event_label, summary) from a compressed_tool_run/tool_event detail dict."""
    tool = detail.get("tool_name") or (detail.get("tools_used") or [None])[0] if "tools_used" in detail else detail.get("tool_name")
    evidence = detail.get("evidence") or " ".join(detail.get("last_evidence", []) or [])
    command = detail.get("command") or ""
    haystack = f"{command} {evidence}"

    if COMMIT_PATTERN.search(haystack):
        label = "git_commit"
    elif PUSH_PATTERN.search(haystack):
        label = "git_push"
    elif PR_PATTERN.search(haystack):
        label = "pr_action"
    elif TEST_TOOL_PATTERN.search(haystack) or (tool and "test" in str(tool).lower()):
        label = "tests_failed" if FAIL_PATTERN.search(evidence) else "tests_run"
    elif CI_PATTERN.search(haystack):
        label = "ci_event"
    elif REVIEW_PATTERN.search(haystack):
        label = "review_event"
    elif FAIL_PATTERN.search(evidence):
        label = "tool_failure"
    elif tool in ("Write", "Edit", "NotebookEdit", "write_file", "edit_file"):
        label = "file_modified"
    elif tool in ("Read", "Grep", "Glob", "read_file", "grep", "glob", "list_directory"):
        label = "research_read"
    else:
        label = "tool_action"

    summary_source = evidence or command or ""
    summary, _, _ = _cap(summary_source, TOOL_EVIDENCE_CAP)
    return label, summary


def build_compact_view(session_id: str) -> dict:
    normalized = json.loads((NORM_DIR / f"{session_id}.json").read_text())
    compact_turns = []
    truncation_count = 0
    human_count = 0
    intervention_count = 0
    tool_summarized_count = 0
    research_reads_dropped = 0

    for t in normalized["turns"]:
        if not t.get("keep_for_analysis"):
            continue

        if t["type"] == "user_prompt":
            text, truncated, orig_len = _cap(t.get("cleaned_text", ""), HUMAN_CAP)
            truncation_count += truncated
            human_count += 1
            interventions = []
            if t.get("prompt_pushback"):
                interventions.append(t["prompt_pushback"])
            for label, pattern in INTERVENTION_KEYWORDS.items():
                if pattern.search(t.get("cleaned_text", "")) and label not in interventions:
                    interventions.append(label)
            if interventions:
                intervention_count += 1
            compact_turns.append({
                "turn": t["turn"], "role": "human", "text": text,
                "interventions": interventions or None, "truncated": truncated, "orig_chars": orig_len,
            })

        elif t["type"] == "assistant_response":
            text, truncated, orig_len = _cap(t.get("cleaned_text", ""), ASSISTANT_CAP)
            truncation_count += truncated
            compact_turns.append({
                "turn": t["turn"], "role": "assistant", "text": text,
                "truncated": truncated, "orig_chars": orig_len,
            })

        elif t["type"] in ("tool_event", "compressed_tool_run"):
            detail = t.get("detail") or {}
            label, summary = _classify_tool_event(detail)
            if label == "research_read":
                research_reads_dropped += 1
                continue  # dropped entirely: no annotation value, pure noise
            tool_summarized_count += 1
            entry = {
                "turn": t["turn"], "role": "tool", "event": label,
                "tool": detail.get("tool_name") or (detail.get("tools_used") or [None])[0]
                        if "tools_used" in detail else detail.get("tool_name"),
                "summary": summary,
            }
            if "end_turn" in t:
                entry["end_turn"] = t["end_turn"]
            compact_turns.append(entry)

        # assistant_thinking, excluded rows etc. are already filtered out by keep_for_analysis

    view = {
        "session_id": session_id,
        "user_id": None,  # filled by caller from sessions.parquet when available
        "repo_id": None,
        "turns": compact_turns,
        "stats": {
            "human_messages_retained": human_count,
            "intervention_events_retained": intervention_count,
            "tool_events_summarized": tool_summarized_count,
            "research_reads_dropped": research_reads_dropped,
            "truncation_count": truncation_count,
        },
    }
    return view


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=False)
    g.add_argument("--all", action="store_true")
    g.add_argument("--session-id")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--session-ids-file", help="JSON file with a list of session_ids")
    args = ap.parse_args()
    if not (args.all or args.session_id or args.session_ids_file):
        ap.error("one of --all, --session-id, or --session-ids-file is required")

    if args.session_id:
        ids = [args.session_id]
    elif args.session_ids_file:
        ids = json.loads(Path(args.session_ids_file).read_text())
    else:
        ids = sorted(p.stem for p in NORM_DIR.glob("*.json"))
        if args.limit:
            ids = ids[: args.limit]

    import pandas as pd
    manifest = pd.read_parquet(AF / "manifest.parquet").set_index("session_id")

    for sid in ids:
        view = build_compact_view(sid)
        if sid in manifest.index:
            row = manifest.loc[sid]
            view["user_id"] = None if pd.isna(row.get("user_id")) else row.get("user_id")
            view["repo_id"] = None if pd.isna(row.get("repo_id")) else row.get("repo_id")
        (OUT_DIR / f"{sid}.json").write_text(json.dumps(view, indent=1))
    print(f"Wrote {len(ids)} compact view(s) to {OUT_DIR}")


if __name__ == "__main__":
    main()
