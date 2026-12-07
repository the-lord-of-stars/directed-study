// One renderer per mode. Each reads a DIFFERENT channel of the AgentTurn:
//   dialog    → messages            (what the agent says)
//   workflow  → trace.nodes         (how the work was done; click a node for details)
//   selection → outcomes + next_options (what has been produced; what to do next)
//   checking  → checks              (claims to verify, each with evidence)
//   approval  → approvals           (consequential actions waiting for go/no-go)
// Signature: render(turn, api) → { el, explicit: Set<id> }
//   api.log(kind, target, value) records an interaction event.
//   api.state is a per-turn object that survives mode switches within the turn.

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...children) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  children.flat().forEach((c) => c != null && el.append(c instanceof Node ? c : document.createTextNode(String(c))));
  return el;
}
const badge = (text, kind = "") => h("span", { class: `badge ${kind}` }, text);
const pretty = (x) => String(x).replace(/_/g, " ");

function diffBlock(diff) {
  return h("pre", { class: "diff" }, ...diff.split("\n").map((line) =>
    h("span", { class: line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "" }, line + "\n")));
}

function nodeDetail(node, { compact = false } = {}) {
  const d = node.detail || {};
  return h("div", { class: "node-detail" },
    d.text ? h("p", {}, d.text) : null,
    d.files?.length ? h("div", { class: "kv" }, h("span", {}, "Files"), h("code", {}, d.files.join(", "))) : null,
    d.command ? h("div", { class: "kv" }, h("span", {}, "Command"), h("code", {}, d.command)) : null,
    d.output ? h("pre", { class: compact ? "out compact" : "out" }, d.output) : null,
    d.diff ? diffBlock(d.diff) : null);
}

