"""Normalize one SWE-chat session into a compact, evidence-preserving JSON
representation suitable for annotation (CLAUDE.md sections 5.2-5.5).

For each raw conversational/tool turn, classifies content_origin and
keep_for_analysis, and compresses repetitive tool_use/tool_result traces into
short structured summaries (tool name, target file/command, outcome,
truncated evidence snippet) rather than sending full payloads.

Idempotent / resumable: writes analysis_full/normalized_sessions/{id}.json
and skips a session if that file already exists and --force is not passed.

Usage:
    python analysis_full/scripts/normalize_session.py --all
    python analysis_full/scripts/normalize_session.py --session-id <id>
    python analysis_full/scripts/normalize_session.py --limit 50
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "swe-chat"
OUT_DIR = ROOT / "analysis_full" / "normalized_sessions"
MANIFEST_PATH = ROOT / "analysis_full" / "manifest.parquet"

CONTINUATION_PREFIXES = (
    "This session is being continued",
    "[Request interrupted",
    "Operation stopped by hook",
)

MAX_TOOL_SNIPPET = 400
MAX_THINKING_SNIPPET = 600
MAX_TEXT_CHARS = 4000  # per conversational turn, before truncation marker


def classify_turn(row: pd.Series) -> tuple[bool, str, str]:
    """Return (keep_for_analysis, content_origin, exclusion_reason)."""
    content = (_clean_str(row["content"]) or "").strip()
    turn_type = row["turn_type"]
    role = row["role"]

    if turn_type == "user_prompt":
        if not content:
            return False, "system", "empty_content"
        if any(content.startswith(p) for p in CONTINUATION_PREFIXES):
            return False, "generated_workflow_artifact", "continuation_or_interrupt_artifact"
        if row.get("queue_op_subtype") in ("user_prompt_enqueued", "user_prompt_discarded"):
            return False, "generated_workflow_artifact", "queued_not_delivered"
        return True, "human_authored", ""
    if turn_type == "system_injected":
        return False, "generated_workflow_artifact", "system_injected_message"
    if turn_type == "assistant_response":
        if not content:
            return False, "assistant", "empty_content"
        return True, "assistant", ""
    if turn_type == "assistant_thinking":
        return bool(content), "assistant", "" if content else "empty_content"
    if turn_type in ("tool_use", "tool_result"):
        return True, "tool", ""
    if turn_type == "summary":
        return False, "generated_workflow_artifact", "session_summary_entry"
    if turn_type in ("system_event", "file_snapshot", "progress"):
        return False, "system", "system_or_hook_metadata"
    if turn_type == "queue_operation":
        if row.get("queue_op_subtype") == "task_notification":
            return True, "tool", ""
        return False, "generated_workflow_artifact", "queue_operation_metadata"
    return False, "unknown", "unclassified_turn_type"


def _clean_str(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    value = str(value).strip()
    return value or None


def compress_tool_row(row: pd.Series) -> dict:
    content = (_clean_str(row["content"]) or "")
    snippet = content[:MAX_TOOL_SNIPPET]
    if len(content) > MAX_TOOL_SNIPPET:
        snippet += f"...[+{len(content) - MAX_TOOL_SNIPPET} chars truncated]"
    return {
        "turn": int(row["turn_number"]),
        "kind": row["turn_type"],
        "tool_name": _clean_str(row.get("tool_name")),
        "file_path": _clean_str(row.get("file_path")),
        "command": _clean_str(row.get("command")),
        "category": _clean_str(row.get("category")),
        "evidence": snippet,
    }


def load_session_turns(session_id: str) -> pd.DataFrame:
    conv = DATA / "conversations.parquet"
    return duckdb.sql(
        f"""SELECT turn_number, conversation_turn_number, role, turn_type,
                   content, model, tool_name, file_path, command, category,
                   queue_op_subtype, prompt_intent, prompt_pushback,
                   char_count, timestamp
            FROM read_parquet('{conv}') WHERE session_id = '{session_id}'
            ORDER BY turn_number"""
    ).df()


def normalize_one(session_id: str) -> dict:
    turns = load_session_turns(session_id)
    cleaned_turns = []
    compressed_tool_run: list[dict] = []

    def flush_tool_run():
        nonlocal compressed_tool_run
        if not compressed_tool_run:
            return
        if len(compressed_tool_run) <= 3:
            for t in compressed_tool_run:
                cleaned_turns.append({"turn": t["turn"], "keep_for_analysis": True,
                                       "content_origin": "tool", "exclusion_reason": "",
                                       "type": "tool_event", "detail": t})
        else:
            tool_names = [t["tool_name"] for t in compressed_tool_run if t["tool_name"]]
            files = sorted({t["file_path"] for t in compressed_tool_run if t["file_path"]})
            outcomes = [t["evidence"][:120] for t in compressed_tool_run[-2:]]
            cleaned_turns.append({
                "turn": compressed_tool_run[0]["turn"],
                "end_turn": compressed_tool_run[-1]["turn"],
                "keep_for_analysis": True,
                "content_origin": "tool",
                "exclusion_reason": "",
                "type": "compressed_tool_run",
                "detail": {
                    "event_count": len(compressed_tool_run),
                    "tools_used": sorted(set(tool_names)),
                    "files_touched": files[:20],
                    "last_evidence": outcomes,
                },
            })
        compressed_tool_run = []

    for _, row in turns.iterrows():
        keep, origin, reason = classify_turn(row)
        if not keep:
            cleaned_turns_entry = None
            if origin == "human_authored":
                pass
            # still record exclusion for auditability, but skip tool-run buffering
            if row["turn_type"] in ("tool_use", "tool_result"):
                pass
            else:
                flush_tool_run()
                cleaned_turns.append({
                    "turn": int(row["turn_number"]), "keep_for_analysis": False,
                    "content_origin": origin, "exclusion_reason": reason,
                    "type": "excluded", "detail": None,
                })
            continue

        if row["turn_type"] in ("tool_use", "tool_result") or (
            row["turn_type"] == "queue_operation" and row.get("queue_op_subtype") == "task_notification"
        ):
            compressed_tool_run.append(compress_tool_row(row))
            continue

        flush_tool_run()
        content = _clean_str(row["content"]) or ""
        truncated = content[:MAX_TEXT_CHARS]
        if len(content) > MAX_TEXT_CHARS:
            truncated += f"...[+{len(content) - MAX_TEXT_CHARS} chars truncated]"
        cleaned_turns.append({
            "turn": int(row["turn_number"]),
            "keep_for_analysis": True,
            "content_origin": origin,
            "exclusion_reason": "",
            "type": row["turn_type"],
            "role": row["role"],
            "cleaned_text": truncated,
            "prompt_intent": _clean_str(row.get("prompt_intent")),
            "prompt_pushback": _clean_str(row.get("prompt_pushback")),
        })
    flush_tool_run()

    n_human = sum(1 for t in cleaned_turns if t.get("content_origin") == "human_authored")
    n_assistant = sum(1 for t in cleaned_turns if t.get("type") == "assistant_response")

    return {
        "session_id": session_id,
        "turn_total_raw": int(len(turns)),
        "turn_total_cleaned": len(cleaned_turns),
        "cleaned_human_prompts": n_human,
        "assistant_responses": n_assistant,
        "turns": cleaned_turns,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true")
    g.add_argument("--session-id")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if args.session_id:
        ids = [args.session_id]
    else:
        manifest = pd.read_parquet(MANIFEST_PATH)
        ids = manifest.loc[manifest["annotatable_for_phases"], "session_id"].tolist()
        if args.limit:
            ids = ids[: args.limit]

    done = 0
    skipped = 0
    failed = []
    for i, sid in enumerate(ids):
        out_path = OUT_DIR / f"{sid}.json"
        if out_path.exists() and not args.force:
            skipped += 1
            continue
        try:
            record = normalize_one(sid)
            out_path.write_text(json.dumps(record, indent=1))
            done += 1
        except Exception as e:  # never silently drop; log and continue
            failed.append({"session_id": sid, "error": str(e)})
        if (i + 1) % 200 == 0:
            print(f"...{i + 1}/{len(ids)} processed", file=sys.stderr)

    print(f"Normalized: {done}, skipped(existing): {skipped}, failed: {len(failed)}")
    if failed:
        fail_path = ROOT / "analysis_full" / "failures" / "normalize_failures.jsonl"
        fail_path.parent.mkdir(parents=True, exist_ok=True)
        with fail_path.open("a") as f:
            for rec in failed:
                f.write(json.dumps(rec) + "\n")
        print(f"Logged {len(failed)} failures to {fail_path}")


if __name__ == "__main__":
    main()
