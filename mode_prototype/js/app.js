import { SCENARIOS as ALL_SCENARIOS, PLAN } from "./scenarios.js";
import { MODES, MODE_LABELS, LEVELS, LEVEL_OF, HeuristicRouter, PrefillRouter, extractFeatures } from "./router.js";

// Subtasks in the planner's order.
const SCENARIOS = PLAN.subtasks.map((id) => ALL_SCENARIOS.find((s) => s.id === id));
import { RENDERERS, h } from "./renderers.js";

const STORE_KEY = "mode_prototype_v1";
const $ = (id) => document.getElementById(id);

// ---------- persistence (per-browser convenience only) ----------
function load() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch { return {}; }
}
function save() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(store)); } catch { /* storage unavailable */ }
}
const store = load();
store.users ??= {};
store.userId ??= "user_A";
store.routerKind ??= "heuristic";
store.endpoint ??= "http://localhost:8000/route";
store.window ??= 10;

const user = () => (store.users[store.userId] ??= { history: [], events: [] });

// ---------- state ----------
const state = { scenarioIdx: 0, rec: null, mode: null, turnId: null, turnEvents: [], explicit: new Set(), viewState: {}, planRecs: {} };

function routerInput(turn) {
  return {
    task_type: turn.task_type,
    context_event: turn.context_event,
    features: extractFeatures(turn),
    history: user().history.slice(-Number(store.window)).map(({ task_type, context_event, recommended_mode, chosen_mode, outcome }) =>
      ({ task_type, context_event, recommended_mode, chosen_mode, outcome })),
  };
}

// The planner view in the rail shows the router's level for every subtask.
async function routeAll() {
  const r = makeRouter();
  for (const t of SCENARIOS) state.planRecs[t.id] = (await r.route(routerInput(t))).mode;
  drawSide();
}

function makeRouter() {
  const heuristic = new HeuristicRouter({ window: Number(store.window) });
  return store.routerKind === "prefill" ? new PrefillRouter({ endpoint: store.endpoint, fallback: heuristic }) : heuristic;
}

function log(kind, target, value) {
  const ev = { t: new Date().toISOString(), user_id: store.userId, turn_id: state.turnId,
    scenario_id: SCENARIOS[state.scenarioIdx].id, mode: state.mode, kind, target, value };
  state.turnEvents.push(ev);
  user().events.push(ev);
  save();
  drawLog();
}

// ---------- turn lifecycle ----------
async function startTurn(idx) {
  state.scenarioIdx = idx;
  const resp = SCENARIOS[idx];
  state.turnId = `${store.userId}-${Date.now()}`;
  state.turnEvents = [];
  if (state.viewState.monitor?.timer) clearInterval(state.viewState.monitor.timer);
  state.viewState = {};
  state.rec = await makeRouter().route(routerInput(resp));
  state.planRecs[resp.id] = state.rec.mode;
  state.mode = state.rec.mode;
  log("recommend", null, { mode: state.rec.mode, source: state.rec.source, scores: state.rec.scores });
  drawAll();
}

function switchMode(m) {
  if (m === state.mode) return;
  log("switch_mode", null, { from: state.mode, to: m });
  state.mode = m;
  drawAll();
}

function inferOutcome() {
  const kinds = state.turnEvents.map((e) => e.kind);
  if (kinds.includes("take_over")) return "took_over";
  if (kinds.some((k) => ["flag", "reject", "redo_outcome", "request_rerun"].includes(k))) return "corrected";
  return "smooth";
}

function finishTurn() {
  const resp = SCENARIOS[state.scenarioIdx];
  const outcome = inferOutcome();
  const record = {
    turn_id: state.turnId, t: new Date().toISOString(), user_id: store.userId, scenario_id: resp.id,
    task_type: resp.task_type, context_event: resp.context_event,
    recommended_mode: state.rec.mode, chosen_mode: state.mode, outcome,
    router: state.rec.source, surfacing: surfacing(resp),
  };
  user().history.push(record);
  log("finish_turn", null, { outcome });
  save();
  startTurn((state.scenarioIdx + 1) % SCENARIOS.length).then(routeAll);
}