// ====================================================================== Dialog
function renderDialog(turn, api) {
  const st = (api.state.dialog ??= { replies: [] });
  const chat = h("div", { class: "chat" });
  const draw = () => chat.replaceChildren(
    ...turn.messages.map((m) => h("div", { class: `bubble ${m.role}` }, m.text)),
    ...st.replies.map((r) => h("div", { class: "bubble user" }, r)));
  draw();
  const input = h("textarea", { rows: 2, placeholder: "Reply to the agent…" });
  const send = () => {
    const v = input.value.trim();
    if (!v) return;
    st.replies.push(v); api.log("reply", null, v); input.value = ""; draw();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  return {
    el: h("div", { class: "mode dialog" }, chat, h("div", { class: "composer" }, input, h("button", { class: "primary", onclick: send }, "Send"))),
    explicit: new Set(),
  };
}

// ==================================================================== Workflow
const NODE_W = 210, NODE_H = 62, COL_GAP = 28, ROW_GAP = 44, PAD = 28;
const KIND_ICON = { read: "R", edit: "E", run: "▶", test: "T", decide: "◆", ask: "?", plan: "P" };

function layout(nodes) {
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const depth = {};
  const d = (id) => depth[id] ??= (byId[id].deps?.length ? 1 + Math.max(...byId[id].deps.filter((x) => byId[x]).map(d)) : 0);
  nodes.forEach((n) => d(n.id));
  // Top-to-bottom: depth → row, siblings side by side and centered on the widest row.
  const rows = {};
  nodes.forEach((n) => (rows[depth[n.id]] ??= []).push(n.id));
  const maxW = Math.max(...Object.values(rows).map((r) => r.length));
  const pos = {};
  for (const [r, ids] of Object.entries(rows)) {
    const offset = ((maxW - ids.length) * (NODE_W + COL_GAP)) / 2;
    ids.forEach((id, i) => (pos[id] = { x: PAD + offset + i * (NODE_W + COL_GAP), y: PAD + r * (NODE_H + ROW_GAP) }));
  }
  return pos;
}

function renderWorkflow(turn, api) {
  const nodes = turn.trace.nodes;
  const st = (api.state.workflow ??= { pos: layout(nodes), selected: null, flagged: {}, claimed: {} });
  const svg = s("svg", { class: "graph" });
  const edgeLayer = s("g", {});
  const nodeLayer = s("g", {});
  svg.append(s("defs", {}, s("marker", { id: "arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" },
    s("path", { d: "M0,0 L10,5 L0,10 z", class: "arrowhead" }))), edgeLayer, nodeLayer);
  const panel = h("aside", { class: "node-panel" });

  const resize = () => {
    const xs = Object.values(st.pos);
    svg.setAttribute("width", Math.max(...xs.map((p) => p.x)) + NODE_W + PAD);
    svg.setAttribute("height", Math.max(...xs.map((p) => p.y)) + NODE_H + PAD);
  };
  const drawEdges = () => {
    edgeLayer.replaceChildren(...nodes.flatMap((n) => (n.deps || []).filter((d) => st.pos[d]).map((d) => {
      const a = st.pos[d], b = st.pos[n.id];
      const x1 = a.x + NODE_W / 2, y1 = a.y + NODE_H, x2 = b.x + NODE_W / 2, y2 = b.y, my = (y1 + y2) / 2;
      return s("path", { d: `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2 - 2}`, class: "edge", "marker-end": "url(#arrow)" });
    })));
  };
  const drawPanel = () => {
    const n = nodes.find((x) => x.id === st.selected);
    if (!n) { panel.replaceChildren(h("p", { class: "muted" }, "Click a step to see what was done. Take over any unfinished step with “I’ll do this step”; drag steps to rearrange.")); return; }
    const deps = (n.deps || []).map((d) => nodes.find((x) => x.id === d)?.label).filter(Boolean);
    const note = h("input", { type: "text", placeholder: "Comment on this step" });
    panel.replaceChildren(
      h("div", { class: "panel-head" }, badge(pretty(n.kind)), badge(pretty(n.status), `st-${n.status}`), badge(st.claimed[n.id] ? "owner: you" : "owner: agent", st.claimed[n.id] ? "info" : ""), st.flagged[n.id] ? badge("flagged", "bad") : null),
      h("h3", {}, n.label),
      deps.length ? h("div", { class: "muted" }, "After: " + deps.join(", ")) : null,
      nodeDetail(n),
      h("div", { class: "row" },
        n.status !== "done" ? h("button", { class: st.claimed[n.id] ? "" : "primary", onclick: () => { st.claimed[n.id] = !st.claimed[n.id]; api.log(st.claimed[n.id] ? "claim_step" : "release_step", n.id, null); drawNodes(); drawPanel(); } }, st.claimed[n.id] ? "Give back to agent" : "I'll do this step") : null,
        h("button", { onclick: () => { st.flagged[n.id] = !st.flagged[n.id]; api.log(st.flagged[n.id] ? "flag" : "unflag", n.id, null); drawNodes(); drawPanel(); } }, st.flagged[n.id] ? "Unflag" : "Flag step"),
        n.status === "failed" || n.status === "skipped" ? h("button", { onclick: () => api.log("request_rerun", n.id, null) }, "Ask agent to re-run") : null),
      h("div", { class: "row" }, note, h("button", { onclick: () => { if (note.value.trim()) { api.log("comment", n.id, note.value.trim()); note.value = ""; } } }, "Send")));
  };
  const drawNodes = () => {
    nodeLayer.replaceChildren(...nodes.map((n) => {
      const p = st.pos[n.id];
      const label = n.label.length > 22 ? n.label.slice(0, 21) + "…" : n.label;
      const g = s("g", { class: `node st-${n.status} ${st.selected === n.id ? "selected" : ""} ${st.flagged[n.id] ? "flagged" : ""} ${st.claimed[n.id] ? "claimed" : ""}`, transform: `translate(${p.x},${p.y})`, tabindex: "0", role: "button", "aria-label": n.label },
        s("rect", { width: NODE_W, height: NODE_H, rx: 12 }),
        s("rect", { x: 0, y: 12, width: 3, height: NODE_H - 24, rx: 1.5, class: "bar" }),
        s("rect", { x: 14, y: NODE_H / 2 - 14, width: 28, height: 28, rx: 8, class: "kind-dot" }),
        s("text", { x: 28, y: NODE_H / 2 + 4, class: "kind-icon", "text-anchor": "middle" }, KIND_ICON[n.kind] || "•"),
        s("text", { x: 52, y: 26, class: "node-label" }, label),
        s("text", { x: 52, y: 44, class: "node-status" }, pretty(n.status) + (st.claimed[n.id] ? " · you" : "")));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter") select(n.id); });
      g.addEventListener("pointerdown", (e) => startDrag(e, n.id, g));
      return g;
    }));
  };
  const select = (id) => { st.selected = id; api.log("open_node", id, null); drawNodes(); drawPanel(); };
  const startDrag = (e, id, g) => {
    e.preventDefault();
    const start = { x: e.clientX, y: e.clientY, px: st.pos[id].x, py: st.pos[id].y };
    let moved = false;
    const move = (ev) => {
      const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
      st.pos[id] = { x: Math.max(0, start.px + dx), y: Math.max(0, start.py + dy) };
      g.setAttribute("transform", `translate(${st.pos[id].x},${st.pos[id].y})`);
      drawEdges();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      resize();
      if (moved) api.log("move_node", id, null); else select(id);
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };

  resize(); drawEdges(); drawNodes(); drawPanel();
  const legend = h("div", { class: "legend" }, ...["done", "running", "failed", "skipped", "blocked", "pending"].map((x) => h("span", { class: `lg st-${x}` }, pretty(x))));
  return {
    el: h("div", { class: "mode workflow" }, legend, h("div", { class: "workflow-grid" }, h("div", { class: "graph-wrap" }, svg), panel)),
    explicit: new Set(nodes.map((n) => n.id)),
  };
}

// =================================================================== Selection
function renderSelection(turn, api) {
  const st = (api.state.selection ??= { keep: {}, next: null });
  const outcomes = h("div", { class: "outcomes" });
  const drawOutcomes = () => outcomes.replaceChildren(...turn.outcomes.map((o) => {
    const v = st.keep[o.id] ?? "keep";
    const set = (val) => { st.keep[o.id] = val; api.log(val === "redo" ? "redo_outcome" : "keep_outcome", o.id, null); drawOutcomes(); };
    return h("div", { class: `outcome ${v === "redo" ? "redo" : ""}` },
      h("div", { class: "outcome-head" }, badge(pretty(o.status), `os-${o.status}`), h("strong", {}, o.title)),
      o.detail ? h("div", { class: "muted" }, o.detail) : null,
      h("div", { class: "seg" },
        h("button", { class: v === "keep" ? "on" : "", onclick: () => set("keep") }, "Keep"),
        h("button", { class: v === "redo" ? "on" : "", onclick: () => set("redo") }, "Redo")));
  }));
  drawOutcomes();

  const opts = h("div", { class: "options" });
  const drawOpts = () => opts.replaceChildren(...(turn.next_options || []).map((o) =>
    h("button", { class: `option ${st.next === o.id ? "picked" : ""}`, onclick: () => { st.next = o.id; api.log("select_next", o.id, o.label); drawOpts(); } },
      h("div", { class: "option-label" }, o.label, o.recommended ? badge("agent suggests", "info") : null),
      o.pros ? h("div", { class: "pro" }, "+ " + o.pros) : null,
      o.cons ? h("div", { class: "con" }, "− " + o.cons) : null)));
  drawOpts();

  const explicit = new Set([...turn.outcomes.map((o) => o.id), ...(turn.next_options || []).map((o) => o.id)]);
  return {
    el: h("div", { class: "mode selection" },
      h("h3", {}, "Done so far"), outcomes,
      turn.next_options?.length ? [h("h3", {}, "What next?"), opts,
        h("div", { class: "row" }, h("button", { class: "primary", onclick: () => api.log("confirm_selection", null, { next: st.next, redo: Object.keys(st.keep).filter((k) => st.keep[k] === "redo") }) }, "Continue with this"))] : null),
    explicit,
  };
}

// ==================================================================== Checking
function renderChecking(turn, api) {
  const st = (api.state.checking ??= { status: {}, open: null });
  const root = h("div", { class: "mode checking" });
  const rank = { high: 0, medium: 1, low: 2 };
  const items = [...turn.checks].sort((a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3));

  const drawList = () => {
    const done = items.filter((c) => st.status[c.id]).length;
    root.replaceChildren(
      h("div", { class: "progress-row" }, h("strong", {}, `${done} / ${items.length} reviewed`),
        h("div", { class: "progress" }, h("div", { class: "bar", style: `width:${items.length ? (100 * done) / items.length : 0}%` }))),
      h("ul", { class: "checks" }, ...items.map((c) =>
        h("li", {}, h("button", { class: "check-row", onclick: () => { st.open = c.id; api.log("open_check", c.id, null); drawDetail(); } },
          h("span", { class: `dot sev-${c.severity || "low"}` }),
          h("span", { class: "check-title" }, c.title),
          badge(pretty(c.kind)),
          h("span", { class: `check-status ${st.status[c.id] || ""}` }, st.status[c.id] || "to review"),
          h("span", { class: "chev" }, "›"))))));
  };
  const drawDetail = () => {
    const c = items.find((x) => x.id === st.open);
    const related = (c.node_ids || []).map((id) => turn.trace.nodes.find((n) => n.id === id)).filter(Boolean);
    const note = h("textarea", { rows: 2, placeholder: "Optional note for the agent" });
    const decide = (v) => { st.status[c.id] = v; api.log(v === "confirmed" ? "confirm" : "flag", c.id, note.value.trim() || null); st.open = null; drawList(); };
    root.replaceChildren(
      h("button", { class: "link", onclick: () => { st.open = null; drawList(); } }, "‹ All checks"),
      h("div", { class: "panel-head" }, badge(pretty(c.kind)), c.severity ? badge(`${c.severity} severity`, c.severity === "high" ? "warn" : "") : null),
      h("h3", {}, c.title),
      c.evidence ? h("div", { class: "evidence" }, h("div", { class: "card-kicker" }, "Evidence"), c.evidence) : null,
      related.length ? h("div", {}, h("div", { class: "card-kicker" }, "Where it comes from"),
        ...related.map((n) => h("div", { class: "related" }, h("strong", {}, n.label), nodeDetail(n, { compact: true })))) : null,
      note,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => decide("confirmed") }, "Confirm"),
        h("button", { class: "danger", onclick: () => decide("flagged") }, "Flag")));
  };
  st.open ? drawDetail() : drawList();
  return { el: root, explicit: new Set(items.map((c) => c.id)) };
}

