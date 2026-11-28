"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "reading_planner.html"), "utf8");
const scriptMatch = html.match(/<script id="reading-planner-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "reading planner integration script must exist");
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
    this.placeholder = "";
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
    listReadingPlans: async () => [],
    createReadingPlan: async () => ({ plan_id: 1 }),
    ...overrides,
  };
}

function plan(overrides = {}) {
  return {
    plan_id: 1,
    paper_id: 10,
    scheduled_date: "2026-12-01",
    priority: "high",
    plan_status: "pending",
    estimated_minutes: 30,
    progress_percent: 0,
    notes: null,
    created_at: "2026-11-28T00:00:00Z",
    completed_at: null,
    title: "Test Paper",
    authors: "Test Author",
    pdf_url: "https://example.org/p.pdf",
    arxiv_id: "2502.00001",
    ...overrides,
  };
}

test("reading planner loads api.js before app.js and uses no unsafe HTML rendering", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="planner-task-stack"'));
  assert.ok(!integrationScript.includes("innerHTML"));
});

test("unsupported controls are disabled", () => {
  const h = setup(apiMock());
  assert.equal(h.element("planner-ai-plan-btn").disabled, true);
});

test("initial loading state is visible then clears", async () => {
  let resolvePlans;
  const pending = new Promise((resolve) => {
    resolvePlans = resolve;
  });
  const h = setup(apiMock({ listReadingPlans: () => pending }));

  const result = h.window.ScholarFlowReadingPlanner.loadPlans();
  assert.match(h.element("planner-task-stack").textContent, /Loading reading plans/);

  resolvePlans([plan({ title: "Loaded Plan" })]);
  await result;
  assert.match(h.element("planner-task-stack").textContent, /Loaded Plan/);
});

test("empty planner shows the empty state", async () => {
  const h = setup(apiMock({ listReadingPlans: async () => [] }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();

  assert.match(h.element("planner-task-stack").textContent, /No reading tasks scheduled yet/);
});

test("successful plan and task rendering shows real fields", async () => {
  const h = setup(apiMock({
    listReadingPlans: async () => [
      plan({ plan_id: 5, paper_id: 42, title: "Real Paper", authors: "Real Author", priority: "high", plan_status: "in_progress", progress_percent: 40, estimated_minutes: 45, scheduled_date: "2026-12-05" }),
    ],
  }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const text = h.element("planner-task-stack").textContent;
  assert.match(text, /Real Paper/);
  assert.match(text, /Real Author/);
  assert.match(text, /High Priority/);
  assert.match(text, /Reading \(In Progress\)/);
  assert.match(text, /40% complete/);
  assert.match(text, /45 min est/);
  assert.match(text, /2026-12-05/);
});

test("API failure renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    listReadingPlans: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return [plan({ title: "Recovered Plan" })];
    },
  }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();
  assert.match(h.element("planner-task-stack").textContent, /Unable to load reading plans: temporary failure/);

  shouldFail = false;
  const retry = h.element("planner-task-stack").children[0].children[1];
  await retry.listeners.click[0]();

  assert.match(h.element("planner-task-stack").textContent, /Recovered Plan/);
});

test("valid plan creation succeeds only after confirmed API response and refreshes list", async () => {
  let created = 0;
  let listCalls = 0;
  const h = setup(apiMock({
    listReadingPlans: async () => {
      listCalls += 1;
      return [plan({ plan_id: 99, title: "Created Plan" })];
    },
    createReadingPlan: async (payload) => {
      created += 1;
      assert.equal(payload.paper_id, 7);
      assert.equal(payload.scheduled_date, "2026-12-10");
      assert.equal(payload.priority, "medium");
      assert.equal(payload.estimated_minutes, 25);
      return { plan_id: 99, paper_id: 7 };
    },
  }));

  const result = await h.window.ScholarFlowReadingPlanner.createPlan({
    paper_id: 7,
    scheduled_date: "2026-12-10",
    priority: "medium",
    estimated_minutes: 25,
  });

  assert.equal(result.ok, true);
  assert.equal(created, 1);
  assert.equal(listCalls, 1);
  assert.match(h.element("planner-create-feedback").textContent, /Reading task created/);
  assert.match(h.element("planner-task-stack").textContent, /Created Plan/);
});

test("invalid creation input is rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    createReadingPlan: async () => {
      calls += 1;
      return { plan_id: 1 };
    },
  }));

  const result = await h.window.ScholarFlowReadingPlanner.createPlan({
    paper_id: 0,
    scheduled_date: "2026-13-40",
    priority: "urgent",
    estimated_minutes: 999,
  });

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("planner-create-feedback").textContent, /valid paper_id/);
});

