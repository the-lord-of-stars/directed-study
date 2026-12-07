# Collaboration Regimes and Role Transitions in the First 100 SWE-chat Sessions

## Executive summary

This 100-session production shard provides preliminary evidence that meaningful collaboration phases and changes in human–agent roles can be identified in real coding-agent sessions.

- The annotation pipeline produced **213 phases** and **113 adjacent phase transitions** across 100 sessions.
- Only **39 sessions contained enough interaction evidence for a dominant L1–L5 label**. Within this analyzable subset, **28/39 (71.8%)** contained multiple meaningful phases and **20/39 (51.3%)** contained at least one change in autonomy level.
- Among the 146 phases with sufficient evidence, **L3 Consultant was dominant (92 phases, 63.0%)**, followed by L4 Approver (24, 16.4%), L1 Operator (16, 11.0%), and L2 Collaborator (14, 9.6%). No phase was labeled L5 Observer.
- The most common triggers of an actual autonomy-level change were **approval checkpoints (8 of 41 changes, 19.5%)**, followed by delegation to the agent, joint planning, task progression, and new deliverables (4 each, 9.8%).
- The most common directional shifts were **L3→L2 (8)**, **L1→L3 (7)**, and **L3→L4 (7)**. This suggests that agent-led consultation is often the central regime from which collaboration becomes more joint or temporarily moves into approval.

These numbers establish feasibility, not population prevalence. The cohort was selected by deterministic session-ID order for pipeline testing and is heavily weighted toward short or uninformative sessions, one repository, and one user.

## 1. Dataset and annotation output

The frozen cohort contains 100 SWE-chat sessions. Deterministic Python constructed compact views, and Claude Sonnet 5 segmented each session and labeled autonomy mode, boundary event, confidence, evidence turns, and rationale. Python derived session-level trajectories and phase-to-phase transitions.

| Output | Count |
|---|---:|
| Sessions | 100 |
| Phase records | 213 |
| Adjacent phase transitions | 113 |
| Sessions with multiple phases | 30 |
| Sessions with an autonomy-level transition | 20 |
| Sessions with sufficient evidence for a dominant L1–L5 label | 39 |
| Sessions dominated by insufficient evidence | 61 |

The high insufficient-evidence rate reflects cohort composition: 75 sessions were classified upstream as `single_turn_or_no_agent_response`. These sessions are useful for pipeline and negative-control checks but contain little evidence about dynamic collaboration.

## 2. Autonomy-level distribution

### Session-level dominant mode

| Dominant mode | Sessions | Share of all sessions | Share of 39 analyzable sessions |
|---|---:|---:|---:|
| L1 Operator | 5 | 5.0% | 12.8% |
| L2 Collaborator | 2 | 2.0% | 5.1% |
| L3 Consultant | 22 | 22.0% | 56.4% |
| L4 Approver | 10 | 10.0% | 25.6% |
| L5 Observer | 0 | 0.0% | 0.0% |
| Insufficient evidence | 61 | 61.0% | — |

### Phase-level mode

Among the 146 phases with a substantive L1–L5 label:

| Mode | Phases | Share |
|---|---:|---:|
| L1 Operator | 16 | 11.0% |
| L2 Collaborator | 14 | 9.6% |
| L3 Consultant | 92 | 63.0% |
| L4 Approver | 24 | 16.4% |
| L5 Observer | 0 | 0.0% |

The phase-level results suggest that agent-led work with human expertise, correction, or feedback is the most common observable collaboration regime. Strict observer behavior remains unsupported in this cohort.

## 3. Evidence for meaningful phases and role changes

Of the 39 analyzable sessions:

- **28 (71.8%)** contained multiple meaningful phases.
- **20 (51.3%)** contained at least one autonomy-level transition.
- Among the 28 multi-phase analyzable sessions, **20 (71.4%)** changed autonomy level at least once.

The distinction matters: a session can move from implementation to testing while remaining L3 throughout. Phase segmentation captures changes in objective or work context, while autonomy transitions capture changes in the distribution of control.

There were 41 adjacent phase pairs with different autonomy labels. The most frequent changes were:

| Transition | Count | Interpretation |
|---|---:|---|
| L3 → L2 | 8 | Agent-led work becomes joint planning or shared execution |
| L1 → L3 | 7 | Detailed human direction gives way to agent-led execution or consultation |
| L3 → L4 | 7 | Agent-led work reaches an approval or authorization checkpoint |
| L2 → L3 | 5 | Joint deliberation resolves and the agent resumes the lead |
| L4 → L3 | 5 | Approval is granted and the interaction returns to agent-led work |
| Other directions | 9 | Less common transfers among L1–L4 or insufficient evidence |