// ==================================================================== Approval
function renderApproval(turn, api) {
  const st = (api.state.approval ??= { status: {} });
  const gates = turn.approvals.length ? turn.approvals
    : [{ id: "__continue__", action: "Let the agent continue", kind: "run", reversible: true, why: "Nothing in this turn needs approval." }];
  const wrap = h("div", {});
  const draw = () => wrap.replaceChildren(...gates.map((g) => {
    const v = st.status[g.id];
    const set = (val) => { st.status[g.id] = val; api.log(val === "approved" ? "approve" : "reject", g.id, null); draw(); };
    return h("div", { class: `gate ${g.reversible === false ? "irreversible" : ""} ${v || ""}` },
      h("div", { class: "gate-main" },
        h("div", {}, badge(pretty(g.kind)), g.reversible === false ? badge("irreversible", "warn") : null),
        h("code", { class: "gate-action" }, g.action),
        g.why ? h("div", { class: "muted" }, g.why) : null,
        g.impact ? h("div", { class: "impact" }, "Impact: ", g.impact) : null),
      h("div", { class: "gate-tools" },
        v ? h("span", { class: `check-status ${v}` }, v) : null,
        h("button", { class: "primary", onclick: () => set("approved") }, "Approve"),
        h("button", { onclick: () => set("rejected") }, "Reject")));
  }));
  draw();
  return {
    el: h("div", { class: "mode approval" }, h("h3", {}, "Waiting for your decision"), wrap),
    explicit: new Set(turn.approvals.map((a) => a.id)),
  };
}

