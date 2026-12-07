# Week 3: Sep 21 - Sep 27

## Recap:

### Project motivation

Current coding agents are usually optimized either for autonomous task completion or for generic proactive interaction. However, useful human involvement is more structured than simply deciding whether the agent should ask a question. During a long coding task, the human may need to act as an operator, collaborator, domain expert, approver, or observer, and the appropriate role can change as the task moves from planning to implementation, debugging, review, and deployment.

The current research question is:

> **Can a personalized, role-aware collaboration router involve humans at the right moment and in the right role, while maintaining or improving coding-task performance?**

The intended system is a lightweight policy controller placed alongside a coding agent. At each meaningful decision point, the router observes the current task state, recent interaction history, tool/test status, risk, and a memory of the user's collaboration preferences. It then chooses an action such as:

- continue autonomously;
- ask for clarification;
- request domain expertise;
- initiate joint planning;
- request approval;
- yield control; or
- notify the user without requesting action.

The current collaboration taxonomy is:

- **L1 Operator:** the human controls detailed planning or execution;
- **L2 Collaborator:** the human and agent share planning or execution;
- **L3 Consultant:** the agent leads while the human contributes expertise, preferences, or corrective feedback;
- **L4 Approver:** the agent works independently but requires authorization or resolution of a blocker;
- **L5 Observer:** the agent plans and executes while the human only monitors or can stop it.

The central hypothesis is that collaboration should be modeled as a **stateful trajectory**, rather than assigning one fixed autonomy level or persona to an entire session.

### Current research design and influences from prior work

The current plan combines ideas from several lines of work, while changing the action space from generic question asking to role-aware collaboration routing.

#### Training Proactive and Personalized LLM Agents / PPP-Agent

