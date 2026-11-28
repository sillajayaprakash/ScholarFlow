"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "dashboard.html"), "utf8");
const scriptMatch = html.match(/<script id="dashboard-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "dashboard integration script must exist");
const dashboardScript = scriptMatch[1];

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
    this.attributes = {};
    this.listeners = {};
    this._text = "";
  }

  get firstChild() {
    return this.children[0] || null;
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
      if (!elements.has(id)) {
        const el = new FakeElement("div");
        if (id === "dashboard-topic-input") el.value = "Autonomous AI Agents";
        elements.set(id, el);
      }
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
  vm.runInContext(dashboardScript, context);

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
    getStats: async () => ({}),
    listPapers: async () => [],
    getAgentStatus: async () => ({}),
    listReadingPlans: async () => [],
    listWeeklyBriefs: async () => [],
    runDiscovery: async () => ({ status: "COMPLETED", papers_saved: 0 }),
    runAnalysis: async () => ({ analyses_completed: 1 }),
    setPaperFavorite: async () => ({ success: true }),
    ...overrides,
  };
}

test("dashboard loads api.js before app.js and preserves locked structure", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="recent-papers-list"'));
  assert.ok(html.includes('id="stat-total-papers"'));
  assert.ok(html.includes('id="agent-status-text"'));
  assert.ok(!dashboardScript.includes("innerHTML"));
});

test("stats render successful backend data", async () => {
  const h = setup(apiMock({
    getStats: async () => ({
      total_papers: 1234,
      analyzed_papers: 56,
      total_plans: 10,
      completed_plans: 4,
      total_briefs: 2,
      agent_status: "IDLE",
    }),
  }));

  await h.window.ScholarFlowDashboard.loadStats();

  assert.equal(h.element("stat-total-papers").textContent, "1,234");
  assert.equal(h.element("stat-library-papers").textContent, "1,234");
  assert.equal(h.element("stat-analyzed-papers").textContent, "56 analyzed");
  assert.equal(h.element("stat-reading-progress").textContent, "40%");
  assert.equal(h.element("stat-reading-detail").textContent, "4/10 plans");
  assert.equal(h.element("stat-deadlines").textContent, "6");
  assert.equal(h.element("stat-deadlines-detail").textContent, "Pending plans");
});

test("empty papers render an empty state", async () => {
  const h = setup(apiMock({ listPapers: async () => [] }));

  await h.window.ScholarFlowDashboard.loadPapers();

  assert.match(h.element("recent-papers-list").textContent, /No recent papers found/);
  assert.equal(h.element("recent-papers-count").textContent, "No recent papers");
});

test("API error renders a safe error and retry state", async () => {
  const error = Object.assign(new Error("backend unavailable"), {
    name: "ApiError",
    status: 500,
    code: "internal_error",
  });
  const h = setup(apiMock({
    listPapers: async () => {
      throw error;
    },
  }));

  await h.window.ScholarFlowDashboard.loadPapers();

  assert.match(h.element("recent-papers-list").textContent, /Unable to load recent papers: backend unavailable/);
  assert.equal(h.element("dashboard-retry-btn").hidden, false);
  assert.match(h.element("dashboard-sync-status").textContent, /Papers unavailable/);
});

test("retry re-runs the failed section and renders recovered data", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    listPapers: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return [{ id: 7, title: "Recovered Paper", authors: "A", abstract: "B", status: "unread" }];
    },
  }));

  await h.window.ScholarFlowDashboard.loadPapers();
  shouldFail = false;
  const retry = h.element("recent-papers-list").children[0].children[0];
  await retry.listeners.click[0]();

  assert.match(h.element("recent-papers-list").textContent, /Recovered Paper/);
  assert.equal(h.element("recent-papers-count").textContent, "Showing 1 of 1 recent papers");
});

test("untrusted paper text is rendered as text, not HTML", async () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowDashboard.renderPapers([{
    id: 1,
    title: malicious,
    authors: malicious,
    abstract: malicious,
    categories: "AI Agents",
    source: "arxiv",
    relevance_score: 0.98,
  }]);

  const list = h.element("recent-papers-list");
  const article = list.children[0];
  const title = article.children.find((child) => child.tagName === "h3");
  assert.equal(title.textContent, malicious);
  assert.equal(article.children.some((child) => child.tagName === "img"), false);
});

