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

test("real library papers populate the paper selection control", async () => {
  const h = setup(apiMock({
    listPapers: async () => [
      { id: 7, title: "First Paper" },
      { id: 8, title: "Second Paper" },
    ],
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();

  const select = h.element("planner-paper-select");
  const optionValues = select.children.map((child) => child.value);
  assert.deepEqual(optionValues, ["7", "8"]);
  assert.match(select.textContent, /First Paper/);
  assert.match(select.textContent, /Second Paper/);
});

test("empty library shows a disabled-style placeholder option", async () => {
  const h = setup(apiMock({ listPapers: async () => [] }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();

  const select = h.element("planner-paper-select");
  assert.equal(select.children.length, 1);
  assert.equal(select.children[0].value, "");
  assert.match(select.textContent, /No papers available/);
});

test("form submission sends the correct payload to createReadingPlan", async () => {
  let received = null;
  const h = setup(apiMock({
    listPapers: async () => [{ id: 7, title: "First Paper" }],
    listReadingPlans: async () => [],
    createReadingPlan: async (payload) => {
      received = payload;
      return { plan_id: 55, paper_id: payload.paper_id };
    },
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";
  h.element("planner-priority").value = "high";
  h.element("planner-estimated-minutes").value = "25";
  h.element("planner-notes").value = "Read before review";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.equal(received.paper_id, 7);
  assert.equal(received.scheduled_date, "2026-12-10");
  assert.equal(received.priority, "high");
  assert.equal(received.estimated_minutes, 25);
  assert.equal(received.notes, "Read before review");
});

test("successful creation updates the displayed plan list and statistics", async () => {
  let created = false;
  const h = setup(apiMock({
    listPapers: async () => [{ id: 7, title: "First Paper" }],
    listReadingPlans: async () => (created ? [plan({ plan_id: 55, paper_id: 7, title: "Created Plan", plan_status: "pending", scheduled_date: "2026-12-10" })] : []),
    createReadingPlan: async () => {
      created = true;
      return { plan_id: 55, paper_id: 7 };
    },
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.match(h.element("planner-task-stack").textContent, /Created Plan/);
  assert.match(h.element("planner-stat-queue").textContent, /1 Tasks/);
  assert.match(h.element("planner-create-feedback").textContent, /Reading task created/);
});

test("validation prevents invalid submission without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    listPapers: async () => [{ id: 7, title: "First Paper" }],
    createReadingPlan: async () => {
      calls += 1;
      return { plan_id: 1 };
    },
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "";
  h.element("planner-schedule-date").value = "not-a-date";
  h.element("planner-estimated-minutes").value = "999";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.equal(calls, 0);
  assert.match(h.element("planner-create-feedback").textContent, /Unable to create reading task/);
});

test("API errors are displayed without reporting fake success", async () => {
  const h = setup(apiMock({
    listPapers: async () => [{ id: 7, title: "First Paper" }],
    createReadingPlan: async () => {
      throw new Error("paper does not exist");
    },
    listReadingPlans: async () => [],
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  const feedback = h.element("planner-create-feedback").textContent;
  assert.match(feedback, /Unable to create reading task: paper does not exist/);
  assert.doesNotMatch(feedback, /Reading task created/);
});

test("duplicate form submission is prevented while a creation is pending", async () => {
  let calls = 0;
  let resolveCreate;
  const pending = new Promise((resolve) => {
    resolveCreate = resolve;
  });
  const h = setup(apiMock({
    listPapers: async () => [{ id: 7, title: "First Paper" }],
    listReadingPlans: async () => [],
    createReadingPlan: () => {
      calls += 1;
      return pending;
    },
  }));

  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";

  const first = h.window.ScholarFlowReadingPlanner.handleCreateSubmit();
  const second = h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.equal(calls, 1);
  resolveCreate({ plan_id: 99 });
  await Promise.all([first, second]);
});

test("add task button opens the creation form", () => {
  const h = setup(apiMock({ listPapers: async () => [] }));
  const addBtn = h.element("planner-add-task-btn");
  addBtn.listeners.click[0]();
  assert.equal(h.element("planner-create-form").hidden, false);
});

function statusSelectOf(h, index = 0) {
  const card = h.element("planner-task-stack").children[index];
  const body = card.children[0];
  const content = body.children[0];
  const bottom = content.children[3];
  const actions = bottom.children[1];
  return actions.children[1];
}

test("each plan card exposes a status control reflecting the current status", async () => {
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12, plan_status: "in_progress" })],
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();
  const select = statusSelectOf(h);
  assert.equal(select.id, "planner-status-12");
  assert.equal(select.value, "in_progress");
});

test("valid status update persists and refreshes the list", async () => {
  let received = null;
  let status = "pending";
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12, plan_status: status, title: "Status Plan" })],
    updateReadingPlanStatus: async (planId, next) => {
      received = { planId, next };
      status = next;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const result = await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "completed");

  assert.equal(result.ok, true);
  assert.equal(received.planId, 12);
  assert.equal(received.next, "completed");
  assert.equal(statusSelectOf(h).value, "completed");
  assert.match(h.element("planner-task-stack").textContent, /Completed/);
});

test("invalid status is rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12 })],
    updateReadingPlanStatus: async () => {
      calls += 1;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const result = await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "urgent");

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
});

test("nonexistent plan id surfaces an error and preserves status", async () => {
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12, plan_status: "pending" })],
    updateReadingPlanStatus: async () => {
      throw new Error("Reading plan not found.");
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const result = await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "completed");

  assert.equal(result.ok, false);
  assert.equal(statusSelectOf(h).value, "pending");
  assert.match(h.element("planner-create-feedback").textContent, /Reading plan not found/);
});

test("status control updates only after backend confirms success", async () => {
  let resolveUpdate;
  const pending = new Promise((resolve) => {
    resolveUpdate = resolve;
  });
  let status = "pending";
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12, plan_status: status, title: "Async Plan" })],
    updateReadingPlanStatus: async (planId, next) => {
      await pending;
      status = next;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const run = h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "in_progress");
  assert.equal(statusSelectOf(h).value, "pending");

  resolveUpdate();
  await run;
  assert.equal(statusSelectOf(h).value, "in_progress");
});

