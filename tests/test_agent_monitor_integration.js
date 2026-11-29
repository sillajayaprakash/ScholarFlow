"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "agent_monitor.html"), "utf8");
const scriptMatch = html.match(/<script id="agent-monitor-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "agent monitor integration script must exist");
const integrationScript = scriptMatch[1];

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.parentNode = null;
    this.className = "";
    this.style = {};
    this.hidden = false;
    this.disabled = false;
    this.title = "";
    this.type = "";
    this.href = "";
    this.id = "";
    this.attributes = {};
    this.listeners = {};
    this._text = "";
  }

  get firstChild() {
    return this.children[0] || null;
  }

  get lastChild() {
    return this.children[this.children.length - 1] || null;
  }

  get textContent() {
    return this._text + this.children.map((child) => child.textContent).join("");
  }

  set textContent(value) {
    this.children = [];
    this._text = value == null ? "" : String(value);
  }

  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    return child;
  }

  insertBefore(child, ref) {
    child.parentNode = this;
    const idx = ref ? this.children.indexOf(ref) : -1;
    if (idx >= 0) this.children.splice(idx, 0, child);
    else this.children.push(child);
    return child;
  }

  removeChild(child) {
    this.children = this.children.filter((item) => item !== child);
    child.parentNode = null;
    return child;
  }

  addEventListener(type, handler) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(handler);
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }

  removeAttribute(name) {
    delete this.attributes[name];
  }

  getAttribute(name) {
    return this.attributes[name];
  }

  querySelectorAll() {
    return [];
  }

  click() {
    (this.listeners.click || []).forEach((handler) => handler({ target: this }));
  }
}

function setup(api) {
  const elements = new Map();
  const document = {
    readyState: "loading",
    createElement(tagName) {
      return new FakeElement(tagName);
    },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new FakeElement("div"));
      return elements.get(id);
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
  };
  const window = {
    ScholarFlowAPI: api,
    location: { href: "" },
    open() {},
  };
  const context = {
    window,
    document,
    console,
    setTimeout,
    clearTimeout,
    AbortController,
    URLSearchParams,
  };
  vm.createContext(context);
  vm.runInContext(integrationScript, context);

  return {
    window,
    document,
    element(id) {
      if (!elements.has(id)) elements.set(id, new FakeElement("div"));
      return elements.get(id);
    },
  };
}

function apiMock(overrides = {}) {
  return {
    getAgentStatus: async () => ({ status: "IDLE", current_step: "Ready", is_busy: false, metrics: {}, logs: [] }),
    runDiscovery: async () => ({ status: "COMPLETED", papers_fetched: 3, papers_saved: 2, duplicates_skipped: 1, uncertain_flagged: 0, errors: [] }),
    runAnalysis: async () => ({ status: "COMPLETED", analyses_completed: 2, errors: [] }),
    runWeeklyBrief: async () => ({ status: "COMPLETED", errors: [] }),
    stopAgent: async () => ({ status: "STOPPED", message: "ok" }),
    resetAgent: async () => ({ status: "RECOVERED", message: "ok" }),
    ...overrides,
  };
}

function status(overrides = {}) {
  return {
    status: "RUNNING",
    current_step: "AI Paper Analysis",
    is_busy: true,
    metrics: { papers_fetched: 4, papers_saved: 2, duplicates_skipped: 1, analyses_completed: 1, errors: [] },
    logs: [
      { id: 1, run_id: "r1", event_type: "search", tool_name: "arxiv", message: "query", status: "success", created_at: "2026-11-28T10:00:00Z", duration_ms: 100 },
    ],
    ...overrides,
  };
}

test("agent monitor loads api.js before app.js and uses no unsafe HTML rendering", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="agent-main"'));
  assert.ok(html.includes('id="agent-kpi-grid"'));
  assert.ok(!integrationScript.includes("innerHTML"));
});

