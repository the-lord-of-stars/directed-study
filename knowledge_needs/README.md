# SWE-Func-Loc user-knowledge extraction

Typed knowledge items for SWE-Func-Loc tasks, used to design user-simulator profiles and the R_Know reward.

- `prompts/` versioned prompts (`knowledge_items_v3`: issue + hints; `fix_items_v6`: patch + test_patch + FAIL_TO_PASS; `item_labels_v4`: source/relevance labels; `dialog_items_v5`: PPP trajectories).
- `scripts/` extractors. All call `user_4b5ab5fd -p --model claude-sonnet-5-5` with tools disabled, validate quotes against the source, and resume by skipping completed ids.
- `outputs/instances.jsonl` deduplicated test instances; `outputs/fix_sources_test448.jsonl` patch/test sources for the 448 test instances.
- `annotations/` raw model outputs (append-only; the last successful record per id wins).

Run the fix-source extraction on all 448 test instances:

    python3 scripts/extract_fix_items.py --ids outputs/all448_ids.csv --out annotations/fix_items_v6_all448.jsonl --workers 4
