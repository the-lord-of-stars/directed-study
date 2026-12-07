# Meaningful collaboration phases are identifiable in the 24-session SWE-chat pilot

## Executive summary

This proof-of-concept converted 24 interaction-rich SWE-chat sessions into **109 collaboration phases**. Every selected session contained at least two interpretable task phases, and **22 of 24 sessions contained at least one change in observed autonomy mode**. The median session contained four phases, with a range of two to nine.

These results support continuing the research idea: real coding-agent logs contain enough evidence to identify local task phases, changes in user involvement, boundary events, and agent response strategies. The findings remain provisional because the sample was intentionally interaction-rich and the phase boundaries were produced through one LLM-assisted coding pass rather than independent human annotation.

## Research question

**Can meaningful collaboration phases, human-role changes, and events associated with those changes be identified from real sessions?**

The pilot examined four signals:

1. collaboration mode;
2. changes in human involvement;
3. events at phase or mode boundaries;
4. agent responses following human intervention.

## Data and method

The sample contains 24 SWE-chat sessions and 278 real human prompts. System messages, continuation artifacts, and long tool traces were removed or compressed. A new phase was created when the local task goal, division of work, verification context, or approval state changed. Fixed-length segmentation was not used.

Each phase records:

- start and end turns;
- task phase;
- observed autonomy mode;
- boundary event;
- agent response strategy;
- human and agent evidence;
- confidence.

The labels use Feng, McDonald, and Zhang's framework as an analytical lens. Because the original framework describes system-level design, the phase labels are called **observed autonomy modes**, not autonomy certifications.

## Phase-level results

- **109 phases across 24 sessions**
- **Median: 4 phases per session**
- **Range: 2–9 phases per session**
- **24/24 sessions contained multiple meaningful task phases**
- **22/24 sessions contained at least one observed autonomy-mode transition**
- **64 total mode-transition boundaries**
- **94 phases were coded with high confidence; 15 with medium confidence**

Phase counts by observed mode:

- L1 Operator-like: 15 phases
- L2 Collaborator: 12 phases
- L3 Consultant: 62 phases
- L4 Approver: 20 phases
- L5 Observer: 0 phases

These counts describe annotated segments, not time spent in each mode. Phases have unequal lengths.

## Most common transition-associated events

Approval was the clearest recurring boundary: **19 of the 64 mode-transition boundaries** were coded as approval. These included permission to proceed, commit, push, and pull-request creation.

Other recurring transition-associated events included:

- external review feedback: 5 boundaries;
- joint planning: 4;
- user-supplied implementation plans: 4;
- external failure: 4;
- scope extension: 4;
- shared execution: 2;
- CI failure: 2.

The remaining categories occurred once or twice and should be consolidated before larger-scale analysis.

## Illustrative trajectories

### Agent-led work, joint design, and approval

Session `632d0956-2a3b-416a-a1cd-f79c86987767` was segmented as:

`L1 plan-directed implementation → L3 deployment adaptation → L3 security review → L2 joint architecture design → L4 architecture authorization`

The key L2 boundary was the user's request to think through architecture options together. The subsequent “Let's do it” created an L4 approval checkpoint.

### Consultation, approval, and renewed consultation

Session `6c4daa34-f968-416f-a5ec-7bf4a15ee0d8` was segmented as:

`L3 implementation → L3 rejection/rollback → L4 commit authorization → L3 CI remediation`

This case shows that approval can be a temporary checkpoint: a later CI failure returns the interaction to consultation and repair.

### Genuine shared execution

Session `ses_331b97956ffeOFjrpl1iaJnkcc` contains a clear L2 episode. The human explicitly took over the review tool and later ran deployment commands while the agent repaired findings and guided testing. This is stronger evidence of collaboration than ordinary message-based feedback.

## Interpretation

The pilot supports three claims:

1. **Task phases are visible in real logs.** Planning, implementation, external verification, debugging, joint deliberation, and approval can be separated using turn-level evidence.
2. **Collaboration mode can change within a session.** Many sessions alternate between agent-led consultation and brief collaboration, operator-like direction, or approval checkpoints.
3. **Interaction events and autonomy modes must remain separate.** A correction does not automatically imply L1, approval does not imply takeover, and temporary silence does not imply L5.

## Limitations

- The 24 sessions were selected for rich interaction; 24/24 multi-phase sessions is not a population estimate.
- One LLM-assisted coding pass produced the boundaries and labels. The results establish feasibility, not annotation reliability.
- Applying a system-level autonomy framework to within-session phases is an extension of the original framework.
- Historical logs show observed agent actions and subsequent user responses. They do not establish the causally optimal agent action.
- Boundary categories are still too granular and need consolidation before statistical modeling.

## Next decision

The idea has enough signal to proceed. The next smallest step is to review the 15 medium-confidence phases and a small stratified set of high-confidence transitions. After corrections, the phase schema can be tested on a small CollabSkill sample or used to define a baseline prediction task: given the interaction history, predict whether the next mode is L1, L2, L3, or L4 and which collaboration action the agent should take.
