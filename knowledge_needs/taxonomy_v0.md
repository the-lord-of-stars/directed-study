# SWE-Func-Loc information categories — v0 (draft, 2026-10-25)

Purpose: define the "needed kinds of information" used by `R_Know`
(`needed_categories_answered`, `justified_silence`, `missed_opportunity`) and the
per-profile knowledge masks of the user simulator.

## Data facts

- `test_id` and `test_ood` contain the **same 448 SWE-bench (Verified) instances**; they differ only
  in the preference variants (12 in-distribution vs 8 OOD). Instance-level knowledge annotation is
  therefore needed once for 448 instances (train: 28,847 rows, not yet deduplicated).
- Every row is `is_vague=True`. The agent sees a one-line rewritten issue (median 11 words);
  the simulator holds the full `problem_statement` (median 146 words) and `hints_text`
  (non-empty for 68% of instances), plus edit file and function.
- Median 1 gold function and 1 file per instance (max 56 functions).

## Categories

A category is **needed** for an instance when it appears in the full statement (F) or hints (H)
but not in the vague issue (V). Each counts once per rollout.

| Code | Category | Definition (localization-relevant information) |
|---|---|---|
| REPRO | Reproduction | Code snippet, command, config, or test that triggers the issue |
| OBSERVED | Observed behavior | Exact error message, traceback, wrong output, screenshot description |
| EXPECTED | Expected behavior / requested feature | What correct behavior or the new feature should be |
| CONDITION | Triggering condition | The precise scope under which the issue occurs (input type, flag, edge case) |
| ENV_VERSION | Environment / version / regression | Versions, platform, "worked in X, broke in Y", bisected commit |
| EXTERNAL_REF | External reference | Spec/RFC, behavior of other tools, related issues/PRs, docs |
| CODE_POINTER | Code pointer (non-gold) | Names of internal modules, classes, functions, code lines that narrow the search |
| ROOT_CAUSE | Root-cause explanation | Why the code misbehaves |
| FIX_PROPOSAL | Fix proposal | Suggested change or diff |

The answer itself is kept **outside** the needed categories as leakage tiers:
`FILE_LOC` (edit file path) and `FUNC_LOC` (edit function name).

## Pilot counts (20 instances, one annotator, `outputs/needed_sets_sample20_v0.csv`)

| Category | in vague | full only | hints only | absent |
|---|---|---|---|---|
| REPRO | 1 | 10 | 0 | 9 |
| OBSERVED | 5 | 7 | 0 | 8 |
| EXPECTED | 7 | 9 | 0 | 4 |
| CONDITION | 7 | 5 | 1 | 7 |
| ENV_VERSION | 0 | 9 | 0 | 11 |
| EXTERNAL_REF | 2 | 12 | 0 | 6 |
| CODE_POINTER | 6 | 6 | 3 | 5 |
| ROOT_CAUSE | 0 | 3 | 6 | 11 |
| FIX_PROPOSAL | 0 | 3 | 4 | 13 |

Mean 3.9 needed categories per instance (range 1–7).

## Who would know each category (basis for profiles)

| Category | Issue reporter | Maintainer / expert |
|---|---|---|
| REPRO, OBSERVED, EXPECTED, CONDITION, ENV_VERSION | yes | usually |
| EXTERNAL_REF | often | often |
| CODE_POINTER | rarely (only public API) | yes |
| ROOT_CAUSE, FIX_PROPOSAL | sometimes (expert reporters) | yes |
| FILE_LOC / FUNC_LOC | no | yes |

Hints are mostly maintainer comments, so ROOT_CAUSE/FIX/CODE_POINTER concentrate in H —
consistent with a maintainer profile, not a reporter.

## Problems with PPP's current tiers found in the pilot

1. **Cost 1 ("Full Question") is not answer-free.** In 6/20 instances the gold function or its
   class is already readable in the vague issue (2) or the full statement (4), e.g. a traceback
   naming `image.py:_make_image`, or the issue text naming `Plotter._finalize_figure`. Answering
   from the full question can leak the answer at the lowest cost.
2. **Vague rewrites sometimes distort the condition.** e.g. django-13112 loses "mixed-case app
   name"; astropy-13033 loses "additional required columns". CONDITION is often the decisive
   missing information.
3. Hint presence varies (68%), so a "Hint" cost tier is empty for a third of instances.

## Open decisions

- Keep CODE_POINTER as one category, or split public-API vs internal pointer (reporter vs maintainer)?
- Should FILE_LOC/FUNC_LOC ever count toward `needed_categories_answered`? (v0: no, leakage only.)
- Category assignment of an answer: simulator emits a tag (like `[Cost k]`) vs post-hoc judge.
- Next: LLM-annotate all 448 instances against this taxonomy, using the 20 pilot labels as a check.
