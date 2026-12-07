// Mode router. Interface: route(input) -> Promise<{ mode, scores, rationale, source }>
//
// input = {
//   task_type, context_event,
//   features: { n_steps, failed_or_skipped_steps, n_outcomes, n_next_options, n_checks,
//               high_severity_checks, n_approvals, has_irreversible_action, asks_user },
//   history: [ { task_type, context_event, recommended_mode, chosen_mode, outcome } ]  // sliding window, newest last
// }
//
// PrefillRouter is the slot for the lightweight model (one LLM prefill + classification head).
// It POSTs `input` to an endpoint and expects { scores: {mode: prob} }. Until that model exists,
// HeuristicRouter stands in and is also the fallback when the endpoint is unreachable.

// Autonomy levels follow the user-role framework (operator → observer).
// A level fixes WHO holds control; a mode is HOW the user interacts at that level.
export const LEVELS = [
  { id: "L1", role: "Operator", desc: "You drive; the agent runs what you tell it", modes: ["command"] },
  { id: "L2", role: "Collaborator", desc: "You and the agent share the work", modes: ["workflow"] },
  { id: "L3", role: "Consultant", desc: "The agent leads and asks for your input", modes: ["dialog", "selection"] },
  { id: "L4", role: "Approver", desc: "The agent works; you verify and approve", modes: ["checking", "approval"] },
  { id: "L5", role: "Observer", desc: "The agent runs on its own; you can stop it", modes: ["monitor"] },
];
export const MODES = LEVELS.flatMap((l) => l.modes);
export const LEVEL_OF = Object.fromEntries(LEVELS.flatMap((l) => l.modes.map((m) => [m, l.id])));

export const MODE_LABELS = {
  command: "Command",
  workflow: "Workflow",
  dialog: "Dialog",
  selection: "Selection",
  checking: "Checking",
  approval: "Approval",
  monitor: "Monitor",
};

const uniform = () => Object.fromEntries(MODES.map((m) => [m, 1]));

// Task-based defaults (cold start).
const CONTEXT_PRIOR = {
  user_directed:       { command: 4, workflow: 1.5, dialog: 1, selection: 0.3, checking: 0.5, approval: 0.5, monitor: 0.1 },
  test_failure:        { command: 0.3, workflow: 1, dialog: 1, selection: 0.5, checking: 4, approval: 0.5, monitor: 0.3 },
  large_change:        { command: 0.5, workflow: 4, dialog: 1, selection: 0.5, checking: 2, approval: 1, monitor: 0.2 },
  design_choice:       { command: 0.3, workflow: 1, dialog: 1.5, selection: 4, checking: 0.5, approval: 0.5, monitor: 0.1 },
  consequential_action:{ command: 0.5, workflow: 0.5, dialog: 0.5, selection: 0.5, checking: 1.5, approval: 4, monitor: 0.1 },
  ambiguous_request:   { command: 0.5, workflow: 0.5, dialog: 4, selection: 2, checking: 0.5, approval: 0.3, monitor: 0.1 },
  routine_progress:    { command: 0.2, workflow: 0.5, dialog: 1, selection: 0.3, checking: 0.8, approval: 0.5, monitor: 4 },
};

// Features come from the turn's channels; golden_items is never read here.
export function extractFeatures(turn) {
  const nodes = turn.trace?.nodes || [];
  return {
    n_steps: nodes.length,
    failed_or_skipped_steps: nodes.filter((n) => n.status === "failed" || n.status === "skipped").length,
    n_outcomes: (turn.outcomes || []).length,
    n_next_options: (turn.next_options || []).length,
    n_checks: (turn.checks || []).length,
    high_severity_checks: (turn.checks || []).filter((c) => c.severity === "high").length,
    n_approvals: (turn.approvals || []).length,
    has_irreversible_action: (turn.approvals || []).some((a) => a.reversible === false),
    asks_user: (turn.messages || []).some((m) => m.asks_user),
  };
}

function normalize(s) {
  const z = Object.values(s).reduce((a, b) => a + b, 0) || 1;
  return Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v / z]));
}