test("initial loading state is visible then clears", async () => {
  let resolveStatus;
  const pending = new Promise((resolve) => {
    resolveStatus = resolve;
  });
  const h = setup(apiMock({ getAgentStatus: () => pending }));

  const result = h.window.ScholarFlowAgentMonitor.loadStatus();
  assert.match(h.element("agent-status-text").textContent, /Loading/);
  assert.match(h.element("agent-main").textContent, /Loading agent status/);

  resolveStatus(status());
  await result;
  assert.match(h.element("agent-status-text").textContent, /Running/);
});

test("successful status rendering shows real metrics and logs", async () => {
  const h = setup(apiMock({ getAgentStatus: async () => status() }));

  await h.window.ScholarFlowAgentMonitor.loadStatus();

  assert.equal(h.element("agent-status-text").textContent, "Running");
  assert.equal(h.element("agent-status-step").textContent, "AI Paper Analysis");
  const kpi = h.element("agent-kpi-grid").textContent;
  assert.match(kpi, /Papers Fetched/);
  assert.match(kpi, /4/);
  const main = h.element("agent-main").textContent;
  assert.match(main, /Tool Execution Log/);
  assert.match(main, /arxiv/);
});

test("empty logs and metrics are handled", async () => {
  const h = setup(apiMock({ getAgentStatus: async () => ({ status: "IDLE", current_step: "Ready", is_busy: false, metrics: {}, logs: [] }) }));

  await h.window.ScholarFlowAgentMonitor.loadStatus();

  assert.match(h.element("agent-main").textContent, /No agent activity logs recorded yet/);
  assert.equal(h.element("agent-status-text").textContent, "Idle");
});

test("API failure renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    getAgentStatus: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return status({ status: "COMPLETED" });
    },
  }));

  await h.window.ScholarFlowAgentMonitor.loadStatus();
  assert.match(h.element("agent-main").textContent, /Unable to load agent status: temporary failure/);
  assert.equal(h.element("agent-status-text").textContent, "Unavailable");

  shouldFail = false;
  const retry = h.element("agent-main").children[0].children[1];
  await retry.listeners.click[0]();

  assert.equal(h.element("agent-status-text").textContent, "Completed");
});