// Golden-item surfacing for the current mode. A golden item is "explicit" if any element carrying it
// is shown as its own element in this mode; "mentioned" if it only appears in dialog prose.
function surfacing(turn) {
  const g = turn.golden_items || [];
  const mentioned = new Set(state.mode === "dialog" ? turn.messages.flatMap((m) => m.mentions || []) : []);
  const explicit = g.filter((x) => x.ids.some((id) => state.explicit.has(id)));
  const prose = g.filter((x) => !explicit.includes(x) && mentioned.has(x.id));
  const missing = g.filter((x) => !explicit.includes(x) && !prose.includes(x));
  return { golden: g.length, explicit: explicit.length, mentioned: prose.length,
    recall: g.length ? explicit.length / g.length : null,
    explicit_items: explicit.map((x) => x.label), mentioned_items: prose.map((x) => x.label), missing_items: missing.map((x) => x.label) };
}

// ---------- drawing ----------
function drawAll() {
  drawTabs();
  drawMain();
  drawSide();
  drawLog();
}

const MODE_ICON = { command: "⌨", workflow: "⑂", dialog: "💬", selection: "▦", checking: "☑", approval: "⏻", monitor: "◉" };
const MODE_HINT = { command: "You run each step", workflow: "Share the steps", dialog: "Talk it through", selection: "Results & next move",
  checking: "Verify claims", approval: "Go / no-go", monitor: "Runs on its own" };

function drawTabs() {
  $("tabs").replaceChildren(...LEVELS.map((lv) => {
    const recLevel = LEVEL_OF[state.rec.mode] === lv.id;
    return h("div", { class: `level ${LEVEL_OF[state.mode] === lv.id ? "active" : ""} ${recLevel ? "recommended" : ""}`, role: "group", "aria-label": `${lv.id} ${lv.role}` },
      h("div", { class: "level-head", title: lv.desc }, h("span", { class: "level-id" }, lv.id), h("span", { class: "level-role" }, lv.role)),
      h("div", { class: "level-modes" }, ...lv.modes.map((m) => {
        const pct = Math.round((state.rec.scores[m] || 0) * 100);
        const rec = m === state.rec.mode;
        return h("button", { class: `tab ${m === state.mode ? "active" : ""} ${rec ? "recommended" : ""}`, onclick: () => switchMode(m), role: "tab", "aria-selected": m === state.mode, title: `${MODE_LABELS[m]}: ${MODE_HINT[m]}` },
          h("span", { class: "tab-icon", "aria-hidden": "true" }, MODE_ICON[m]),
          h("span", { class: "tab-text" }, h("span", { class: "tab-label" }, MODE_LABELS[m]), h("span", { class: "tab-hint" }, rec ? `★ ${pct}%` : `${pct}%`)));
      })));
  }));
  const lv = LEVELS.find((l) => l.id === LEVEL_OF[state.rec.mode]);
  const open = $("why").open;
  $("why").replaceChildren(
    h("summary", {}, h("span", { class: "spark" }, "★"), " Recommended ", h("strong", {}, `${lv.id} ${lv.role} · ${MODE_LABELS[state.rec.mode]}`), h("span", { class: "why-link" }, "why?")),
    h("ul", {}, h("li", {}, lv.desc), ...state.rec.rationale.map((r) => h("li", {}, r))));
  $("why").open = open;
}

function drawMain() {
  const resp = SCENARIOS[state.scenarioIdx];
  $("turn-title").textContent = resp.title;
  $("turn-meta").textContent = `${resp.task_type.replace("_", " ")} · ${resp.context_event.replace("_", " ")}`;
  $("turn-summary").textContent = resp.summary;
  const { el, explicit } = RENDERERS[state.mode](resp, { log, state: state.viewState });
  state.explicit = explicit;
  $("stage").replaceChildren(el);
}

