"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "weekly_brief.html"), "utf8");
const scriptMatch = html.match(/<script id="weekly-brief-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "weekly brief integration script must exist");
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
    listWeeklyBriefs: async () => [],
    runWeeklyBrief: async () => ({ status: "COMPLETED", errors: [] }),
    ...overrides,
  };
}

function brief(overrides = {}) {
  return {
    id: 1,
    week_start: "2026-11-17",
    week_end: "2026-11-23",
    content: "# Weekly Brief\n\nReal content here.",
    papers_analyzed: 12,
    created_at: "2026-11-24T08:30:00Z",
    ...overrides,
  };
}

test("weekly brief loads api.js before app.js and uses no unsafe HTML rendering", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="brief-main"'));
  assert.ok(html.includes('id="brief-sidebar"'));
  assert.ok(!integrationScript.includes("innerHTML"));
});

test("unsupported controls are disabled", () => {
  const h = setup(apiMock());
  assert.equal(h.element("export-brief-btn").disabled, true);
  assert.equal(h.element("prev-week-btn").disabled, true);
  assert.equal(h.element("next-week-btn").disabled, true);
});

test("initial loading state is visible then clears", async () => {
  let resolveBriefs;
  const pending = new Promise((resolve) => {
    resolveBriefs = resolve;
  });
  const h = setup(apiMock({ listWeeklyBriefs: () => pending }));

  const result = h.window.ScholarFlowWeeklyBrief.loadBriefs();
  assert.match(h.element("brief-main").textContent, /Loading weekly briefs/);

  resolveBriefs([brief({ content: "Loaded content" })]);
  await result;
  assert.match(h.element("brief-main").textContent, /Loaded content/);
});

test("empty brief list shows the empty state", async () => {
  const h = setup(apiMock({ listWeeklyBriefs: async () => [] }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  assert.match(h.element("brief-main").textContent, /No weekly brief generated yet/);
  assert.equal(h.element("week-range-label").textContent, "No briefs");
});

test("real brief content and metadata render successfully", async () => {
  const h = setup(apiMock({
    listWeeklyBriefs: async () => [
      brief({ id: 5, week_start: "2026-11-10", week_end: "2026-11-16", content: "Executive summary text.", papers_analyzed: 7 }),
    ],
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  const text = h.element("brief-main").textContent;
  assert.match(text, /Executive summary text/);
  assert.match(text, /2026-11-10/);
  assert.match(text, /2026-11-16/);
  assert.match(text, /7 papers analyzed/);
  assert.match(text, /Brief ID: 5/);
});

test("API failure renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    listWeeklyBriefs: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return [brief({ content: "Recovered content" })];
    },
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();
  assert.match(h.element("brief-main").textContent, /Unable to load weekly briefs: temporary failure/);

  shouldFail = false;
  const retry = h.element("brief-main").children[0].children[1];
  await retry.listeners.click[0]();

  assert.match(h.element("brief-main").textContent, /Recovered content/);
});

test("generate brief action calls the backend and confirms success only after persistence verification", async () => {
  let runCalls = 0;
  let listCalls = 0;
  const h = setup(apiMock({
    listWeeklyBriefs: async () => {
      listCalls += 1;
      return listCalls === 1 ? [brief({ id: 1, content: "Old brief" })] : [brief({ id: 2, content: "New brief" })];
    },
    runWeeklyBrief: async () => {
      runCalls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();
  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, true);
  assert.equal(runCalls, 1);
  assert.match(h.element("brief-generate-feedback").textContent, /generated and verified/);
  assert.match(h.element("brief-main").textContent, /New brief/);
});

test("generate brief without dates preserves default behavior", async () => {
  let received = "not-called";
  let listCalls = 0;
  const h = setup(apiMock({
    listWeeklyBriefs: async () => {
      listCalls += 1;
      return listCalls === 1 ? [] : [brief({ id: 2 })];
    },
    runWeeklyBrief: async (payload) => {
      received = payload;
      return { status: "COMPLETED", errors: [] };
    },
  }));
  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, true);
  assert.deepEqual(JSON.parse(JSON.stringify(received)), {});
});

test("generate brief uses selected start and end dates", async () => {
  let received = null;
  let listCalls = 0;
  const h = setup(apiMock({
    listWeeklyBriefs: async () => {
      listCalls += 1;
      return listCalls === 1 ? [] : [brief({ id: 3, week_start: "2026-11-10", week_end: "2026-11-16" })];
    },
    runWeeklyBrief: async (payload) => {
      received = payload;
      return { status: "COMPLETED", errors: [] };
    },
  }));
  await h.window.ScholarFlowWeeklyBrief.loadBriefs();
  h.element("brief-start-date").value = "2026-11-10";
  h.element("brief-end-date").value = "2026-11-16";

  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, true);
  assert.deepEqual(JSON.parse(JSON.stringify(received)), { week_start: "2026-11-10", week_end: "2026-11-16" });
  assert.match(h.element("brief-main").textContent, /2026-11-10/);
});

test("single date input is rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runWeeklyBrief: async () => {
      calls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  h.element("brief-start-date").value = "2026-11-10";
  const startOnly = await h.window.ScholarFlowWeeklyBrief.generateBrief();
  h.element("brief-start-date").value = "";
  h.element("brief-end-date").value = "2026-11-16";
  const endOnly = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(startOnly.ok, false);
  assert.equal(endOnly.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("brief-generate-feedback").textContent, /both a start and end date/);
});

test("invalid date formats are rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runWeeklyBrief: async () => {
      calls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  h.element("brief-start-date").value = "11/10/2026";
  h.element("brief-end-date").value = "2026-11-16";
  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("brief-generate-feedback").textContent, /valid YYYY-MM-DD/);
});

test("start date after end date is rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    runWeeklyBrief: async () => {
      calls += 1;
      return { status: "COMPLETED", errors: [] };
    },
  }));

  h.element("brief-start-date").value = "2026-11-24";
  h.element("brief-end-date").value = "2026-11-16";
  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("brief-generate-feedback").textContent, /on or before end date/);
});