test("duplicate status updates are prevented while one is pending", async () => {
  let calls = 0;
  let resolveUpdate;
  const pending = new Promise((resolve) => {
    resolveUpdate = resolve;
  });
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12 })],
    updateReadingPlanStatus: () => {
      calls += 1;
      return pending;
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const first = h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "in_progress");
  const second = h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "completed");

  assert.equal(calls, 1);
  const secondResult = await second;
  assert.equal(secondResult.duplicate, true);
  resolveUpdate({ success: true });
  await first;
});

test("statistics refresh after a status update", async () => {
  let status = "pending";
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12, plan_status: status, scheduled_date: "2026-12-30", estimated_minutes: 30 })],
    updateReadingPlanStatus: async (planId, next) => {
      status = next;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();
  assert.match(h.element("planner-stat-completed").textContent, /0 Done/);

  await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "completed");

  assert.match(h.element("planner-stat-completed").textContent, /1 Done/);
});

function taskContentOf(h, index = 0) {
  const card = h.element("planner-task-stack").children[index];
  return card.children[0].children[0];
}

function planEditorOf(h, index = 0) {
  return taskContentOf(h, index).children[4];
}

test("plan card renders persisted progress and notes values", async () => {
  const h = setup(apiMock({
    listReadingPlans: async () => [
      plan({ plan_id: 12, progress_percent: 40, notes: "Existing note" }),
    ],
  }));

  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const editor = planEditorOf(h);
  const progressInput = editor.children[0].children[1];
  const notesInput = editor.children[1].children[1];
  assert.equal(progressInput.id, "planner-progress-12");
  assert.equal(progressInput.type, "number");
  assert.equal(progressInput.value, "40");
  assert.equal(notesInput.id, "planner-notes-12");
  assert.equal(notesInput.value, "Existing note");
});