// ============================================================ Command (L1 Operator)
// The user drives step by step. The agent runs only the step (or command) the user names.
function renderCommand(turn, api) {
  const nodes = turn.trace.nodes;
  const st = (api.state.command ??= { ran: {}, console: [] });
  const statusOf = (n) => st.ran[n.id] || n.status;
  const list = h("ol", { class: "cmd-steps" });
  const consoleEl = h("div", { class: "console", role: "log", "aria-live": "polite" });

  const drawConsole = () => {
    consoleEl.replaceChildren(...(st.console.length ? st.console : [{ kind: "hint", text: "Nothing run yet. Pick a step or type an instruction." }])
      .map((l) => h("div", { class: `line ${l.kind}` }, l.text)));
    consoleEl.scrollTop = consoleEl.scrollHeight;
  };
  const run = (n) => {
    st.ran[n.id] = "done";
    st.console.push({ kind: "cmd", text: `$ ${n.detail?.command || n.label}` });
    st.console.push({ kind: "out", text: n.detail?.output || n.detail?.diff || n.detail?.text || "ok" });
    api.log("run_step", n.id, null);
    drawList(); drawConsole();
  };
  const drawList = () => list.replaceChildren(...nodes.map((n, i) => {
    const status = statusOf(n);
    return h("li", { class: `cmd-step st-${status}` },
      h("span", { class: "cmd-num" }, i + 1),
      h("div", { class: "cmd-body" },
        h("div", { class: "cmd-label" }, n.label),
        n.detail?.command ? h("code", { class: "cmd-code" }, n.detail.command) : n.detail?.files?.length ? h("code", { class: "cmd-code" }, n.detail.files.join(", ")) : null),
      h("span", { class: `badge st-${status}` }, pretty(status)),
      h("button", { class: "small", disabled: status === "done", onclick: () => run(n) }, status === "done" ? "Done" : "Run"));
  }));

  const input = h("input", { type: "text", placeholder: "Tell the agent exactly what to run or change…", "aria-label": "Instruction" });
  const send = () => {
    const v = input.value.trim();
    if (!v) return;
    st.console.push({ kind: "you", text: `you › ${v}` });
    st.console.push({ kind: "out", text: "agent › running exactly that, nothing else." });
    api.log("instruct", null, v);
    input.value = ""; drawConsole();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });

  drawList(); drawConsole();
  return {
    el: h("div", { class: "mode command" },
      h("div", { class: "mode-banner" }, h("strong", {}, "You're driving."), " The agent runs only the step or instruction you give it."),
      h("div", { class: "command-grid" },
        h("section", {}, h("h3", {}, "Steps"), list),
        h("section", {}, h("h3", {}, "Console"), consoleEl,
          h("div", { class: "composer slim" }, input, h("button", { class: "primary", onclick: send }, "Run")))),
    ),
    explicit: new Set(nodes.map((n) => n.id)),
  };
}

