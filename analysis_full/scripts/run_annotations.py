"""Automated, resumable production annotation runner.

Claims sessions from the annotation store (analysis_full/scripts/
annotation_store.py), packs them into token-budgeted batches, invokes a
FRESH non-interactive `user_4b5ab5fd -p` process per batch (no conversation
history carried between batches), validates the JSON response against the
record schemas + structural checks, submits valid records through the
store, and retries/logs invalid ones. Stops cleanly the moment it detects a
Claude Pro usage-limit or auth problem and prints the exact resume command.

This process never talks to a billed Anthropic API endpoint: see
claude_cli.py's preflight(), which refuses to run if ANTHROPIC_API_KEY is
set, and shells out only to the locally authenticated `user_4b5ab5fd` binary.

Batching strategy (token-budget, not fixed session count):
  - sessions are claimed in rounds of --claim-batch-size, then packed
    within each round (ascending by est_raw_tokens) into batches up to
    --batch-token-limit
  - `needs_chunking` sessions are always processed alone, via the
    hierarchical path: split into overlapping turn-range chunks (global
    turn IDs preserved), each chunk annotated independently and saved to
    chunk_annotations/{session_id}/chunk_NNN.json (resumable -- an existing
    chunk file is reused, not re-requested), then one final reconciliation
    call merges the chunk-level phase lists into a single coherent session
    annotation, submitted through the normal schema+store path with
    annotation_context_method="hierarchical".

Usage:
  python analysis_full/scripts/run_annotations.py --estimate-only
  python analysis_full/scripts/run_annotations.py --dry-run --max-sessions 5
  python analysis_full/scripts/run_annotations.py --model claude-sonnet-5 --resume
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_cli  # noqa: E402
import annotation_store as store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AF = ROOT / "analysis_full"
PROMPT_PATH = AF / "prompts" / "annotation_prompt_v1.md"
LEDGER_PATH = AF / "logs" / "run_ledger.jsonl"
LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
CHUNK_DIR = AF / "chunk_annotations"

CHUNK_TURN_WINDOW = 4000   # kept for reference/back-compat; NOT used for splitting -- see note below
CHUNK_OVERLAP = 400        # kept for reference/back-compat; NOT used for splitting -- see note below
# Splitting by a fixed *turn-number* window (the original design) assumes
# roughly uniform content density across turn-number space. That assumption
# is false in this dataset: some sessions have very few turns but each turn
# carries a huge content blob (e.g. a giant pasted file/log), so a
# turn-number window can enclose the entire session in "1 chunk" while still
# being far over the context budget. Chunks are therefore sized by actual
# serialized content size (chars) of the normalized entries, which is what
# actually determines whether a chunk fits in one request.
CHUNK_CHAR_BUDGET = 220000    # ~55k tokens at ~4 chars/token, leaving headroom for the prompt template
CHUNK_CHAR_OVERLAP = 20000    # ~5k tokens of trailing context repeated into the next chunk


# --------------------------------------------------------------------------
# ledger / io helpers
# --------------------------------------------------------------------------

def _log_ledger(entry: dict) -> None:
    entry["ledger_timestamp"] = dt.datetime.now(dt.timezone.utc).isoformat()
    with LEDGER_PATH.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def _load_normalized(session_id: str) -> dict:
    return json.loads((AF / "normalized_sessions" / f"{session_id}.json").read_text())


def _parse_response(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return json.loads(text)


# --------------------------------------------------------------------------
# regular (non-chunked) batching
# --------------------------------------------------------------------------

def _build_batch_prompt(prompt_template: str, sessions: list[dict]) -> str:
    parts = [prompt_template, "\n\n## SESSION DATA\n"]
    for s in sessions:
        norm = _load_normalized(s["session_id"])
        parts.append(f"\n### SESSION {s['session_id']}\n")
        parts.append(json.dumps(norm, indent=1))
    return "\n".join(parts)


def _annotate_manifest(claimed: list[dict]):
    import pandas as pd
    manifest = pd.read_parquet(AF / "manifest.parquet").set_index("session_id")
    for c in claimed:
        c["_est_tokens"] = int(manifest.loc[c["session_id"], "est_raw_tokens"]) if c["session_id"] in manifest.index else 2000
        c["_needs_chunking"] = bool(c.get("needs_chunking", False))
    return manifest


def _pack_batches(claimed: list[dict], token_limit: int) -> list[list[dict]]:
    """Pack one claimed round into batches. needs_chunking sessions are
    always solo (handled by the hierarchical path, not this function)."""
    _annotate_manifest(claimed)

    solo = [c for c in claimed if c["_needs_chunking"] or c["_est_tokens"] > token_limit]
    packable = sorted([c for c in claimed if not c["_needs_chunking"] and c["_est_tokens"] <= token_limit],
                       key=lambda c: c["_est_tokens"])

    batches: list[list[dict]] = [[c] for c in solo]
    current: list[dict] = []
    current_tokens = 0
    for c in packable:
        if current and current_tokens + c["_est_tokens"] > token_limit:
            batches.append(current)
            current, current_tokens = [], 0
        current.append(c)
        current_tokens += c["_est_tokens"]
    if current:
        batches.append(current)
    return batches


def _to_payload(session_id: str, obj: dict, model_name: str, prompt_version: str, annotation_version: str,
                 annotation_context_method: str = "full") -> dict:
    session = obj["session"]
    session["session_id"] = session_id
    session["annotation_context_method"] = session.get("annotation_context_method", annotation_context_method)
    for coll in ("phases", "transitions", "policy_signals"):
        for rec in obj.get(coll, []):
            rec["session_id"] = session_id
    return {
        "session": session,
        "phases": obj.get("phases", []),
        "transitions": obj.get("transitions", []),
        "policy_signals": obj.get("policy_signals", []),
        "_model_name": model_name, "_prompt_version": prompt_version, "_annotation_version": annotation_version,
    }


def _submit(payload: dict, max_retries: int) -> tuple[bool, str | None]:
    tmp = AF / "logs" / f"_submit_{payload['session']['session_id']}.json"
    body = {k: v for k, v in payload.items() if not k.startswith("_")}
    tmp.write_text(json.dumps(body))
    try:
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            store.cmd_submit(argparse.Namespace(
                file=str(tmp), overwrite=False, max_retries=max_retries,
                model_name=payload["_model_name"], prompt_version=payload["_prompt_version"],
                annotation_version=payload["_annotation_version"],
            ))
        out = buf.getvalue().strip()
        ok = out.startswith("OK:")
        return ok, out
    finally:
        tmp.unlink(missing_ok=True)


def run_batch(batch: list[dict], prompt_template: str, model: str, versions: dict, max_retries: int,
              dry_run: bool) -> dict:
    batch_id = uuid.uuid4().hex[:12]
    session_ids = [c["session_id"] for c in batch]
    prompt = _build_batch_prompt(prompt_template, batch)

    ledger_entry = {
        "batch_id": batch_id, "kind": "regular", "session_ids": session_ids, "model_requested": model,
        "prompt_version": versions["prompt_version"], "input_chars": len(prompt),
    }

    if dry_run:
        ledger_entry["status"] = "dry_run_skipped_invocation"
        _log_ledger(ledger_entry)
        for c in batch:
            store.cmd_release(argparse.Namespace(session_id=c["session_id"]))
        return {"batch_id": batch_id, "completed": [], "failed": [], "dry_run": True}

    result = claude_cli.run_prompt(prompt, model=model)
    ledger_entry.update({
        "model_actual": result.model, "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "duration_seconds": result.duration_seconds, "output_chars": len(result.text),
    })

    completed, failed = [], []
    try:
        parsed = _parse_response(result.text)
    except json.JSONDecodeError as e:
        for sid in session_ids:
            store.cmd_mark_failed(argparse.Namespace(session_id=sid, error=f"batch_json_parse_error: {e}",
                                                       raw_file=None, max_retries=max_retries))
        raw_path = AF / "failures" / f"raw_{batch_id}.txt"
        raw_path.write_text(result.raw_stdout)
        ledger_entry["status"] = "batch_parse_failed"
        ledger_entry["raw_saved"] = str(raw_path)
        _log_ledger(ledger_entry)
        return {"batch_id": batch_id, "completed": [], "failed": session_ids, "dry_run": False}

    for sid in session_ids:
        obj = parsed.get(sid)
        if obj is None:
            store.cmd_mark_failed(argparse.Namespace(session_id=sid, error="missing_from_batch_response",
                                                       raw_file=None, max_retries=max_retries))
            failed.append(sid)
            continue
        try:
            payload = _to_payload(sid, obj, result.model or model, versions["prompt_version"],
                                   versions["annotation_schema_version"])
        except (KeyError, TypeError) as e:
            store.cmd_mark_failed(argparse.Namespace(session_id=sid, error=f"malformed_object: {e}",
                                                       raw_file=None, max_retries=max_retries))
            failed.append(sid)
            continue
        ok, msg = _submit(payload, max_retries)
        (completed if ok else failed).append(sid)

    ledger_entry["status"] = "ok"
    ledger_entry["completed"] = completed
    ledger_entry["failed"] = failed
    _log_ledger(ledger_entry)
    return {"batch_id": batch_id, "completed": completed, "failed": failed, "dry_run": False}


# --------------------------------------------------------------------------
# hierarchical chunking path for needs_chunking sessions
# --------------------------------------------------------------------------

def _split_into_chunks(normalized: dict, char_budget: int = CHUNK_CHAR_BUDGET,
                        char_overlap: int = CHUNK_CHAR_OVERLAP) -> list[dict]:
    """Overlapping chunks sized by actual serialized content size, not turn
    count (see module-level note: turn-number windows don't track content
    size in this dataset). Global turn IDs (`turn`/`end_turn` on each
    normalized entry) are never modified -- only which entries land in which
    chunk -- so evidence_turn_ids produced per chunk stay valid against the
    full normalized session."""
    turns = normalized["turns"]
    if not turns:
        return [{"chunk_index": 0, "turn_lo": 0, "turn_hi": 0, "start_turn": 0, "end_turn": 0, "turns": []}]

    sizes = [len(json.dumps(t)) for t in turns]
    n = len(turns)
    chunks = []
    start_idx = 0
    idx = 0
    while start_idx < n:
        end_idx = start_idx
        total = 0
        while end_idx < n and (total == 0 or total + sizes[end_idx] <= char_budget):
            total += sizes[end_idx]
            end_idx += 1
        end_idx = max(end_idx, start_idx + 1)  # always make progress even if one entry exceeds budget
        chunk_turns = turns[start_idx:end_idx]
        chunks.append({
            "chunk_index": idx, "turn_lo": chunk_turns[0]["turn"],
            "turn_hi": chunk_turns[-1].get("end_turn", chunk_turns[-1]["turn"]),
            "start_turn": chunk_turns[0]["turn"],
            "end_turn": chunk_turns[-1].get("end_turn", chunk_turns[-1]["turn"]),
            "turns": chunk_turns,
        })
        idx += 1
        if end_idx >= n:
            break
        # step back into the tail of this chunk (by content size) for overlap
        back_total = 0
        back_idx = end_idx
        while back_idx > start_idx and back_total < char_overlap:
            back_idx -= 1
            back_total += sizes[back_idx]
        start_idx = max(back_idx, start_idx + 1)
    return chunks


def _chunk_prompt(prompt_template: str, session_id: str, chunk: dict, total_chunks: int) -> str:
    header = (
        f"\n\n## HIERARCHICAL CHUNK MODE\n"
        f"This is chunk {chunk['chunk_index'] + 1} of {total_chunks} for session {session_id}, "
        f"which exceeds the single-request context budget. This chunk covers turn range "
        f"[{chunk['turn_lo']}, {chunk['turn_hi']}] (with overlap into neighboring chunks so you "
        f"can judge boundaries near the edges). Segment and label ONLY the phases visible in this "
        f"window using the same rubric; it is fine for a phase to be truncated at a chunk edge -- a "
        f"later reconciliation pass will merge duplicate/split phases across chunks using your "
        f"evidence_turn_ids. Return the normal per-session JSON keyed by session_id; you do not need "
        f"to produce `transitions` or `policy_signals` for this partial chunk (omit or leave empty), "
        f"only `session` (a partial task_summary is fine) and `phases`.\n"
    )
    body = json.dumps({"session_id": session_id, "chunk_index": chunk["chunk_index"],
                        "turn_range": [chunk["turn_lo"], chunk["turn_hi"]], "turns": chunk["turns"]}, indent=1)
    return prompt_template + header + f"\n### SESSION {session_id} (chunk {chunk['chunk_index']})\n" + body


def _reconciliation_prompt(prompt_template: str, session_id: str, chunk_results: list[dict]) -> str:
    header = (
        f"\n\n## HIERARCHICAL RECONCILIATION MODE\n"
        f"Session {session_id} was too long for one request and was annotated in "
        f"{len(chunk_results)} overlapping chunks (chunk-level phase proposals below, each with the "
        f"turn range it covered). Merge these into ONE final, coherent phase segmentation for the "
        f"whole session: renumber phase_id contiguously from 1, drop duplicate phases that both "
        f"chunks proposed for the same overlapping region (keep the version with better evidence), "
        f"stitch a phase that was split across a chunk boundary back into one phase where the "
        f"underlying work regime did not actually change, and ensure phases are chronological and "
        f"non-overlapping and jointly cover the full turn range. Then produce the full session "
        f"record, the complete `transitions` array (one per adjacent final phase pair), and any "
        f"`policy_signals`. Return the normal per-session JSON keyed by session_id.\n"
    )
    body = json.dumps({"session_id": session_id, "chunk_proposals": chunk_results}, indent=1)
    return prompt_template + header + f"\n### SESSION {session_id} (reconciliation input)\n" + body


def process_chunked_session(session_info: dict, prompt_template: str, model: str, versions: dict,
                             max_retries: int, dry_run: bool) -> dict:
    session_id = session_info["session_id"]
    normalized = _load_normalized(session_id)
    chunks = _split_into_chunks(normalized)
    sess_dir = CHUNK_DIR / session_id
    sess_dir.mkdir(parents=True, exist_ok=True)

    if dry_run:
        _log_ledger({"kind": "chunked_dry_run", "session_id": session_id, "n_chunks": len(chunks)})
        store.cmd_release(argparse.Namespace(session_id=session_id))
        return {"completed": [], "failed": [], "dry_run": True}

    chunk_results = []
    for chunk in chunks:
        chunk_path = sess_dir / f"chunk_{chunk['chunk_index']:03d}.json"
        if chunk_path.exists():  # resumable: reuse prior chunk annotation
            chunk_results.append(json.loads(chunk_path.read_text()))
            continue
        prompt = _chunk_prompt(prompt_template, session_id, chunk, len(chunks))
        try:
            result = claude_cli.run_prompt(prompt, model=model)
        except (claude_cli.ClaudeUsageExhausted, claude_cli.ClaudeAuthError):
            store.cmd_release(argparse.Namespace(session_id=session_id))
            raise
        _log_ledger({"kind": "chunk", "session_id": session_id, "chunk_index": chunk["chunk_index"],
                     "n_chunks": len(chunks), "model_requested": model, "model_actual": result.model,
                     "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                     "duration_seconds": result.duration_seconds})
        try:
            parsed = _parse_response(result.text)
            obj = parsed.get(session_id, parsed)
            chunk_record = {"chunk_index": chunk["chunk_index"], "turn_lo": chunk["turn_lo"],
                             "turn_hi": chunk["turn_hi"], "phases": obj.get("phases", [])}
        except (json.JSONDecodeError, AttributeError) as e:
            store.cmd_mark_failed(argparse.Namespace(session_id=session_id, error=f"chunk_{chunk['chunk_index']}_parse_error: {e}",
                                                       raw_file=None, max_retries=max_retries))
            return {"completed": [], "failed": [session_id], "dry_run": False}
        chunk_path.write_text(json.dumps(chunk_record, indent=1))
        chunk_results.append(chunk_record)

    recon_path = sess_dir / "reconciliation.json"
    if recon_path.exists():
        recon_obj = json.loads(recon_path.read_text())
    else:
        prompt = _reconciliation_prompt(prompt_template, session_id, chunk_results)
        try:
            result = claude_cli.run_prompt(prompt, model=model)
        except (claude_cli.ClaudeUsageExhausted, claude_cli.ClaudeAuthError):
            store.cmd_release(argparse.Namespace(session_id=session_id))
            raise
        _log_ledger({"kind": "reconciliation", "session_id": session_id, "model_requested": model,
                     "model_actual": result.model, "input_tokens": result.input_tokens,
                     "output_tokens": result.output_tokens, "duration_seconds": result.duration_seconds})
        try:
            parsed = _parse_response(result.text)
            recon_obj = parsed.get(session_id, parsed)
        except json.JSONDecodeError as e:
            store.cmd_mark_failed(argparse.Namespace(session_id=session_id, error=f"reconciliation_parse_error: {e}",
                                                       raw_file=None, max_retries=max_retries))
            return {"completed": [], "failed": [session_id], "dry_run": False}
        recon_path.write_text(json.dumps(recon_obj, indent=1))

    try:
        payload = _to_payload(session_id, recon_obj, model, versions["prompt_version"],
                               versions["annotation_schema_version"], annotation_context_method="hierarchical")
    except (KeyError, TypeError) as e:
        store.cmd_mark_failed(argparse.Namespace(session_id=session_id, error=f"reconciliation_malformed: {e}",
                                                   raw_file=None, max_retries=max_retries))
        return {"completed": [], "failed": [session_id], "dry_run": False}
    ok, _ = _submit(payload, max_retries)
    return {"completed": [session_id] if ok else [], "failed": [] if ok else [session_id], "dry_run": False}


# --------------------------------------------------------------------------
# deterministic, read-only request estimate
# --------------------------------------------------------------------------

def _manifest_hash() -> str:
    return hashlib.sha256((AF / "manifest.parquet").read_bytes()).hexdigest()


def estimate_run(claim_batch_size: int, token_limit: int) -> dict:
    """Simulates the runner's actual claim-round + packing behavior
    read-only (no claim/lock/status mutation) to count expected requests."""
    import pandas as pd
    before_hash = _manifest_hash()

    manifest = pd.read_parquet(AF / "manifest.parquet")
    pending = manifest[manifest["status"].isin(["pending", "retry"])].sort_values("session_id")
    rows = pending.to_dict("records")

    regular_batches = 0
    solo_long_batches = 0  # solo because est_tokens>limit, but NOT needs_chunking
    chunked_sessions = []
    packed_session_count = 0

    for start in range(0, len(rows), claim_batch_size):
        round_rows = rows[start:start + claim_batch_size]
        claimed = [{"session_id": r["session_id"], "needs_chunking": bool(r.get("needs_chunking", False))}
                   for r in round_rows]
        for c, r in zip(claimed, round_rows):
            c["_est_tokens"] = int(r.get("est_raw_tokens") or 2000)
            c["_needs_chunking"] = bool(r.get("needs_chunking", False))

        for c in claimed:
            if c["_needs_chunking"]:
                chunked_sessions.append(c["session_id"])

        non_chunked = [c for c in claimed if not c["_needs_chunking"]]
        solo = [c for c in non_chunked if c["_est_tokens"] > token_limit]
        packable = sorted([c for c in non_chunked if c["_est_tokens"] <= token_limit], key=lambda c: c["_est_tokens"])
        solo_long_batches += len(solo)
        packed_session_count += len(packable)

        current_tokens = 0
        batch_open = False
        for c in packable:
            if batch_open and current_tokens + c["_est_tokens"] > token_limit:
                regular_batches += 1
                current_tokens = 0
                batch_open = False
            current_tokens += c["_est_tokens"]
            batch_open = True
        if batch_open:
            regular_batches += 1

    base_regular_requests = regular_batches + solo_long_batches

    chunk_calls = 0
    for sid in chunked_sessions:
        norm_path = AF / "normalized_sessions" / f"{sid}.json"
        if not norm_path.exists():
            chunk_calls += 1  # can't inspect; assume at least 1 chunk
            continue
        normalized = json.loads(norm_path.read_text())
        chunk_calls += len(_split_into_chunks(normalized))
    reconciliation_calls = len(chunked_sessions)

    base_requests = base_regular_requests + chunk_calls + reconciliation_calls

    retry_scenarios = {}
    for rate in (0.01, 0.05, 0.10):
        retry_scenarios[f"{int(rate * 100)}pct_failure_rate"] = round(base_requests * rate)

    adjudication_scenarios = {}
    n_sessions = len(rows)
    for rate in (0.10, 0.20, 0.30):
        adjudication_scenarios[f"{int(rate * 100)}pct_escalation_rate"] = round(n_sessions * rate)

    after_hash = _manifest_hash()

    return {
        "pending_or_retry_sessions": n_sessions,
        "needs_chunking_sessions": len(chunked_sessions),
        "packed_regular_batches": regular_batches,
        "solo_long_session_batches": solo_long_batches,
        "chunk_annotation_calls": chunk_calls,
        "reconciliation_calls": reconciliation_calls,
        "base_total_requests": base_requests,
        "expected_retries_by_failure_rate": retry_scenarios,
        "expected_sonnet_adjudication_calls_by_escalation_rate": adjudication_scenarios,
        "manifest_hash_before": before_hash,
        "manifest_hash_after": after_hash,
        "manifest_unchanged": before_hash == after_hash,
        "assumptions": {
            "claim_batch_size": claim_batch_size,
            "batch_token_limit": token_limit,
            "chunk_char_budget": CHUNK_CHAR_BUDGET,
            "chunk_char_overlap": CHUNK_CHAR_OVERLAP,
            "note": "packed_regular_batches/solo_long_session_batches are computed per claim round "
                    "(round size = claim_batch_size), matching the runner's actual claim+pack loop, "
                    "not a single global pack over all pending sessions.",
        },
    }


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-sonnet-5", help="alias or full model name passed to `user_4b5ab5fd --model`")
    ap.add_argument("--batch-token-limit", type=int, default=20000)
    ap.add_argument("--max-sessions", type=int, default=None)
    ap.add_argument("--max-batches", type=int, default=None)
    ap.add_argument("--resume", action="store_true", help="no-op flag for clarity; runner is always resumable by default")
    ap.add_argument("--dry-run", action="store_true", help="claim + build prompts + release, without invoking user_4b5ab5fd -p")
    ap.add_argument("--estimate-only", action="store_true", help="print a deterministic request-count estimate and exit; touches nothing")
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--claim-batch-size", type=int, default=40, help="sessions to claim per manifest lock acquisition before local packing")
    args = ap.parse_args()

    if args.estimate_only:
        report = estimate_run(args.claim_batch_size, args.batch_token_limit)
        print(json.dumps(report, indent=2))
        assert report["manifest_unchanged"], "estimate-only must never mutate the manifest"
        return 0

    versions = json.loads((AF / "configs" / "versions.json").read_text())
    prompt_template = PROMPT_PATH.read_text()

    if not args.dry_run:
        try:
            claude_cli.preflight()
        except (claude_cli.ClaudeCliUnavailable, claude_cli.ClaudeAuthError) as e:
            print(f"STOPPING: {e}")
            print("\nResume command once resolved:")
            print(f"    python analysis_full/scripts/run_annotations.py --model {args.model} --resume")
            return 2

    total_completed = 0
    total_failed = 0
    batches_run = 0
    sessions_processed = 0

    while True:
        if args.max_batches is not None and batches_run >= args.max_batches:
            break
        if args.max_sessions is not None and sessions_processed >= args.max_sessions:
            break

        n = args.claim_batch_size
        if args.max_sessions is not None:
            n = min(n, args.max_sessions - sessions_processed)
        if n <= 0:
            break

        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            store.cmd_next_batch(argparse.Namespace(n=n, retry=True, worker_id=None, lease_seconds=3600))
        raw = buf.getvalue()
        claimed = json.loads(raw[raw.index("["):])
        if not claimed:
            print("No pending or retry-eligible sessions remain. Full run complete.")
            break

        chunked = [c for c in claimed if c.get("needs_chunking")]
        regular = [c for c in claimed if not c.get("needs_chunking")]
        sub_batches: list[tuple[str, list[dict]]] = [("chunked", [c]) for c in chunked]
        sub_batches += [("regular", b) for b in _pack_batches(regular, args.batch_token_limit)]

        for kind, sub_batch in sub_batches:
            if args.max_batches is not None and batches_run >= args.max_batches:
                for c in sub_batch:
                    store.cmd_release(argparse.Namespace(session_id=c["session_id"]))
                continue
            try:
                if kind == "chunked":
                    result = process_chunked_session(sub_batch[0], prompt_template, args.model, versions,
                                                       args.max_retries, args.dry_run)
                    result["batch_id"] = f"chunked-{sub_batch[0]['session_id'][:8]}"
                else:
                    result = run_batch(sub_batch, prompt_template, args.model, versions, args.max_retries, args.dry_run)
            except (claude_cli.ClaudeUsageExhausted, claude_cli.ClaudeAuthError) as e:
                for c in sub_batch:
                    store.cmd_release(argparse.Namespace(session_id=c["session_id"]))
                print(f"STOPPING CLEANLY: {e}")
                print(f"Completed so far this run: {total_completed} sessions across {batches_run} batches.")
                print("\nResume command:")
                print(f"    python analysis_full/scripts/run_annotations.py --model {args.model} --resume")
                return 3
            batches_run += 1
            total_completed += len(result["completed"])
            total_failed += len(result["failed"])
            sessions_processed += len(sub_batch)
            print(f"batch {result.get('batch_id', kind)}: +{len(result['completed'])} completed, +{len(result['failed'])} failed"
                  + (" [dry-run]" if result["dry_run"] else "") + f" [{kind}]")

    print(f"\nRun summary: {total_completed} completed, {total_failed} failed, {batches_run} batches, {sessions_processed} sessions touched.")
    print("Resume command (safe to re-run any time):")
    print(f"    python analysis_full/scripts/run_annotations.py --model {args.model} --resume")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