function drawSide() {
  // scenario list
  $("plan-goal").textContent = PLAN.goal;
  $("scenarios").replaceChildren(...SCENARIOS.map((s, i) => {
    const m = i === state.scenarioIdx ? state.mode : state.planRecs[s.id];
    const done = user().history.some((r) => r.scenario_id === s.id);
    return h("li", {}, h("button", { class: `${i === state.scenarioIdx ? "current" : ""} ${done ? "done" : ""}`, onclick: () => startTurn(i) },
      h("span", { class: "sc-num" }, done ? "✓" : i + 1),
      h("span", { class: "sc-main" }, h("span", { class: "sc-title" }, s.title),
        m ? h("span", { class: `sc-level lv-${LEVEL_OF[m]}` }, `${LEVEL_OF[m]} · ${MODE_LABELS[m]}`) : h("span", { class: "sc-type" }, "routing…"))));
  }));

  // surfacing panel
  const s = surfacing(SCENARIOS[state.scenarioIdx]);
  const list = (label, items, cls) => items.length ? h("div", { class: `surf ${cls}` }, h("span", {}, label), h("ul", {}, ...items.map((x) => h("li", {}, x)))) : null;
  $("surfacing").replaceChildren(...[
    h("div", { class: "metric" }, h("span", { class: "big" }, `${s.explicit}/${s.golden}`), " shown as their own element"),
    list("Shown", s.explicit_items, "ok"),
    list("Only in text", s.mentioned_items, "mid"),
    list("Not shown in this mode", s.missing_items, "no"),
  ].filter(Boolean));

  // history
  const hist = user().history.slice(-Number(store.window));
  const n = user().history.length;
  const accepted = user().history.filter((r) => r.recommended_mode === r.chosen_mode);
  const effective = accepted.filter((r) => r.outcome === "smooth");
  $("stats").textContent = n ? `${n} turns · accepted ${Math.round(100 * accepted.length / n)}% · effective ${Math.round(100 * effective.length / n)}%` : "No turns yet";
  $("history").replaceChildren(...hist.slice().reverse().map((r) =>
    h("tr", {}, h("td", {}, r.task_type.replace("_", " ")), h("td", {}, MODE_LABELS[r.recommended_mode]),
      h("td", { class: r.chosen_mode !== r.recommended_mode ? "switched" : "" }, MODE_LABELS[r.chosen_mode]), h("td", {}, r.outcome))));
}

function drawLog() {
  $("log").replaceChildren(...state.turnEvents.slice(-8).reverse().map((e) =>
    h("li", {}, h("code", {}, e.kind), e.target ? ` ${e.target}` : "", e.value != null && typeof e.value !== "object" ? ` = ${e.value}` : "")));
}

// ---------- controls ----------
function exportJsonl() {
  const u = user();
  const lines = [
    ...u.history.map((r) => JSON.stringify({ record: "turn", ...r })),
    ...u.events.map((e) => JSON.stringify({ record: "event", ...e })),
  ].join("\n");
  const a = h("a", { href: URL.createObjectURL(new Blob([lines], { type: "application/jsonl" })), download: `${store.userId}_mode_log.jsonl` });
  document.body.append(a); a.click(); a.remove();
}

function initControls() {
  const research = $("research"), toggle = $("toggle-research");
  const setResearch = (on) => { research.hidden = !on; toggle.setAttribute("aria-pressed", on); document.body.classList.toggle("with-research", on); store.research = on; save(); };
  setResearch(!!store.research);
  toggle.addEventListener("click", () => setResearch(research.hidden));

  const userInput = $("user-id");
  userInput.value = store.userId;
  userInput.addEventListener("change", () => { store.userId = userInput.value.trim() || "user_A"; save(); startTurn(state.scenarioIdx); });

  const routerSel = $("router-kind");
  routerSel.value = store.routerKind;
  const endpoint = $("endpoint");
  endpoint.value = store.endpoint;
  const syncEndpoint = () => (endpoint.parentElement.hidden = store.routerKind !== "prefill");
  syncEndpoint();
  routerSel.addEventListener("change", () => { store.routerKind = routerSel.value; save(); syncEndpoint(); startTurn(state.scenarioIdx); });
  endpoint.addEventListener("change", () => { store.endpoint = endpoint.value.trim(); save(); startTurn(state.scenarioIdx); });

  const win = $("window");
  win.value = store.window;
  win.addEventListener("change", () => { store.window = Math.max(1, Number(win.value) || 10); save(); startTurn(state.scenarioIdx); });

  $("finish").addEventListener("click", finishTurn);
  $("takeover").addEventListener("click", () => log("take_over", null, null));
  $("export").addEventListener("click", exportJsonl);
  $("reset").addEventListener("click", () => {
    if (!confirm(`Clear history for ${store.userId}?`)) return;
    store.users[store.userId] = { history: [], events: [] }; save(); startTurn(0);
  });
}

initControls();
startTurn(0).then(routeAll);