// ============================================================ Monitor (L5 Observer)
// The agent runs on its own. The user sees a live feed and can pause or stop; a summary appears at the end.
function renderMonitor(turn, api) {
  const nodes = turn.trace.nodes;
  const st = (api.state.monitor ??= { i: 0, paused: false, stopped: false, timer: null });
  if (st.timer) { clearInterval(st.timer); st.timer = null; }
  const root = h("div", { class: "mode monitor" });

  const draw = () => {
    const done = st.i >= nodes.length;
    const pct = Math.round((100 * st.i) / nodes.length);
    const state = st.stopped ? "Stopped by you" : done ? "Finished" : st.paused ? "Paused" : "Running on its own";
    root.replaceChildren(
      h("div", { class: `monitor-head ${st.stopped ? "stopped" : done ? "finished" : st.paused ? "paused" : "running"}` },
        h("span", { class: "pulse", "aria-hidden": "true" }),
        h("div", { class: "monitor-state" }, h("strong", {}, state), h("span", { class: "muted" }, `${Math.min(st.i, nodes.length)} of ${nodes.length} steps`)),
        h("div", { class: "monitor-tools" },
          !done && !st.stopped ? h("button", { onclick: () => { st.paused = !st.paused; api.log(st.paused ? "pause" : "resume", null, null); draw(); } }, st.paused ? "Resume" : "Pause") : null,
          !done && !st.stopped ? h("button", { class: "danger", onclick: () => { st.stopped = true; api.log("stop_request", nodes[st.i]?.id ?? null, null); draw(); } }, "Stop") : null)),
      h("div", { class: "progress big" }, h("div", { class: "bar", style: `width:${pct}%` })),
      h("ol", { class: "feed" }, ...nodes.slice(0, st.i).map((n) =>
        h("li", { class: `st-${n.status}` }, h("span", { class: "feed-dot" }), h("span", { class: "feed-label" }, n.label), h("span", { class: "feed-status" }, pretty(n.status))))
        .concat(!done && !st.stopped && !st.paused ? [h("li", { class: "st-running ghost" }, h("span", { class: "feed-dot" }), h("span", { class: "feed-label" }, nodes[st.i].label), h("span", { class: "feed-status" }, "running…"))] : [])),
      done || st.stopped ? h("section", { class: "summary" }, h("h3", {}, st.stopped ? "Where it stopped" : "Summary"),
        ...turn.outcomes.map((o) => h("div", { class: "summary-row" }, h("span", { class: `badge os-${o.status}` }, pretty(o.status)), h("span", {}, o.title)))) : h("span", {}));
  };
  const tick = () => {
    if (st.paused || st.stopped) return;
    if (st.i < nodes.length) { st.i++; draw(); }
    if (st.i >= nodes.length) { clearInterval(st.timer); st.timer = null; api.log("auto_complete", null, null); }
  };
  draw();
  if (st.i < nodes.length && !st.stopped) st.timer = setInterval(() => { if (!root.isConnected) { clearInterval(st.timer); st.timer = null; return; } tick(); }, 900);
  return { el: root, explicit: new Set(turn.outcomes.map((o) => o.id)) };
}

export const RENDERERS = {
  command: renderCommand, workflow: renderWorkflow, dialog: renderDialog, selection: renderSelection,
  checking: renderChecking, approval: renderApproval, monitor: renderMonitor,
};
