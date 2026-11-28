"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "literature_watch.html"), "utf8");
const scriptMatch = html.match(/<script id="literature-watch-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "literature watch integration script must exist");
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
        if (id === "literature-topic-input") el.value = "Autonomous AI Agents";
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
    listPapers: async () => [],
    getAgentStatus: async () => ({ status: "IDLE", metrics: {}, logs: [] }),
    runDiscovery: async () => ({ status: "COMPLETED", papers_saved: 0 }),
    runAnalysis: async () => ({ analyses_completed: 1 }),
    setPaperFavorite: async () => ({ success: true }),
    ...overrides,
  };
}

function paper(overrides = {}) {
  return {
    id: 1,
    title: "Test Paper",
    authors: "Test Author",
    abstract: "Test abstract",
    categories: "AI Agents",
    source: "arxiv",
    arxiv_id: "2502.00001",
    relevance_score: 0.95,
    created_at: new Date().toISOString(),
    published_date: "2026-11-28",
    is_favorite: false,
    ...overrides,
  };
}

test("literature watch keeps app navigation and loads api.js before app.js", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="papers-list"'));
  assert.ok(html.includes('id="scan-activity-list"'));
  assert.ok(!integrationScript.includes("innerHTML"));
});

test("unsupported topic features are disabled and marked unavailable", () => {
  const h = setup(apiMock());

  assert.equal(h.element("openModalBtn").disabled, true);
  assert.equal(h.element("topicSearchInput").disabled, true);
  assert.equal(h.element("topic-sort-select").disabled, true);
  assert.equal(h.element("topic-filter-select").disabled, true);
  assert.match(h.element("topics-grid").textContent, /unavailable/i);
  assert.equal(h.element("stat-monitored-topics").textContent, "—");
  assert.equal(h.element("stat-monitored-topics-badge").textContent, "Unavailable");
  assert.equal(h.element("live-status-label").textContent, "Sub-Process Unavailable");
  assert.match(h.element("archive-coverage-list").textContent, /not exposed/i);
});

test("supported papers and agent data render successfully", async () => {
  const h = setup(apiMock({
    listPapers: async () => [paper({ id: 1, title: "First Paper" }), paper({ id: 2, title: "Second Paper" })],
    getAgentStatus: async () => ({
      status: "IDLE",
      metrics: { papers_fetched: 10, duplicates_skipped: 2, papers_saved: 8 },
      logs: [{ created_at: new Date().toISOString(), message: "Scan complete", tool_name: "Orchestrator", status: "success" }],
    }),
  }));

  await h.window.ScholarFlowLiteratureWatch.loadPapers();
  await h.window.ScholarFlowLiteratureWatch.loadAgent();

  assert.equal(h.element("stat-new-papers").textContent, "2");
  assert.match(h.element("papers-list").textContent, /First Paper/);
  assert.match(h.element("papers-list").textContent, /Second Paper/);
  assert.equal(h.element("papers-count").textContent, "2 shown");
  assert.equal(h.element("daemon-status").textContent, "Status: IDLE");
  assert.equal(h.element("daemon-papers-fetched").textContent, "10 raw");
  assert.match(h.element("scan-activity-list").textContent, /Scan complete/);
});

test("empty paper state is shown", async () => {
  const h = setup(apiMock({ listPapers: async () => [] }));

  await h.window.ScholarFlowLiteratureWatch.loadPapers();

  assert.equal(h.element("papers-empty-state").hidden, false);
  assert.match(h.element("empty-title").textContent, /No papers match/);
  assert.equal(h.element("papers-count").textContent, "0 shown");
});

test("API error renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    listPapers: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return [paper({ title: "Recovered Paper" })];
    },
  }));

  await h.window.ScholarFlowLiteratureWatch.loadPapers();
  assert.match(h.element("papers-list").textContent, /Unable to load papers: temporary failure/);

  shouldFail = false;
  const retry = h.element("papers-list").children[0].children[0];
  await retry.listeners.click[0]();

  assert.match(h.element("papers-list").textContent, /Recovered Paper/);
  assert.equal(h.element("papers-count").textContent, "1 shown");
});

test("loading state is visible and clears", async () => {
  let resolvePapers;
  const pending = new Promise((resolve) => {
    resolvePapers = resolve;
  });
  const h = setup(apiMock({ listPapers: () => pending }));

  const result = h.window.ScholarFlowLiteratureWatch.loadPapers();
  assert.match(h.element("papers-list").textContent, /Loading discovered papers/);

  resolvePapers([paper({ title: "Loaded Paper" })]);
  await result;
  assert.match(h.element("papers-list").textContent, /Loaded Paper/);
});

test("dynamic paper text is rendered safely", () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowLiteratureWatch.renderPapers([paper({ title: malicious, authors: malicious, abstract: malicious })]);

  const article = h.element("papers-list").children[0];
  const title = article.children.find((child) => child.tagName === "h3");
  assert.equal(title.textContent, malicious);
  assert.equal(article.children.some((child) => child.tagName === "img"), false);
});