test("saving progress and notes sends both and refreshes persisted values", async () => {
  let received = null;
  let current = plan({
    plan_id: 12,
    plan_status: "in_progress",
    progress_percent: 40,
    notes: "Old note",
  });
  const h = setup(apiMock({
    listReadingPlans: async () => [current],
    updateReadingPlanStatus: async (planId, status, options) => {
      received = { planId, status, options };
      current = {
        ...current,
        plan_status: status,
        progress_percent: options.progress_percent === undefined
          ? current.progress_percent
          : options.progress_percent,
        notes: options.notes === undefined ? current.notes : options.notes,
      };
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const editor = planEditorOf(h);
  editor.children[0].children[1].value = "75";
  editor.children[1].children[1].value = "Updated note";
  await editor.children[2].listeners.click[0]();

  assert.equal(received.planId, 12);
  assert.equal(received.status, "in_progress");
  assert.equal(received.options.progress_percent, 75);
  assert.equal(received.options.notes, "Updated note");
  const refreshed = planEditorOf(h);
  assert.equal(refreshed.children[0].children[1].value, "75");
  assert.equal(refreshed.children[1].children[1].value, "Updated note");
  assert.match(h.element("planner-task-stack").textContent, /75% complete/);
});

test("status dropdown updates only status and never overwrites notes", async () => {
  let received = null;
  const h = setup(apiMock({
    listReadingPlans: async () => [
      plan({ plan_id: 12, plan_status: "pending", progress_percent: 20, notes: "Keep me" }),
    ],
    updateReadingPlanStatus: async (planId, status, options) => {
      received = { planId, status, options };
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const select = statusSelectOf(h);
  select.value = "in_progress";
  await select.listeners.change[0]({ target: select });

  assert.equal(received.planId, 12);
  assert.equal(received.status, "in_progress");
  assert.equal(Object.keys(received.options).length, 0);
  assert.equal(planEditorOf(h).children[1].children[1].value, "Keep me");
});

test("invalid progress values are rejected before calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12 })],
    updateReadingPlanStatus: async () => {
      calls += 1;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  for (const value of ["", "  ", "abc", "4.5", -1, 101]) {
    const result = await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "in_progress", value);
    assert.equal(result.ok, false, String(value));
  }

  assert.equal(calls, 0);
  assert.match(h.element("planner-create-feedback").textContent, /progress must be an integer/);
});

test("invalid notes are rejected before calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    listReadingPlans: async () => [plan({ plan_id: 12 })],
    updateReadingPlanStatus: async () => {
      calls += 1;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowReadingPlanner.loadPlans();

  const result = await h.window.ScholarFlowReadingPlanner.updatePlanStatus(12, "in_progress", 50, 123);

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.match(h.element("planner-create-feedback").textContent, /notes must be a string/);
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

test("plan creation emits plans:changed after success", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("plans:changed", (d) => events.push(d));
  const h = setup(Object.assign(apiMock({
    listPapers: async () => [{ id: 7, title: "P" }],
    createReadingPlan: async () => ({ plan_id: 5 }),
  }), { events: bus }));
  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.equal(events.length, 1);
  assert.equal(events[0].source, "reading_planner");
});

test("failed creation does not emit plans:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("plans:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    listPapers: async () => [{ id: 7, title: "P" }],
    createReadingPlan: async () => { throw new Error("nope"); },
  }), { events: bus }));
  await h.window.ScholarFlowReadingPlanner.loadPaperOptions();
  h.element("planner-paper-select").value = "7";
  h.element("planner-schedule-date").value = "2026-12-10";

  await h.window.ScholarFlowReadingPlanner.handleCreateSubmit();

  assert.equal(emitted, 0);
});

test("external plans:changed refreshes planner but self event does not", async () => {
  const bus = makeBus();
  let listCalls = 0;
  const h = setup(Object.assign(apiMock({
    listReadingPlans: async () => { listCalls += 1; return []; },
  }), { events: bus }));

  bus.emit("plans:changed", { source: "dashboard" });
  await new Promise((r) => setTimeout(r, 0));
  const afterExternal = listCalls;
  assert.ok(afterExternal >= 1);

  bus.emit("plans:changed", { source: "reading_planner" });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(listCalls, afterExternal);
});