test("duplicate scan submissions are prevented and non-completion is not success", async () => {
  let calls = 0;
  let resolveScan;
  const scanPromise = new Promise((resolve) => {
    resolveScan = resolve;
  });
  const h = setup(apiMock({
    runDiscovery: () => {
      calls += 1;
      return scanPromise;
    },
  }));

  const first = h.window.ScholarFlowDashboard.handleRunScan();
  const second = h.window.ScholarFlowDashboard.handleRunScan();
  assert.equal(calls, 1);
  resolveScan({ status: "STOPPED", errors: ["stopped"] });
  await Promise.all([first, second]);

  assert.match(h.element("dashboard-sync-status").textContent, /Scan did not complete/);
  assert.equal(h.element("run-scan-btn").disabled, false);
});

test("init invokes the existing endpoint methods", async () => {
  const calls = [];
  const h = setup(apiMock({
    getStats: async () => {
      calls.push("getStats");
      return {};
    },
    listPapers: async () => {
      calls.push("listPapers");
      return [];
    },
    getAgentStatus: async () => {
      calls.push("getAgentStatus");
      return {};
    },
    listReadingPlans: async () => {
      calls.push("listReadingPlans");
      return [];
    },
    listWeeklyBriefs: async () => {
      calls.push("listWeeklyBriefs");
      return [];
    },
  }));

  await h.window.ScholarFlowDashboard.init();

  assert.deepEqual(calls, ["getStats", "listPapers", "getAgentStatus", "listReadingPlans", "listWeeklyBriefs"]);
  assert.equal(h.element("dashboard-retry-btn").hidden, true);
});

test("dashboard exposes a research topic input", () => {
  const h = setup(apiMock());
  assert.ok(h.element("dashboard-topic-input"));
});

test("custom topic is trimmed and passed to discovery", async () => {
  let received = null;
  const h = setup(apiMock({
    runDiscovery: async (payload) => {
      received = payload;
      return { status: "COMPLETED", papers_saved: 1 };
    },
  }));
  h.element("dashboard-topic-input").value = "  Quantum Computing  ";

  await h.window.ScholarFlowDashboard.handleRunScan();

  assert.equal(received.topic, "Quantum Computing");
});

test("empty topic is rejected without calling discovery", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", papers_saved: 0 };
    },
  }));
  h.element("dashboard-topic-input").value = "   ";

  await h.window.ScholarFlowDashboard.handleRunScan();

  assert.equal(calls, 0);
  assert.match(h.element("dashboard-sync-status").textContent, /Enter a research topic/);
});

test("excessively long topic is rejected", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", papers_saved: 0 };
    },
  }));
  h.element("dashboard-topic-input").value = "x".repeat(201);

  await h.window.ScholarFlowDashboard.handleRunScan();

  assert.equal(calls, 0);
  assert.match(h.element("dashboard-sync-status").textContent, /200 characters or fewer/);
});

function makeBus() {
  const listeners = Object.create(null);
  return {
    on(type, handler) {
      if (!listeners[type]) listeners[type] = [];
      listeners[type].push(handler);
      return () => {};
    },
    emit(type, detail) {
      (listeners[type] || []).slice().forEach((h) => h(detail || {}));
    },
  };
}

test("successful scan emits papers:changed after backend success", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("papers:changed", (d) => events.push(d));
  const h = setup(Object.assign(apiMock({
    runDiscovery: async () => ({ status: "COMPLETED", papers_saved: 2 }),
  }), { events: bus }));
  h.element("dashboard-topic-input").value = "Topic";

  await h.window.ScholarFlowDashboard.handleRunScan();

  assert.equal(events.length, 1);
  assert.equal(events[0].source, "dashboard");
});

test("failed scan does not emit papers:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("papers:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    runDiscovery: async () => { throw new Error("boom"); },
  }), { events: bus }));
  h.element("dashboard-topic-input").value = "Topic";

  await h.window.ScholarFlowDashboard.handleRunScan();

  assert.equal(emitted, 0);
});

test("external papers:changed refreshes dashboard but self event does not", async () => {
  const bus = makeBus();
  let statsCalls = 0;
  const h = setup(Object.assign(apiMock({
    getStats: async () => { statsCalls += 1; return {}; },
  }), { events: bus }));

  bus.emit("papers:changed", { source: "research_library" });
  await new Promise((r) => setTimeout(r, 0));
  const afterExternal = statsCalls;
  assert.ok(afterExternal >= 1);

  bus.emit("papers:changed", { source: "dashboard" });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(statsCalls, afterExternal);
});