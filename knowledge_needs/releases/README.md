# Knowledge item releases

## knowledge_items_test448_v1.csv (2026-11-04)
SWE-Func-Loc test set: 448 SWE-bench Verified tasks, 8,748 items, 6,157 with `keep == True`.

- Sources: `problem_statement`, `hints_text` (prompt `knowledge_items_v3`) and `patch`, `test_patch`, `FAIL_TO_PASS` (prompt `fix_items_v6`); model claude-sonnet-5-5.
- Filter (rule-based, `scripts/merge_items.py`): drop fix items that restate an issue item (`duplicate_of`); R1 drop `fail_to_pass` items of type `CODE_STRUCTURE`; R2 drop `CODE_STRUCTURE` items not from `test_patch` that name no gold file/function.
- Use `keep == True` for the filtered set. `mentions_gold` flags items that name a gold file/function (kept on purpose).
