# Paper-aligned analysis of 24 interaction-rich SWE-chat sessions

## Executive summary

Using Feng, McDonald, and Zhang's five-level framework strictly changes the interpretation of the pilot. The levels describe how an agent is designed to operate relative to user involvement; they are not direct synonyms for correction, approval, or temporary silence.

- The dominant observed mode is **L3 (User as Consultant) in 21 of 24 sessions**.
- **Two sessions are predominantly L2, and four sessions contain meaningful L2 collaboration**, where human and agent jointly plan or execute work.
- **One session is predominantly L1-like**, because the user supplies detailed workflow planning and invokes a specified subtask.
- **Ten sessions contain an L4 approval checkpoint**, typically commit, push, PR, or permission to proceed. None is predominantly L4 across the full session.
- **No session provides evidence of strict L5 Observer behavior.** Temporary user silence does not qualify: L5 requires no ordinary means for user input or trajectory change.

## What changed from the first interpretation

A precise implementation correction is not automatically L1 Operator. When the agent still plans and performs the modification while the user provides feedback through messages, the interaction is consistent with L3 Consultant. Likewise, commit and PR commands are usually L4 approval events, not takeover. Genuine takeover requires actual transfer of execution, as when a user states that they will run the review tool themselves.

## Implication for the research idea

The proof of concept still supports adaptive collaboration, but the learning target should distinguish two layers:

1. **Paper-defined autonomy mode:** who plans, who executes, what intervention mechanisms exist, and why the agent seeks the user.
2. **Observed intervention event:** correction, failure report, preference input, rejection, approval, or takeover.

The useful prediction problem is therefore not “map every user message to one of five levels.” It is “infer the current interaction mode and decide whether the agent should collaborate, consult, request approval, or continue autonomously.”

## Scope limitation

This sample was deliberately selected for interaction richness. Mode counts describe these 24 sessions only. They do not estimate the distribution of autonomy levels in SWE-chat. The paper's levels describe system-level design; applying them to phases is an analytical extension and should be named `observed autonomy mode`, not an autonomy certification.
