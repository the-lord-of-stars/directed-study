# Repeated sessions show user-specific interaction signatures, but project effects remain unresolved

## Executive summary

A cross-session proof of concept examined five identified SWE-chat users across **466 eligible sessions** and **4,733 cleaned human prompts**. Eligibility required at least three cleaned human prompts and two assistant responses. System instructions, skill templates, task notifications, continuation artifacts, and hook text were excluded.

The five users show recurring and substantially different interaction profiles. The clearest signatures concern process governance, review behavior, approval checkpoints, rejection, questioning, and reliance on external evidence. However, three users appear in only one repository and the other two have highly imbalanced repository coverage. The current result supports the existence of stable **user–project interaction signatures**, but it does not yet establish context-independent user personas.

## Users and eligible sessions

- `U3`: 209 sessions, 2 repositories, 1,823 cleaned prompts
- `U5`: 154 sessions, 3 repositories, 908 cleaned prompts
- `U4`: 56 sessions, 1 repository, 372 cleaned prompts
- `U1`: 33 sessions, 1 repository, 1,165 cleaned prompts
- `U2`: 14 sessions, 1 repository, 465 cleaned prompts

The comparison baseline contains 3,042 eligible SWE-chat sessions and 43,245 cleaned prompts.

## Recurring user signatures

### U1: rigorous review and gated execution

Across 33 eligible sessions:

- process control appears in 100.0% of sessions, versus 71.4% in the eligible population;
- review/CI language appears in 100.0%, versus 63.0%;
- approval appears in 97.0%, versus 59.8%;
- rejection appears in 60.6%, versus 13.0%;
- external evidence appears in 81.8%, versus 64.6%;
- questions appear in 90.9%, versus 72.4%.

This user repeatedly structures work around careful review, explicit quality gates, verification, and controlled approval. The pattern is highly consistent, but all eligible sessions belong to one repository, so it may partly reflect the repository's workflow.

### U2: process-governed collaboration with human-side verification

Across 14 eligible sessions:

- process control appears in 100.0%;
- questions appear in 100.0%;
- review/CI and external evidence each appear in 92.9%;
- approval appears in 85.7%;
- security or credential boundaries appear in 50.0%, versus 17.3% in the population.

The recurring pattern is structured planning followed by repeated review, human-run testing, environment feedback, and explicit permission to proceed. Only 14 of this user's many raw sessions satisfy the cleaned multi-turn eligibility rule, and all are from one repository.

### U5: direct visual and runtime iteration

Across 154 eligible sessions:

- failure reports appear in 57.1%, versus 41.2% in the population;
- external evidence appears in 61.7%;
- approval appears in 72.1%;
- questions appear in only 38.3%, versus 72.4%;
- review/CI language appears in only 11.7%, versus 63.0%.

This user more often supplies direct UI/runtime feedback and concrete revisions than formal questions or review-process instructions. The profile is consistent within the dominant repository; the other two repositories contain too few sessions for a strong cross-repository claim.

### U4: preference negotiation and epistemic challenge

Across 56 eligible sessions:

- correction appears in 87.5%;
- questions appear in 75.0%;
- approval appears in 69.6%;
- rejection appears in 21.4%, versus 13.0%;
- process control appears in only 12.5%, versus 71.4%;
- review/CI appears in only 21.4%, versus 63.0%.

The recurring signature is preference negotiation and questioning of feasibility or UX choices rather than formal workflow governance. All eligible sessions come from one repository.

### U3: frequent correction and approval with lower visible process language

Across 209 eligible sessions:

- correction appears in 89.0%;
- approval appears in 74.6%, versus 59.8%;
- questions appear in 68.9%;
- process-control language appears in 43.5%, below the 71.4% population baseline;
- review/CI appears in 45.0%, below 63.0%.

After removing generated workflow templates, this user still shows a recurring correction-and-approval pattern, but the initial impression of unusually high process control becomes much weaker. This demonstrates why automated prompt artifacts must be removed before persona analysis.

## Interpretation

The same interaction signals recur at different rates for different users. This supports the hypothesis that an adaptive agent may benefit from maintaining a user-specific collaboration profile. The most promising profile dimensions are:

- preference for explicit approval checkpoints;
- tendency to govern process and workflow;
- reliance on questions versus direct directives;
- use of external runtime, UI, or CI evidence;
- likelihood of rejection after an unsatisfactory proposal;
- security and credential boundaries.

The present evidence does not justify stable psychological persona labels. A safer term is **interaction signature** or **autonomy preference profile**.

## Limitations

- Repository and user are strongly confounded: three of five users appear in only one repository.
- Keyword-based signals are imperfect even after artifact filtering.
- Session length varies substantially.
- The analysis measures recurring observable behavior, not the user's latent intention.
- Only sessions with at least three cleaned human prompts and two assistant responses were included.
- The current analysis does not control for task type, failure severity, or agent behavior.

## Next test

To distinguish user preference from task context, select users with meaningful activity across at least two repositories, match sessions by task type and interaction length, and test whether within-user behavioral profiles are more similar than between-user profiles. This can be implemented as a user-identification baseline or a mixed-effects model with user and repository as separate effects.