export class HeuristicRouter {
  constructor({ window = 10, decay = 0.85 } = {}) {
    this.window = window;
    this.decay = decay;
    this.name = "heuristic";
  }

  async route(input) {
    const rationale = [];
    // 1. Task/context prior
    const prior = { ...(CONTEXT_PRIOR[input.context_event] || uniform()) };
    rationale.push(`Default for "${input.context_event.replace("_", " ")}"`);

    // 2. Content features
    const f = input.features;
    if (f.n_next_options >= 2) { prior.selection += 1.5; rationale.push(`${f.n_next_options} options for next step`); }
    if (f.n_approvals > 0) { prior.approval += 1.5; rationale.push(`${f.n_approvals} action(s) need approval`); }
    if (f.has_irreversible_action) { prior.approval += 1; prior.checking += 1; rationale.push("irreversible action"); }
    if (f.n_steps >= 6) { prior.workflow += 1.5; rationale.push(`${f.n_steps}-step trace`); }
    if (f.high_severity_checks > 0) { prior.checking += 1; rationale.push(`${f.high_severity_checks} high-severity check(s)`); }
    if (f.failed_or_skipped_steps > 0) { prior.checking += 0.5; prior.workflow += 0.5; }
    if (f.asks_user) { prior.dialog += 0.5; prior.monitor *= 0.3; }
    // L5 needs positive evidence that nothing requires the user: no approvals, no high-severity checks, no questions.
    if (!f.n_approvals && !f.high_severity_checks && !f.asks_user) { prior.monitor += 1; rationale.push("nothing needs your input"); }
    if (f.has_irreversible_action || f.high_severity_checks) prior.monitor *= 0.2;
    const priorDist = normalize(prior);

    // 3. Personal history (sliding window, recency-decayed, same task type weighted higher)
    const hist = (input.history || []).slice(-this.window);
    const personal = Object.fromEntries(MODES.map((m) => [m, 0]));
    let nEff = 0;
    hist.forEach((r, i) => {
      const age = hist.length - 1 - i;
      let w = Math.pow(this.decay, age) * (r.task_type === input.task_type ? 1 : 0.3);
      if (r.outcome === "corrected") w *= 0.5; // chosen mode still needed fixing: weaker evidence
      if (r.outcome === "took_over") w *= 0.3;
      personal[r.chosen_mode] += w;
      nEff += w;
    });

    let scores = priorDist;
    if (nEff > 0) {
      const alpha = Math.min(0.7, nEff / (nEff + 2));
      const pDist = normalize(personal);
      scores = Object.fromEntries(MODES.map((m) => [m, (1 - alpha) * priorDist[m] + alpha * pDist[m]]));
      const same = hist.filter((r) => r.task_type === input.task_type);
      if (same.length) {
        const counts = {};
        same.forEach((r) => (counts[r.chosen_mode] = (counts[r.chosen_mode] || 0) + 1));
        const [topMode, topN] = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
        rationale.push(`you chose ${MODE_LABELS[topMode]} in ${topN} of your last ${same.length} ${input.task_type.replace("_", " ")} tasks`);
      }
      rationale.push(`personalization weight ${(alpha * 100).toFixed(0)}%`);
    } else {
      rationale.push("no personal history yet");
    }

    const mode = Object.entries(scores).sort((a, b) => b[1] - a[1])[0][0];
    return { mode, scores, rationale, source: this.name };
  }
}

export class PrefillRouter {
  constructor({ endpoint, fallback }) {
    this.endpoint = endpoint;
    this.fallback = fallback;
    this.name = "prefill";
  }

  async route(input) {
    try {
      const res = await fetch(this.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const { scores } = await res.json();
      const norm = normalize(Object.fromEntries(MODES.map((m) => [m, scores?.[m] ?? 0])));
      const mode = Object.entries(norm).sort((a, b) => b[1] - a[1])[0][0];
      return { mode, scores: norm, rationale: ["prefill model"], source: this.name };
    } catch (e) {
      const out = await this.fallback.route(input);
      out.rationale.unshift(`prefill endpoint unavailable (${e.message}); heuristic fallback`);
      out.source = "heuristic-fallback";
      return out;
    }
  }
}