test("date range generation failure is visible and not reported as success", async () => {
  const h = setup(apiMock({
    listWeeklyBriefs: async () => [],
    runWeeklyBrief: async () => {
      throw new Error("range failed");
    },
  }));
  h.element("brief-start-date").value = "2026-11-10";
  h.element("brief-end-date").value = "2026-11-16";

  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, false);
  assert.match(h.element("brief-generate-feedback").textContent, /Unable to generate brief: range failed/);
});

test("duplicate generation is prevented while pending", async () => {
  let calls = 0;
  let resolveRun;
  const pending = new Promise((resolve) => {
    resolveRun = resolve;
  });
  const h = setup(apiMock({
    runWeeklyBrief: () => {
      calls += 1;
      return pending;
    },
    listWeeklyBriefs: async () => [brief({ id: 1 })],
  }));

  const first = h.window.ScholarFlowWeeklyBrief.generateBrief();
  const second = h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(calls, 1);
  const secondResult = await second;
  assert.equal(secondResult.duplicate, true);

  resolveRun({ status: "COMPLETED", errors: [] });
  await first;
});

test("generation failure is visible and not reported as success", async () => {
  const h = setup(apiMock({
    runWeeklyBrief: async () => ({ status: "ERROR", errors: ["boom"] }),
    listWeeklyBriefs: async () => [],
  }));

  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, false);
  assert.match(h.element("brief-generate-feedback").textContent, /Unable to generate brief: boom/);
  assert.doesNotMatch(h.element("brief-generate-feedback").textContent, /generated and verified/);
});

test("generation that persists nothing is not reported as success", async () => {
  const h = setup(apiMock({
    runWeeklyBrief: async () => ({ status: "COMPLETED", errors: [] }),
    listWeeklyBriefs: async () => [],
  }));

  const result = await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(result.ok, false);
  assert.match(h.element("brief-generate-feedback").textContent, /no new brief was persisted/);
});