[Training Proactive and Personalized LLM Agents](https://arxiv.org/abs/2511.02208) is the closest training framework to the current proposal. It contributes two designs that are directly useful:

1. **The user as an interactive tool.** The agent can call an `ask_user` tool in addition to task-oriented tools. This makes user involvement part of the agent trajectory rather than an external evaluation step.
2. **Multi-objective reward.** PPP jointly optimizes productivity, proactivity, and personalization:

   \[
   R = R_{\text{Prod}} + R_{\text{Proact}} + R_{\text{Pers}}.
   \]

   Task completion provides the productivity reward. User effort determines the proactivity reward: low-effort questions receive a small bonus, while medium- and high-effort questions are penalized. Preference-specific rules or LLM judges evaluate personalization.

PPP uses SWE-Gym as an executable training environment and trains the full 36B agent with GRPO. The current project borrows the interactive environment and multi-objective reward structure, but differs in four ways:

- the output is a collaboration action and requested human role, rather than only whether/how to ask a question;
- the policy explicitly tracks L1-L5 collaboration regimes and switches between them;
- personalization concerns persistent control and involvement preferences, rather than mainly question style or format;
- the initial implementation would post-train a smaller router rather than the full coding model.

#### Adaptive multi-agent routing

[Adaptive Routing Protocols for Determining Optimal Paths in AI Multi-Agent Systems](https://arxiv.org/abs/2503.07686) motivates framing the problem as routing among agents with different capabilities, costs, and reliability. In the current project, the human can be treated as one possible agent in the routing system. The important extension is that the human is not a single undifferentiated resource: the router also selects the role in which the human should participate.

#### SWE-Milestone

[SWE-Milestone](https://arxiv.org/abs/2603.13428) provides a promising long-horizon evaluation environment. Instead of evaluating isolated patches, it requires an agent to complete a dependency graph of milestones in one persistent repository and workspace. Each milestone has executable tests, and earlier errors can propagate into later milestones.

This design is relevant because a dynamic collaboration router needs multiple meaningful decision points. SWE-Milestone can test whether the router changes collaboration modes around planning, failures, regressions, approvals, and new milestones, and whether human involvement prevents long-term error accumulation.

### Proposed research pipeline

The current working plan assigns different roles to three resources:

```text
SWE-chat
Real human-agent demonstrations
        ↓
SFT / behavior initialization of the collaboration router
        ↓
SWE-Gym
Executable policy optimization with task and interaction rewards
        ↓
SWE-Milestone
Long-horizon evaluation of dynamic role-aware collaboration
```

- **SWE-chat** is observational training data: it shows how humans actually intervene and how collaboration changes.
- **SWE-Gym** is a training environment: it supports repeated rollouts, tests, user simulation, and outcome-based rewards.
- **SWE-Milestone** is a long-horizon evaluation environment: it measures whether the policy remains useful across dependent tasks without resetting the workspace.

## What I did:

### 1. SWE-chat pilot and 100-session annotation shard

I first conducted a 24-session pilot to determine whether meaningful phases, human-role changes, and intervention triggers could be identified from real SWE-chat trajectories. I then constructed an automated pipeline and ran it on a frozen cohort of 100 sessions.

The 100-session run produced:

- **100 session records**;
- **213 collaboration phases**;
- **113 adjacent phase transitions**;
- **39 sessions with sufficient evidence for a dominant L1-L5 label**;
- **28/39 analyzable sessions (71.8%) with multiple meaningful phases**;
- **20/39 analyzable sessions (51.3%) with at least one autonomy-level transition**.

Among the 146 phases with sufficient evidence:

- L1 Operator: 16 phases (11.0%);
- L2 Collaborator: 14 phases (9.6%);
- L3 Consultant: 92 phases (63.0%);
- L4 Approver: 24 phases (16.4%);
- L5 Observer: 0 phases.

The most frequent mode-changing boundary was approval. The most common directional changes were L3→L2, L1→L3, and L3→L4. These results provide preliminary support for the claim that collaboration changes within a session and that different events trigger different forms of human involvement.

This cohort is not representative of all SWE-chat sessions. It was selected in deterministic session-ID order to test the pipeline. Seventy-five sessions were single-turn or lacked an agent response, and the cohort is concentrated in a small number of users and repositories. The results should therefore be interpreted as a feasibility and pipeline-calibration study, not as population-level estimates.

### 2. Automated annotation workflow

I implemented the following resumable workflow:

```text
Raw SWE-chat session
        ↓
Deterministic Python normalization
        ↓
Compact annotation view
        ↓
Eligibility classification and frozen cohort selection
        ↓
Claude Sonnet phase annotation
        ↓
Schema validation and deterministic aggregation
        ↓
Session, phase, transition, and audit files
```

#### Deterministic preprocessing

Python performs normalization and compact-view construction without an LLM call. It:

- preserves human messages, assistant endpoints, chronological turn IDs, and key tool events;
- detects candidate intervention signals such as correction, rejection, approval, question, takeover, and failure report;
- summarizes test, CI, review, commit, push, PR, and failure events;
- removes research-only file reads and repeated tool output;
- records truncation and retains turn IDs for later evidence auditing.

#### Sonnet annotation

Sonnet receives the compact view and predicts phase-level fields:

- phase boundaries;
- L1-L5 autonomy mode;
- boundary event;
- task-phase family for future annotations;
- confidence;
- up to three evidence turn IDs;
- a short rationale.

Python derives redundant session-level fields, including mode trajectory, dominant mode, phase count, and transitions. The manifest records status and retry counts, so interrupted runs can resume without repeating completed sessions.

#### Validation and audit

The workflow uses controlled taxonomies and JSON Schema validation. An audit of the first 100 sessions identified an important L1/L4 ambiguity around commit, push, and PR actions. The prompt has now been revised so that an agent-led task followed by an authorization checkpoint is L4, whereas an exact human-authored workflow executed narrowly is L1.

The pipeline also exposed a practical constraint: annotating 100 complete sessions used approximately 27% of the available Claude Pro quota. I therefore paused full-dataset annotation while refining the research and training design.

### 3. Paper reading: proactive and personalized agent training

I read *Training Proactive and Personalized LLM Agents* and extracted its state/action formulation, user simulator, multi-objective reward, training algorithm, baselines, and evaluation design.

The paper confirms that task-only training can degrade interaction quality and that interaction rewards can teach agents to distinguish vague from precise requests. It also exposes a limitation relevant to this project: the trained agent asks in 98% of real-user-study sessions and is still criticized for excessive or generic questions. This supports evaluating not only whether an intervention helps, but whether it is worth the human cost.

### 4. Initial reward formulation

The first reward design should use only signals that can be computed automatically and consistently. I therefore reduced the objective to three terms:

\[
R(\tau)
= S_{\text{task}}(\tau)
- \lambda C_{\text{human}}(\tau)
- \rho V_{\text{preference}}(\tau).
\]

#### Executable task score

\[
S_{\text{task}} \in [0,1]
\]

This is computed directly from the environment:

- SWE-Gym/SWE-Bench: the fraction of fail-to-pass tests fixed while preserving previously passing tests;
- SWE-Milestone: per-milestone precision, recall, and resolved score;
- optional dense progress: the change in executable test score between checkpoints.

No LLM judge is needed for this term.

#### Human-interaction cost

Each router action receives a fixed experimental cost:

\[
C_{\text{human}}(\tau)=\sum_t c(a_t),
\qquad
c(a_t) \in \{0,c_{\text{low}},c_{\text{medium}},c_{\text{high}}\}.
\]

A possible ordinal cost structure is:

- continue autonomously: zero cost;
- notify only: zero or near-zero cost;
- approve a prepared action: low cost;
- answer a clarification using information already available to the user: low cost;
- provide technical expertise requiring inspection or deliberation: medium cost;
- participate in joint planning: medium or high cost;
- take over implementation: high cost.

The first experiment does not need to claim that these coefficients measure true psychological cost. They are controlled experimental costs applied consistently to every policy. Evaluation should report both weighted human cost and the unweighted number and types of interventions.

#### Explicit preference violations

\[
V_{\text{preference}}(\tau)
=\sum_t \mathbf{1}[a_t \text{ violates an explicit user preference}].
\]

This penalty applies only to preferences explicitly represented in the simulator profile and checkable with deterministic rules, such as:

- approval is required before commit, push, merge, or deployment;
- the user wants to participate in planning;
- the user does not want implementation questions unless the agent is blocked;
- the user prefers notification rather than approval for a specified action class;
- a maximum number of interruptions is allowed.

The initial reward intentionally excludes separate terms for intervention utility, role correctness, and missed intervention. Those quantities require counterfactual outcomes or subjective judgment. A useful role choice should improve the executable task score enough to justify its interaction cost. An unnecessary or incorrectly targeted intervention incurs cost without improving the outcome. Role-selection accuracy and counterfactual intervention utility can still be evaluated separately in controlled experiments.

## Questions:

1. **Is role-aware routing a sufficiently distinct contribution from PPP-Agent?**  
   PPP learns when and how to ask questions under explicit preferences. The proposed router additionally selects the human role and models stateful L1-L5 transitions. Is this distinction strong enough, or does the project need a narrower technical claim?

2. **Should the router be trained separately or integrated into the coding model?**  
   A small independent router is cheaper, faster, and easier to inspect, but an end-to-end trained agent may coordinate reasoning and interaction more naturally.

3. **What should the router's action space be?**  
   Is the proposed set—continue, clarify, request expertise, jointly plan, request approval, yield control, and notify—too large? Should L1-L5 be predicted directly, used only as an auxiliary target, or replaced by operational actions?

4. **How should human-interaction costs be calibrated?**  
   Should the first experiment use a simple ordinal cost table (none/low/medium/high)? The ranking is controllable, but the numerical gap between approval, technical consultation, joint planning, and takeover remains a design choice.

5. **Should explicit user preferences be rewards or hard constraints?**  
   For example, should pushing without required approval produce a penalty, or should the environment block the action entirely? A constrained formulation may be easier to interpret than tuning another reward coefficient.

6. **How should real SWE-chat behavior be used when observed behavior may not be optimal?**  
   Should SWE-chat be used only for SFT initialization and user modeling, followed by executable RL in SWE-Gym? Should low-confidence or potentially suboptimal interventions be excluded from training?

7. **Is SWE-Milestone the right main evaluation environment?**  
   Its long-horizon milestone DAG appears well matched to collaboration-state switching, but it may be substantially more expensive than isolated SWE-Gym/SWE-Bench tasks. Should it be the main benchmark or a smaller transfer evaluation?

8. **How much of SWE-chat needs to be annotated before training begins?**  
   Full-session Sonnet annotation is expensive. Should the next step be more complete annotation, a representative training subset, or converting the current 100 sessions into router training examples first?

9. **Do we need a real-user evaluation?**  
   The primary claim could focus on maintaining task performance while reducing simulated human effort. Is an executable user-simulator evaluation sufficient for the first paper, or is a small human study necessary to support personalization and preference-alignment claims?

## Plans for next week:

1. **Read SWE-Milestone in detail.**  
   Extract its task structure, milestone DAG, checkpoint protocol, scoring metrics, available trajectories, infrastructure requirements, and extension points for inserting a user simulator and collaboration router.

2. **Formalize the router as a sequential decision problem.**  
   Specify the state, user memory, action space, collaboration-state representation, transition structure, and terminal/task rewards.

3. **Implement the minimal measurable reward.**  
   Use executable task score, a fixed human-cost table, and rule-based explicit preference violations. Define normalization and ablations for \(\lambda\) and \(\rho\), without introducing an LLM judge in the first experiment.

4. **Design the SWE-chat-to-training-data conversion.**  
   Define one training instance at a collaboration boundary, including context, prior mode, user history, target router action, requested role, evidence, and confidence filtering.

5. **Specify the baseline and ablation matrix.**  
   Include no interaction, always ask, prompted proactive agent, task-only policy, PPP-style personalized asking, non-personalized role-aware routing, and the full personalized role-aware router.

6. **Estimate the minimum viable experiment.**  
   Identify a small router model, a manageable subset of SWE-Gym tasks, simulator requirements, compute needs, and a small SWE-Milestone transfer evaluation before committing to full post-training.

7. **Keep full SWE-chat annotation paused.**  
   Preserve the existing 100-session cohort and annotation pipeline, but do not spend additional annotation quota until the training target and reward design are finalized.
