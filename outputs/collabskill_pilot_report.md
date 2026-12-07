# CollabSkill Pilot: Phase-Level Autonomy Modes and Transitions

## Research question

Can meaningful collaboration phases, changes in the human's role, and events associated with those changes be identified in CollabSkill using the same L1–L5 autonomy framework applied to SWE-chat?

## Pilot result

Yes, provisionally. The 16-session diversity sample contains **45 meaningful phases**. **12 of 16 sessions** contain more than one meaningful task phase, and **11 of 16 sessions** contain at least one change in observed autonomy mode. Across the sample, there are **18 L-level transition boundaries**.

This supports the feasibility claim needed at the discovery stage: CollabSkill is not only a collection of single, static delegation patterns. Many sessions show observable movement between agent-led work, user consultation, shared work, and user-controlled execution.

## Phase distribution

| Observed autonomy mode | Phases | Sessions containing the mode |
|---|---:|---:|
| L1 Operator | 4 | 3 |
| L2 Collaborator | 2 | 2 |
| L3 Consultant | 25 | 12 |
| L4 Approver | 14 | 13 |
| L5 Observer | 0 | 0 |
| **Total** | **45** | — |

L3 and L4 dominate the pilot. A common pattern is **L4 → L3**: the agent begins with relatively independent execution, then user feedback, questions, or requested revisions move the interaction into consultation. No phase provides evidence of strict L5 Observer behavior. User silence during agent execution is insufficient evidence for L5.

## What triggers transitions

The 18 transition boundaries are associated most often with a **new deliverable** (5 boundaries) or **approval** (2). Other observed triggers occur once each: epistemic correction, artifact feedback, expert feedback, joint planning, a user-supplied plan, implementation correction, an added constraint, external-information handoff, quality feedback, external failure, and expert contribution.

Compared with the SWE-chat pilot, CollabSkill transitions are especially visible around new artifacts and deliverables, iterative refinement, expert feedback, challenges to assumptions, and the handoff of external information.

## Illustrative trajectories

- **`ddae117a-35dc-4240-8ee5-05e9f4f19c0f`**: L4 autonomous workforce analysis → L3 summary and artifact revisions → L4 board-style approval checkpoint → L3 PDF production.
- **`b7bb938b-f669-47f5-9715-ab586a01f744`**: L1 workspace setup → L2 joint editorial planning → L1 user-specified outline → L3 correction and refinement.
- **`4425b5ab-a85e-45d9-9920-5ca7afe3b142`**: L4 autonomous clinical analysis → L3 questions and challenges → L2 expert synthesis → L3 script request.

These cases show that a session-level label would hide changes in how control and expertise are distributed during the task.

## Interpretation

The result supports using CollabSkill as a second environment for the behavior-discovery study. The useful target is the phase transition: what happened immediately before the human role changed, and how the agent responded afterward. The next study can compare whether similar transition mechanisms appear in both SWE-chat and CollabSkill despite their different task and interface settings.

## Limitations

- The sample was selected for diversity and interaction richness, so the percentages are not prevalence estimates for all CollabSkill sessions.
- Labels come from one LLM-assisted coding pass and require manual audit.
- The original L1–L5 framework describes system-level autonomy. Applying it to phases is an analytical extension.
- The pilot establishes identifiability, not annotation reliability, causal effects, or the optimal agent response.