test("successful scan calls the backend and does not report failure", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", papers_saved: 3 };
    },
  }));

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(calls, 1);
  assert.doesNotMatch(h.element("diagnostic-text").textContent, /Scan failed/);
  assert.equal(h.element("scanNowBtn").disabled, false);
  assert.equal(h.element("trigger-ingestion-btn").disabled, false);
});

test("failed scan is visible and not reported as success", async () => {
  const h = setup(apiMock({
    runDiscovery: async () => {
      throw new Error("backend unavailable");
    },
  }));

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.match(h.element("diagnostic-text").textContent, /Scan failed: backend unavailable/);
  assert.doesNotMatch(h.element("diagnostic-text").textContent, /Scan complete/);
});

test("non-completion scan is not reported as success", async () => {
  const h = setup(apiMock({
    runDiscovery: async () => ({ status: "STOPPED", errors: ["stopped"] }),
  }));

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.match(h.element("diagnostic-text").textContent, /Scan did not complete/);
  assert.doesNotMatch(h.element("diagnostic-text").textContent, /Scan complete/);
});

test("duplicate scan requests are prevented", async () => {
  let calls = 0;
  let resolveScan;
  const pending = new Promise((resolve) => {
    resolveScan = resolve;
  });
  const h = setup(apiMock({
    runDiscovery: () => {
      calls += 1;
      return pending;
    },
  }));

  const first = h.window.ScholarFlowLiteratureWatch.handleScan();
  const second = h.window.ScholarFlowLiteratureWatch.handleScan();
  assert.equal(calls, 1);

  resolveScan({ status: "STOPPED", errors: ["stopped"] });
  await Promise.all([first, second]);
  assert.match(h.element("diagnostic-text").textContent, /Scan did not complete/);
});

test("filter actions use already loaded paper data", async () => {
  const h = setup(apiMock({
    listPapers: async () => [
      paper({ id: 1, title: "Relevant Paper", relevance_score: 0.99 }),
      paper({ id: 2, title: "Older Paper", relevance_score: 0.5, created_at: "2020-01-01T00:00:00Z" }),
    ],
  }));

  await h.window.ScholarFlowLiteratureWatch.loadPapers();
  h.element("filter-relevant-btn").listeners.click[0]();

  assert.equal(h.element("papers-count").textContent, "1 shown");
  assert.match(h.element("papers-list").textContent, /Relevant Paper/);
  assert.doesNotMatch(h.element("papers-list").textContent, /Older Paper/);
});

test("literature watch exposes a research topic input", () => {
  const h = setup(apiMock());
  assert.ok(h.element("literature-topic-input"));
});

test("custom topic is trimmed and passed to discovery", async () => {
  let received = null;
  const h = setup(apiMock({
    runDiscovery: async (payload) => {
      received = payload;
      return { status: "COMPLETED", papers_saved: 1 };
    },
  }));
  h.element("literature-topic-input").value = "  AI Safety  ";

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(received.topic, "AI Safety");
});

test("empty topic is rejected without calling discovery", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", papers_saved: 0 };
    },
  }));
  h.element("literature-topic-input").value = "   ";

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(calls, 0);
  assert.match(h.element("diagnostic-text").textContent, /Enter a research topic/);
});

test("excessively long topic is rejected", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runDiscovery: async () => {
      calls += 1;
      return { status: "COMPLETED", papers_saved: 0 };
    },
  }));
  h.element("literature-topic-input").value = "x".repeat(201);

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(calls, 0);
  assert.match(h.element("diagnostic-text").textContent, /200 characters or fewer/);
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

test("successful discovery emits papers:changed", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("papers:changed", (d) => events.push(d));
  const h = setup(Object.assign(apiMock({
    runDiscovery: async () => ({ status: "COMPLETED", papers_saved: 1 }),
  }), { events: bus }));
  h.element("literature-topic-input").value = "Topic";

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(events.length, 1);
  assert.equal(events[0].source, "literature_watch");
});

test("failed discovery does not emit papers:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("papers:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    runDiscovery: async () => { throw new Error("boom"); },
  }), { events: bus }));
  h.element("literature-topic-input").value = "Topic";

  await h.window.ScholarFlowLiteratureWatch.handleScan();

  assert.equal(emitted, 0);
});

test("self papers:changed does not trigger a duplicate refresh", async () => {
  const bus = makeBus();
  let calls = 0;
  const h = setup(Object.assign(apiMock({
    listPapers: async () => {
      calls += 1;
      return [];
    },
  }), { events: bus }));
  await h.window.ScholarFlowLiteratureWatch.loadPapers();
  const initial = calls;

  bus.emit("papers:changed", { source: "literature_watch" });
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(calls, initial);
});

test("literature watch has data-preinit gating hooks on data sections", () => {
  assert.ok(html.includes('id="topics-grid" data-preinit="true"'));
  assert.ok(html.includes('id="papers-list" data-preinit="true"'));
  assert.ok(html.includes('id="liveScanningBanner" data-preinit="true"'));
});

test("literature watch liveScanningBanner receives data-ready flag", () => {
  const h = setup(apiMock());

  assert.equal(h.element("liveScanningBanner").getAttribute("data-ready"), "true");
});