test("duplicate submission is prevented while a creation is pending", async () => {
  let calls = 0;
  let resolveCreate;
  const pending = new Promise((resolve) => {
    resolveCreate = resolve;
  });
  const h = setup(apiMock({
    createReadingPlan: () => {
      calls += 1;
      return pending;
    },
    listReadingPlans: async () => [],
  }));

  const first = h.window.ScholarFlowReadingPlanner.createPlan({ paper_id: 7, scheduled_date: "2026-12-10" });
  const second = h.window.ScholarFlowReadingPlanner.createPlan({ paper_id: 8, scheduled_date: "2026-12-11" });

  assert.equal(calls, 1);
  const secondResult = await second;
  assert.equal(secondResult.duplicate, true);

  resolveCreate({ plan_id: 99 });
  await first;
});

test("backend creation failure is visible and not reported as success", async () => {
  const h = setup(apiMock({
    createReadingPlan: async () => {
      throw new Error("paper does not exist");
    },
    listReadingPlans: async () => [],
  }));

  const result = await h.window.ScholarFlowReadingPlanner.createPlan({ paper_id: 123, scheduled_date: "2026-12-10" });

  assert.equal(result.ok, false);
  assert.match(h.element("planner-create-feedback").textContent, /Unable to create reading task: paper does not exist/);
  assert.doesNotMatch(h.element("planner-create-feedback").textContent, /Reading task created/);
});

test("paper navigation uses the existing details screen when a real paper id exists", async () => {
  const h = setup(apiMock({ listReadingPlans: async () => [plan({ plan_id: 3, paper_id: 42, title: "Nav Plan" })] }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();
  const card = h.element("planner-task-stack").children[0];
  const body = card.children[0];
  const content = body.children[0];
  const title = content.children[1];
  title.listeners.click[0]();

  assert.equal(h.window.location.href, "/paper_details.html?id=42");
});

test("missing paper ids do not produce navigation links", async () => {
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 4, paper_id: null, title: "No Id Plan" })],
  }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();
  const card = h.element("planner-task-stack").children[0];
  const title = card.children[0].children[0].children[1];
  assert.deepEqual(title.listeners.click || [], []);
});

test("partial or missing fields are clearly marked", async () => {
  const h = setup(apiMock());

  h.window.ScholarFlowReadingPlanner.state.plans = [plan({
    title: null,
    authors: null,
    scheduled_date: null,
    progress_percent: null,
    estimated_minutes: null,
    priority: null,
    plan_status: null,
  })];
  h.window.ScholarFlowReadingPlanner.renderTasks();

  const text = h.element("planner-task-stack").textContent;
  assert.match(text, /Untitled paper/);
  assert.match(text, /Authors unavailable/);
  assert.match(text, /Date unavailable/);
  assert.match(text, /Progress unavailable/);
  assert.match(text, /Estimate unavailable/);
});

test("derived counts and progress are accurate", () => {
  const stats = h_derive([
    plan({ plan_id: 1, plan_status: "completed", progress_percent: 100, estimated_minutes: 20, scheduled_date: "2026-11-01" }),
    plan({ plan_id: 2, plan_status: "pending", progress_percent: 0, estimated_minutes: 30, scheduled_date: "2026-12-30" }),
    plan({ plan_id: 3, plan_status: "in_progress", progress_percent: 50, estimated_minutes: 40, scheduled_date: "2026-11-01" }),
  ]);
  assert.equal(stats.total, 3);
  assert.equal(stats.completed, 1);
  assert.equal(stats.active, 2);
  assert.equal(stats.completionPct, 33);
  assert.equal(stats.minutesTotal, 90);
  assert.ok(stats.overdue >= 1);
});

function h_derive(plans) {
  const h = setup(apiMock());
  return h.window.ScholarFlowReadingPlanner.deriveStats(plans);
}

test("unsafe / XSS-like data is rendered safely as text", async () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowReadingPlanner.state.plans = [plan({ title: malicious, authors: malicious })];
  h.window.ScholarFlowReadingPlanner.renderTasks();

  const card = h.element("planner-task-stack").children[0];
  const title = card.children[0].children[0].children[1];
  assert.equal(title.textContent, malicious);
  assert.equal(card.children.some((child) => child.tagName === "img"), false);
});

test("no fake data is present in the production screen", () => {
  assert.doesNotMatch(integrationScript, /mock|fixture|fake|dummy/i);
  assert.ok(!integrationScript.includes("localStorage"));
  assert.ok(!integrationScript.includes("sessionStorage"));
});