test("reload after generation refreshes the brief list", async () => {
  let listCalls = 0;
  const h = setup(apiMock({
    listWeeklyBriefs: async () => {
      listCalls += 1;
      return listCalls === 1 ? [brief({ id: 1, content: "Old" })] : [brief({ id: 2, content: "Newest" })];
    },
    runWeeklyBrief: async () => ({ status: "COMPLETED", errors: [] }),
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();
  await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.match(h.element("brief-main").textContent, /Newest/);
});

test("missing or partial fields are handled gracefully", async () => {
  const h = setup(apiMock({
    listWeeklyBriefs: async () => [brief({ content: null, week_start: null, week_end: null, papers_analyzed: null, created_at: null, id: null })],
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  const text = h.element("brief-main").textContent;
  assert.match(text, /Brief content unavailable/);
  assert.match(text, /Week start unavailable/);
  assert.match(text, /Week end unavailable/);
  assert.match(text, /papers analyzed unavailable/);
});

test("invalid date metadata is marked unavailable", async () => {
  const h = setup(apiMock({
    listWeeklyBriefs: async () => [brief({ week_start: "not-a-date", week_end: "2026-13-40" })],
  }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  const text = h.element("brief-main").textContent;
  assert.match(text, /Week start unavailable/);
  assert.match(text, /Week end unavailable/);
});

test("no fabricated statistics or insights are produced", async () => {
  const h = setup(apiMock({ listWeeklyBriefs: async () => [brief({ content: "Only real content", papers_analyzed: 3 })] }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  const text = h.element("brief-main").textContent + h.element("brief-sidebar").textContent;
  assert.match(text, /Only real content/);
  assert.doesNotMatch(text, /Trending Research Topics/);
  assert.doesNotMatch(text, /Recommended Next Week/);
  assert.doesNotMatch(text, /Reading Progress Summary/);
});

test("no paper navigation is produced because briefs expose no paper ids", async () => {
  const h = setup(apiMock({ listWeeklyBriefs: async () => [brief({ content: "x" })] }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();

  assert.doesNotMatch(h.element("brief-main").textContent, /paper_details\.html/);
});

test("unsafe / XSS-like content is rendered safely as text", async () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowWeeklyBrief.state.briefs = [brief({ content: malicious })];
  h.window.ScholarFlowWeeklyBrief.renderBriefs();

  const section = h.element("brief-main").children[0];
  const body = section.children[1];
  assert.equal(body.textContent, malicious);
  assert.equal(section.children.some((child) => child.tagName === "img"), false);
});

test("no fake data or storage is present in the production screen", () => {
  assert.doesNotMatch(integrationScript, /mock|fixture|fake|dummy|sample brief/i);
  assert.ok(!integrationScript.includes("localStorage"));
  assert.ok(!integrationScript.includes("sessionStorage"));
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

test("successful brief generation emits briefs:changed", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("briefs:changed", (d) => events.push(d));
  let listCalls = 0;
  const h = setup(Object.assign(apiMock({
    listWeeklyBriefs: async () => {
      listCalls += 1;
      return listCalls === 1 ? [] : [brief({ id: 1, title: "B" })];
    },
    runWeeklyBrief: async () => ({ status: "COMPLETED", errors: [] }),
  }), { events: bus }));

  await h.window.ScholarFlowWeeklyBrief.loadBriefs();
  await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(events.length, 1);
  assert.equal(events[0].source, "weekly_brief");
});

test("failed brief generation does not emit briefs:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("briefs:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    listWeeklyBriefs: async () => [],
    runWeeklyBrief: async () => ({ status: "FAILED", errors: ["boom"] }),
  }), { events: bus }));

  await h.window.ScholarFlowWeeklyBrief.generateBrief();

  assert.equal(emitted, 0);
});

test("external briefs:changed refreshes the archive but self event does not", async () => {
  const bus = makeBus();
  let calls = 0;
  const h = setup(Object.assign(apiMock({
    listWeeklyBriefs: async () => {
      calls += 1;
      return [brief()];
    },
  }), { events: bus }));
  h.window.ScholarFlowWeeklyBrief.init();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const initial = calls;

  bus.emit("briefs:changed", { source: "dashboard" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);

  bus.emit("briefs:changed", { source: "weekly_brief" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);
});