test("discovery action runs and refreshes status", async () => {
  let discoveryCalls = 0;
  let statusCalls = 0;
  const h = setup(apiMock({
    getAgentStatus: async () => {
      statusCalls += 1;
      return status();
    },
    runDiscovery: async (payload) => {
      discoveryCalls += 1;
      assert.equal(payload.max_papers, 5);
      return { status: "COMPLETED", papers_fetched: 3, papers_saved: 2, duplicates_skipped: 1, uncertain_flagged: 0, errors: [] };
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.runDiscovery({});
  assert.equal(result.ok, true);
  assert.equal(discoveryCalls, 1);
  assert.ok(statusCalls >= 1);
  assert.match(h.element("agent-feedback").textContent, /Discovery completed/);
});

test("analysis action runs and refreshes status", async () => {
  let analysisCalls = 0;
  const h = setup(apiMock({
    runAnalysis: async (payload) => {
      analysisCalls += 1;
      assert.equal(payload.max_papers, 5);
      return { status: "COMPLETED", analyses_completed: 2, errors: [] };
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.runAnalysis({});
  assert.equal(result.ok, true);
  assert.equal(analysisCalls, 1);
  assert.match(h.element("agent-feedback").textContent, /Analysis completed/);
});

test("weekly brief action runs and refreshes status", async () => {
  let briefCalls = 0;
  const h = setup(apiMock({
    runWeeklyBrief: async () => {
      briefCalls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.runBrief();
  assert.equal(result.ok, true);
  assert.equal(briefCalls, 1);
  assert.match(h.element("agent-feedback").textContent, /Weekly Brief completed/);
});

test("duplicate workflow submission is prevented while pending", async () => {
  let calls = 0;
  let resolveRun;
  const pending = new Promise((resolve) => {
    resolveRun = resolve;
  });
  const h = setup(apiMock({
    runDiscovery: () => {
      calls += 1;
      return pending;
    },
  }));

  const first = h.window.ScholarFlowAgentMonitor.runDiscovery({});
  const second = h.window.ScholarFlowAgentMonitor.runDiscovery({});

  assert.equal(calls, 1);
  const secondResult = await second;
  assert.equal(secondResult.duplicate, true);

  resolveRun({ status: "COMPLETED", errors: [] });
  await first;
});

test("workflow failure is reported and not shown as success", async () => {
  const h = setup(apiMock({
    runDiscovery: async () => ({ status: "FAILED", errors: ["boom"] }),
  }));

  const result = await h.window.ScholarFlowAgentMonitor.runDiscovery({});
  assert.equal(result.ok, false);
  assert.match(h.element("agent-feedback").textContent, /Unable to run Discovery: boom/);
  assert.doesNotMatch(h.element("agent-feedback").textContent, /completed/);
});

test("invalid discovery input is rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.runDiscovery({ max_papers: 999 });
  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("agent-feedback").textContent, /max_papers must be an integer between 1 and 10/);
});

test("stop agent requires confirmation and reports the real response", async () => {
  let stopCalls = 0;
  const h = setup(apiMock({
    stopAgent: async (reason) => {
      stopCalls += 1;
      assert.ok(typeof reason === "string" && reason.length > 0);
      return { status: "STOPPED", message: "halted" };
    },
  }));

  h.window.ScholarFlowAgentMonitor.state.stopReason = "test reason";
  const result = await h.window.ScholarFlowAgentMonitor.stopAgent();

  assert.equal(result.ok, true);
  assert.equal(stopCalls, 1);
  assert.match(h.element("agent-feedback").textContent, /Stop requested \(status: STOPPED\)/);
});

test("stop failure is reported", async () => {
  const h = setup(apiMock({
    stopAgent: async () => {
      throw new Error("stop failed");
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.stopAgent();
  assert.equal(result.ok, false);
  assert.match(h.element("agent-feedback").textContent, /Unable to stop agent: stop failed/);
});

test("reset agent submits the required confirmation and reports success only after confirmation", async () => {
  let resetCalls = 0;
  const h = setup(apiMock({
    resetAgent: async (confirm) => {
      resetCalls += 1;
      assert.equal(confirm, true);
      return { status: "RECOVERED", message: "ok" };
    },
  }));

  const result = await h.window.ScholarFlowAgentMonitor.resetAgent();
  assert.equal(result.ok, true);
  assert.equal(resetCalls, 1);
  assert.match(h.element("agent-feedback").textContent, /stop state reset \(status: RECOVERED\)/);
});

test("reset failure is reported when backend does not confirm", async () => {
  const h = setup(apiMock({
    resetAgent: async () => ({ status: "IDLE", message: "not authorized" }),
  }));

  const result = await h.window.ScholarFlowAgentMonitor.resetAgent();
  assert.equal(result.ok, false);
  assert.match(h.element("agent-feedback").textContent, /Unable to reset agent: reset returned status IDLE/);
});

test("status refresh happens after workflow actions", async () => {
  let statusCalls = 0;
  const h = setup(apiMock({
    getAgentStatus: async () => {
      statusCalls += 1;
      return status();
    },
  }));

  await h.window.ScholarFlowAgentMonitor.runBrief();
  assert.ok(statusCalls >= 1);
});

test("unsafe / XSS-like log and status data is rendered safely", async () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowAgentMonitor.state.status = status({
    current_step: malicious,
    logs: [{ id: 1, event_type: malicious, tool_name: malicious, message: malicious, status: malicious, created_at: malicious }],
  });
  h.window.ScholarFlowAgentMonitor.state.loading = false;
  h.window.ScholarFlowAgentMonitor.state.loadError = null;
  h.window.ScholarFlowAgentMonitor.renderStatusBadge();
  h.window.ScholarFlowAgentMonitor.renderMain();

  const text = h.element("agent-main").textContent;
  assert.ok(text.includes(malicious));
  assert.equal(h.element("agent-main").children.some((child) => child.tagName === "img"), false);
  assert.ok(h.element("agent-status-step").textContent.includes(malicious));
});

test("no fabricated status or activity is present", () => {
  assert.doesNotMatch(integrationScript, /RUN-8842|#RUN-|Streaming 4\.2s|27 Calls/);
  assert.ok(!integrationScript.includes("localStorage"));
  assert.ok(!integrationScript.includes("sessionStorage"));
  assert.doesNotMatch(integrationScript, /mock|fixture|fake|dummy/i);
});

test("unsupported controls are not offered", () => {
  assert.ok(!html.includes("Pause Agent"));
  assert.ok(!html.includes("Inspect Raw Prompts"));
  assert.ok(!html.includes("Skip Step"));
});

test("agent monitor has data-preinit gating hooks on all sections", () => {
  assert.ok(html.includes('id="agent-kpi-grid" data-preinit="true"'));
  assert.ok(html.includes('id="agent-main" data-preinit="true"'));
  assert.ok(html.includes('id="agent-sidebar" data-preinit="true"'));
});

test("agent monitor sets data-ready on all gated sections after successful loadStatus", async () => {
  const h = setup(apiMock({ getAgentStatus: async () => status() }));

  await h.window.ScholarFlowAgentMonitor.loadStatus();

  assert.equal(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.equal(h.element("agent-main").getAttribute("data-ready"), "true");
  assert.equal(h.element("agent-sidebar").getAttribute("data-ready"), "true");
});

test("agent monitor keeps all sections ready after handled API error", async () => {
  const h = setup(apiMock({ getAgentStatus: async () => { throw new Error("boom"); } }));

  await h.window.ScholarFlowAgentMonitor.loadStatus();

  assert.equal(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.equal(h.element("agent-main").getAttribute("data-ready"), "true");
  assert.equal(h.element("agent-sidebar").getAttribute("data-ready"), "true");
  assert.match(h.element("agent-main").textContent, /Unable to load agent status: boom/);
});

test("agent monitor does not subscribe to paper, plan, or brief events", async () => {
  const listeners = Object.create(null);
  const bus = {
    on(type, handler) {
      if (!listeners[type]) listeners[type] = [];
      listeners[type].push(handler);
      return () => {};
    },
    emit(type, detail) {
      (listeners[type] || []).slice().forEach((handler) => handler(detail || {}));
    },
  };
  let statusCalls = 0;
  const h = setup(Object.assign(apiMock({
    getAgentStatus: async () => {
      statusCalls += 1;
      return status();
    },
  }), { events: bus }));
  await h.window.ScholarFlowAgentMonitor.loadStatus();
  const initial = statusCalls;

  bus.emit("papers:changed", { source: "dashboard" });
  bus.emit("plans:changed", { source: "reading_planner" });
  bus.emit("briefs:changed", { source: "weekly_brief" });
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(statusCalls, initial);
  assert.deepEqual(Object.keys(listeners), []);
});

test("init keeps KPI grid hidden while the initial status request is pending", async () => {
  let resolveStatus;
  const pending = new Promise((resolve) => {
    resolveStatus = resolve;
  });
  const h = setup(apiMock({ getAgentStatus: () => pending }));

  h.window.ScholarFlowAgentMonitor.init();

  assert.notEqual(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.doesNotMatch(h.element("agent-kpi-grid").textContent, /Papers Fetched/);

  resolveStatus(status());
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.match(h.element("agent-kpi-grid").textContent, /Papers Fetched/);
});

test("re-entry does not flash stale metrics before the new request resolves", async () => {
  const api = apiMock({ getAgentStatus: async () => status() });
  const h = setup(api);
  await h.window.ScholarFlowAgentMonitor.loadStatus();
  assert.equal(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.match(h.element("agent-kpi-grid").textContent, /4/);

  let resolveStatus;
  api.getAgentStatus = () => new Promise((resolve) => {
    resolveStatus = resolve;
  });
  h.window.ScholarFlowAgentMonitor.init();

  assert.notEqual(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
  assert.doesNotMatch(h.element("agent-kpi-grid").textContent, /Papers Fetched/);

  resolveStatus(status());
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(h.element("agent-kpi-grid").getAttribute("data-ready"), "true");
});