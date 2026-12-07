# Collaboration Mode Prototype

A clickable prototype of a planner-driven collaboration system. A planner splits a task into subtasks. For each subtask, a router picks an **autonomy level** (who holds control) and a **UI mode** (how the user interacts at that level). The user can switch to any other level or mode at any time, and each finished subtask is added to the user's history window, so later recommendations become personalized.

```
User task ─► Planner ─► subtasks
                          │
     each subtask: task type + context + history window ─► Router ─► level + mode
                          │
              user accepts / switches ─► history record ─► next recommendation
```

## Run

From the `analyze/` folder:

```bash
python3 -m http.server 8765 --directory mode_prototype
```

Then open http://localhost:8765. There is no build step and there are no dependencies.

## Autonomy levels and modes

Levels follow the user-role framework for agent autonomy (operator, collaborator, consultant, approver, observer). The level fixes who holds control; the mode is the interaction surface at that level. **Each mode reads a different part of the turn, so each shows different information.**

| Level | User role | Mode | Reads | What the user sees and does |
|---|---|---|---|---|
| **L1** | Operator | **Command** | `trace.nodes` | Step list and a console. The agent runs only the step or instruction the user gives it. |
| **L2** | Collaborator | **Workflow** | `trace.nodes` | Node graph of the process. Click a node to see what it did; claim a step ("I'll do this step") or give it back; flag, comment, drag. |
| **L3** | Consultant | **Dialog** | `messages` | Chat with the agent. |
| | | **Selection** | `outcomes`, `next_options` | What has been produced (Keep / Redo) and the next direction to pick. |
| **L4** | Approver | **Checking** | `checks` | List of claims to verify; open one to see evidence and source steps; Confirm or Flag. |
| | | **Approval** | `approvals` | Consequential actions with impact and reversibility; Approve or Reject. |
| **L5** | Observer | **Monitor** | `trace.nodes`, `outcomes` | Live activity feed while the agent runs on its own; Pause or Stop only; summary at the end. |

The router only recommends L5 when there is positive evidence that nothing needs the user: no approvals, no high-severity checks and no open questions. It is penalized for irreversible actions.

Per-subtask view state (opened node, claimed steps, check decisions, selections, approvals, monitor progress) is kept when you switch modes within a subtask.

## Planner demo

`js/scenarios.js` defines `PLAN`: one goal ("Get release 2.3 out the door") split into seven subtasks. The heuristic router assigns all five levels across them:

| # | Subtask | Recommended |
|---|---|---|
| 1 | "Make the export better" | L3 · Dialog |
| 2 | Fix failing date-parsing test | L4 · Checking |
| 3 | Refactor authentication module | L2 · Workflow |
| 4 | Add caching to product search | L3 · Selection |
| 5 | Update changelog and API docs | L5 · Monitor |
| 6 | Investigate payment errors in production | L1 · Command |
| 7 | Ship release 2.3 | L4 · Approval |

The left rail shows each subtask's level and mode. Finished subtasks get a ✓.

## Abstract structure: `AgentTurn`

Defined in `schema/agent_turn.schema.json`. A turn has **one channel per view**, so the information differs by design:

```
AgentTurn
├─ task_type, context_event, summary           → router input
├─ messages[]      {role, text, asks_user, mentions}      → Dialog
├─ trace.nodes[]   {label, kind, status, deps, detail{text, files, command, output, diff}} → Workflow
├─ outcomes[]      {title, status, detail, node_ids}      → Selection
├─ next_options[]  {label, pros, cons, recommended}       → Selection
├─ checks[]        {kind, title, evidence, severity, node_ids} → Checking
├─ approvals[]     {action, kind, reversible, why, impact} → Approval
└─ golden_items[]  {label, ids[]}                          → evaluation only
```

`node_ids` link outcomes and checks back to trace steps. Checking uses these links to show where a claim comes from.

**Golden items** are pieces of information the user must learn. Each lists the ids of every element that carries it, possibly in several channels. The left panel shows, for the current view, which golden items appear as their own element, which appear only in chat text (`mentions`), and which are not shown at all. For example, in the release turn Dialog shows 0/3 golden items as their own element, Approval 2/3 and Checking 3/3. The missing backup is not visible in Dialog at all.

## Router contract (for the prefill model)

Select **Prefill model** in the top bar and set the endpoint. The app POSTs:

```json
{
  "task_type": "refactor",
  "context_event": "large_change",
  "features": { "n_steps": 8, "failed_or_skipped_steps": 0, "n_outcomes": 3, "n_next_options": 3,
                "n_checks": 3, "high_severity_checks": 2, "n_approvals": 1,
                "has_irreversible_action": false, "asks_user": true },
  "history": [
    { "task_type": "refactor", "context_event": "large_change",
      "recommended_mode": "workflow", "chosen_mode": "checking", "outcome": "smooth" }
  ]
}
```

It expects `{"scores": {"command": 0.02, "workflow": 0.6, "dialog": 0.1, "selection": 0.05, "checking": 0.15, "approval": 0.05, "monitor": 0.03}}`; the level follows from the mode. If the endpoint fails, the heuristic router is used and the rationale says so. `golden_items` is never sent to the router. The heuristic router combines a task/context prior, features of the turn, and the recency-weighted history window.

## Logged data

**Export JSONL** writes two record types for the current user:

- `turn`: `task_type`, `context_event`, `recommended_mode`, `chosen_mode`, `outcome` (`smooth` / `corrected` / `took_over`, inferred from that turn's events), `router`, `surfacing`
- `event`: every interaction (`recommend`, `switch_mode`, `open_node`, `flag`, `confirm`, `open_check`, `keep_outcome`, `redo_outcome`, `select_next`, `approve`, `reject`, `reply`, `comment`, `request_rerun`, `take_over`, …)

History lives in the browser's `localStorage` per user id. It is for demos only, not durable storage.

## Files

| File | Role |
|---|---|
| `schema/agent_turn.schema.json` | Abstract turn structure |
| `js/scenarios.js` | `PLAN` and seven synthetic subtasks |
| `js/renderers.js` | The seven mode views |
| `js/router.js` | Levels, modes, heuristic router and prefill-endpoint router |
| `js/app.js` | App shell: routing, switching, logging, history, surfacing panel, export |

## Not implemented yet

- A real coding agent producing `AgentTurn` objects. The scenarios are static mock data.
- The prefill router model (only its endpoint contract exists).
- The user simulator and golden-item questioning.