The repeated L3↔L4 and L2↔L3 patterns support a stateful view of collaboration: human involvement changes with the local need rather than remaining fixed for an entire session.

## 4. Events associated with autonomy changes

The 41 observed mode-changing boundaries were triggered by:

| Boundary event | Count | Share of mode changes |
|---|---:|---:|
| Approval | 8 | 19.5% |
| Delegation to agent | 4 | 9.8% |
| Joint planning | 4 | 9.8% |
| Task progression | 4 | 9.8% |
| New deliverable | 4 | 9.8% |
| Implementation correction | 3 | 7.3% |
| Takeover | 3 | 7.3% |
| Review feedback | 2 | 4.9% |
| Scope extension | 2 | 4.9% |
| Requirement clarification | 2 | 4.9% |
| Other observed triggers | 5 | 12.2% |

Approval is the clearest recurring transition mechanism. Corrections, planning, delegation, takeover, and changes in task scope also move the collaboration between regimes. This supports modeling the router as a state-dependent policy rather than a single session-level persona classifier.

## 5. Preliminary user-level observations

The cohort does not support strong persona conclusions. Only a few identified users have more than one analyzable session, and 19 analyzable sessions have no user ID.

- `U5`: 3 analyzable sessions, all 3 contain a mode transition; dominant modes are two L3 and one L4.
- `user_48ba8f33`: 5 analyzable sessions, 2 contain a mode transition; dominant modes include L1, L3, and L4.
- `user_d04e2d12`: 2 analyzable sessions, both contain a mode transition and are predominantly L3.
- `user_d275a75a`: 2 analyzable sessions, one contains a mode transition and both are predominantly L3.

These examples indicate possible within-user regularities and differences, but the counts are too small and the cohort too imbalanced to infer stable autonomy preferences.

## 6. Implications for the post-training objective

The pilot supports representing collaboration as a trajectory rather than assigning one fixed label to a session. A router training example can be constructed at each meaningful boundary with:

- recent interaction and tool state as input;
- previous collaboration mode;
- boundary event or trigger;
- next collaboration mode;
- an operational action such as continue autonomously, ask for expertise, request approval, begin joint planning, or yield control.

The observed L3→L4 approval transitions and L3→L2 joint-planning transitions are particularly relevant for training a role-aware router. They correspond to different reasons for involving the human and should not be collapsed into a generic “ask the user” action.

## 7. Data-quality limitations

1. **The cohort is not representative.** It was selected by session-ID order, not stratified sampling. Seventy-five sessions are single-turn or lack an agent response; 49 sessions come from `repo_dfe8c612`, and 35 are associated with user `user_48ba8f33`.
2. **L1 versus L4 was inconsistent under prompt v1.0.0.** The audit flagged five approval phases labeled outside L4. These should be reviewed before using the records as training targets.
3. **One evidence-range error is confirmed.** Session `0148c829-b666-424a-aaa9-11ebefd23a83`, phase 4, cites turn 641 outside its declared range of 642–711.
4. **Task-phase family is absent.** All 213 existing phases have `task_phase_family = null` because these records predate prompt v1.1.0. Work-type analysis therefore cannot yet be reported.
5. **Observed behavior is not necessarily optimal behavior.** These annotations describe how collaboration occurred. Additional outcome and preference signals are needed before treating the next observed mode as an optimal routing action.

## 8. Conclusion

The first 100-session shard provides a positive feasibility signal. In sessions with sufficient interaction evidence, meaningful phases are common and roughly half contain an autonomy-level change. Approval, joint planning, delegation, corrections, and task changes are identifiable transition triggers. The resulting trajectories are suitable raw material for constructing a post-training dataset for a stateful, role-aware collaboration router.

The reported percentages should not be interpreted as SWE-chat population estimates. A representative or purposefully stratified cohort, consistent L1/L4 labeling, and task-phase-family annotation are required before making broader empirical claims or freezing training targets.

## Reproducibility and sources

- Cohort: `analysis_full/cohorts/sonnet_first_100.json`
- Session annotations: `analysis_full/annotations/sessions.jsonl`
- Phase annotations: `analysis_full/annotations/phases.jsonl`
- Transition annotations: `analysis_full/annotations/transitions.jsonl`
- Annotation audit: `analysis_full/reports/sonnet_first_100_audit.json`
- Prompt used for these records: phase-only Sonnet prompt v1.0.0; the current prompt file is v1.1.0 and should not be treated as the exact historical prompt without consulting version metadata.
