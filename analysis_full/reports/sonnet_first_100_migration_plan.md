# Migration plan: Sonnet-first-100 cohort (pre-v1.1.0 records)

The 100 sessions in `analysis_full/cohorts/sonnet_first_100.json` were
annotated under `taxonomy_version: v1.0.0` / `prompt_versions.phase_only_sonnet_v1: v1.0.0`.
This document classifies every field touched by the three fixes into what
can be migrated deterministically (no model call) versus what requires
targeted Sonnet re-annotation. **No automatic rewrite has been performed.**

## Fields that CAN be migrated deterministically (no model call)

| Field | Migration |
|---|---|
| `boundary_event` (where the raw value was an approved alias, e.g. `failure_report`/`correction`) | Re-run `taxonomy.normalize_boundary_event(raw_value, rationale)` against the *already-stored* `rationale` text. No new call needed -- the disambiguating evidence text already exists in the record. |
| `annotation_version`, `taxonomy_version`, `prompt_version`, `compact_view_version` | Bump to current values *only* on records that are otherwise re-validated/re-migrated; do not bump version stamps on unexamined fields (would misrepresent provenance). |

Audit result: **0 of the 100 sessions' stored `boundary_event` values are
currently outside `taxonomy.VALID_BOUNDARY_EVENTS`** (see
`analysis_full/reports/sonnet_first_100_audit.json` -- the only
`invalid_enum_boundary_event` count is 0). The earlier alias bug was already
caught and fixed *before* these 100 records were written (see the
`_normalize_boundary_event` fix applied mid-shard). So in practice, **no
records currently need the boundary_event re-normalization migration** --
this row is included for completeness/future cohorts, not because it
applies here.

## Fields that CANNOT be migrated deterministically -- require targeted Sonnet re-annotation

| Field | Why it cannot be derived from existing data | Scope |
|---|---|---|
| `task_phase_family` | Currently `null` for all 100 sessions (v1.0.0 policy set it to `None` unconditionally; `task_phase` was derived from `boundary_event` instead, which is exactly the conflation the fix corrects). There is no deterministic way to infer task_phase_family from boundary_event/rationale without guessing -- it requires the model's judgment of *what kind of work* was happening, which is a distinct question from *what triggered* the phase. | All 213 phase records across all 100 sessions. |
| `task_phase` | Currently a mechanical string derived from `boundary_event` (e.g. `"New deliverable phase"`), not from `task_phase_family`. Once `task_phase_family` is re-annotated, `task_phase` CAN then be re-derived deterministically via `taxonomy.TASK_PHASE_FAMILY_DISPLAY[family]` -- so this becomes deterministic *after* the task_phase_family re-annotation, not independently. | Same 213 phase records, as a deterministic follow-up step after re-annotation. |
| `observed_autonomy_mode` for the 32 flagged review findings | The audit (`sonnet_first_100_audit.json`) flagged 27 `review_commit_push_pr_rationale_L1_or_L3` and 5 `review_approval_not_L4` findings under the OLD (pre-L1/L4-clarification) prompt. These are candidate mislabels per the new decision rule, but confirming/correcting them requires either (a) a human reviewer reading the flagged evidence, or (b) re-annotating those specific phases with the v1.1.0 prompt so Sonnet applies the clarified L1-vs-L4 rule itself. Neither is safe to auto-apply. | Up to 32 phase records (see audit report for exact session_id/phase_id list); some sessions have multiple flagged phases. |

## Fields with a real (not stale) data-quality issue

| Issue | Session / phase | Fix path |
|---|---|---|
| `evidence_turn_outside_phase_range` | `0148c829-b666-424a-aaa9-11ebefd23a83`, phase 4: evidence turn `641` is outside `[642, 711]` | Not deterministically fixable (could drop the offending id, but that changes the evidence set without model confirmation) -- flag for re-annotation of that one phase, or a targeted re-ask "which turn did you mean, 641 or 642?" |

**Note on the second previously-reported issue** (`008d0ecf-0046-4993-ba13-6370601ece23`,
evidence turn `244` "absent from the current compact view"): re-verified
directly against the live `compact_views/008d0ecf-...json` -- turn `244` **is
present**, covered by a compressed-tool-run range `[238, 252]`. The audit
script correctly does not flag this session for that category. This may
reflect a stale/earlier version of the compact view at the time it was
originally observed, or a different definition of "absent" (e.g. not present
as a *standalone* per-turn entry, only inside an aggregated range) -- either
way, the current state does not reproduce the issue as described. This is
reported here rather than silently assumed away.

## Recommended migration sequence (NOT executed by this deliverable)

1. Re-annotate `task_phase_family` for all 100 sessions' 213 phases via a
   **phase_family-only** minimal call (reuses the same compact views,
   `evidence_turn_ids` and existing phase boundaries -- does not need to
   re-derive `observed_autonomy_mode`/`boundary_event`/`confidence`/
   `evidence_turn_ids`/`rationale`, which stay as-is unless separately
   flagged). This is the only field-value gap that blocks the fix-3
   requirement.
2. Deterministically re-derive `task_phase` from the newly-annotated
   `task_phase_family` (Python only, no model call).
3. For the 32 `review_*` findings and the 1 `evidence_turn_outside_phase_range`
   finding, route through targeted re-annotation of just those
   session_id/phase_id pairs under the v1.1.0 prompt (with its explicit
   L1-vs-L4 rules), OR human review per the audit report -- your call.
4. On successful re-annotation, write a NEW row (new `annotation_version`/
   `run_timestamp`) rather than overwriting the v1.0.0 row in place, per the
   "never overwrite a prior annotation_version's rows in place" rule --
   downstream analysis should select the latest `run_timestamp` per
   session_id/phase_id, or both versions can be kept for stability analysis.
