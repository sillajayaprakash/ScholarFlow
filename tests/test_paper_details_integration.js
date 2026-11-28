"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "paper_details.html"), "utf8");
const scriptMatch = html.match(/<script id="paper-details-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "paper details integration script must exist");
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
    this.value = "";
    this.placeholder = "";
    this.onclick = null;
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

function setup(api, search = "?id=42") {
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
    location: { search, href: "", origin: "http://localhost" },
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
    URL,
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
    getPaper: async () => ({}),
    setPaperFavorite: async () => ({ success: true }),
    runAnalysis: async () => ({ analyses_completed: 1 }),
    ...overrides,
  };
}

function paper(overrides = {}) {
  return {
    id: 42,
    arxiv_id: "2502.00001",
    title: "Real Paper",
    authors: "Real Author",
    abstract: "Real abstract",
    categories: "AI, Lean",
    source: "arxiv",
    published_date: "2026-11-01",
    relevance_score: 0.9,
    pdf_url: "https://example.org/paper.pdf",
    paper_url: "https://example.org/paper",
    is_favorite: false,
    analysis: null,
    ...overrides,
  };
}

test("paper details loads api.js before app.js and has no unsafe HTML rendering", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="paper-title"'));
  assert.ok(html.includes('id="analysis-content"'));
  assert.ok(!integrationScript.includes("innerHTML"));
  assert.ok(html.includes('href="/research_library.html"'));
});

test("valid ID loads real paper data and analysis", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({
      analysis: {
        summary: "Summary text",
        research_problem: "Problem text",
        methodology: "Method text",
        key_findings: "Findings text",
        limitations: "Limitations text",
        contributions: "Contributions text",
        relevance_explanation: "Relevance text",
        model_name: "TestModel",
        created_at: "2026-11-27",
      },
    }),
  }), "?id=42");

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(h.element("paper-title").textContent, "Real Paper");
  assert.match(h.element("paper-authors").textContent, /Real Author/);
  assert.match(h.element("paper-meta-chips").textContent, /arxiv/);
  assert.match(h.element("analysis-content").textContent, /Summary text/);
  assert.equal(h.element("inspector-status-text").textContent, "Analyzed");
  assert.equal(h.element("favorite-text").textContent, "Favorite");
  assert.equal(h.element("open-original-btn").disabled, false);
});

test("missing ID is handled without a request", async () => {
  let calls = 0;
  const h = setup(apiMock({
    getPaper: async () => {
      calls += 1;
      return paper();
    },
  }), "");

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(calls, 0);
  assert.equal(h.element("paper-title").textContent, "Invalid paper ID");
  assert.equal(h.element("analyze-btn").disabled, true);
});

test("invalid ID is handled without a request", async () => {
  let calls = 0;
  const h = setup(apiMock({
    getPaper: async () => {
      calls += 1;
      return paper();
    },
  }), "?id=abc");

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(calls, 0);
  assert.equal(h.element("paper-title").textContent, "Invalid paper ID");
});

test("paper not found is handled", async () => {
  const error = Object.assign(new Error("not found"), { status: 404, code: "paper_not_found" });
  const h = setup(apiMock({
    getPaper: async () => {
      throw error;
    },
  }));

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(h.element("paper-title").textContent, "Paper not found");
  assert.equal(h.element("analyze-btn").disabled, true);
});

test("loading state is visible and clears", async () => {
  let resolvePaper;
  const pending = new Promise((resolve) => {
    resolvePaper = resolve;
  });
  const h = setup(apiMock({ getPaper: () => pending }));

  const result = h.window.ScholarFlowPaperDetails.load();
  assert.match(h.element("analysis-content").textContent, /Loading paper/);

  resolvePaper(paper());
  await result;
  assert.equal(h.element("paper-title").textContent, "Real Paper");
});

test("server error renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    getPaper: async () => {
      if (shouldFail) throw Object.assign(new Error("server unavailable"), { status: 500 });
      return paper({ title: "Recovered Paper" });
    },
  }));

  await h.window.ScholarFlowPaperDetails.load();
  assert.match(h.element("analysis-content").textContent, /Unable to load paper: server unavailable/);

  shouldFail = false;
  const retry = h.element("analysis-content").children[0].children[0];
  await retry.listeners.click[0]();

  assert.equal(h.element("paper-title").textContent, "Recovered Paper");
});

test("missing metadata is clearly unavailable", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({
      title: "Metadata Paper",
      authors: null,
      abstract: null,
      categories: null,
      source: null,
      arxiv_id: null,
      relevance_score: null,
      published_date: null,
      pdf_url: null,
      paper_url: null,
    }),
  }));

  await h.window.ScholarFlowPaperDetails.load();

  const text = h.element("paper-authors").textContent + h.element("paper-meta-chips").textContent;
  assert.match(text, /Authors unavailable/);
  assert.match(text, /Date unavailable/);
  assert.match(text, /Relevance unavailable/);
  assert.equal(h.element("open-original-btn").disabled, true);
});

test("analysis action calls backend and verifies persisted analysis", async () => {
  let analysisCalls = 0;
  let getCalls = 0;
  const h = setup(apiMock({
    getPaper: async () => {
      getCalls += 1;
      return getCalls === 1 ? paper({ analysis: null }) : paper({ analysis: { summary: "Persisted summary", model_name: "M", created_at: "2026-11-28" } });
    },
    runAnalysis: async () => {
      analysisCalls += 1;
      return { analyses_completed: 1, errors: [] };
    },
  }));

  await h.window.ScholarFlowPaperDetails.load();
  await h.element("analyze-btn").listeners.click[0]();

  assert.equal(analysisCalls, 1);
  assert.equal(getCalls, 2);
  assert.match(h.element("analysis-content").textContent, /Persisted summary/);
  assert.equal(h.element("inspector-status-text").textContent, "Analyzed");
});

test("analysis failure is visible and not success", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({ analysis: null }),
    runAnalysis: async () => ({ analyses_completed: 0, errors: ["failed"] }),
  }));

  await h.window.ScholarFlowPaperDetails.load();
  await h.element("analyze-btn").listeners.click[0]();

  assert.match(h.element("analysis-content").textContent, /Analysis failed: failed/);
  assert.notEqual(h.element("inspector-status-text").textContent, "Analyzed");
});

test("duplicate analysis requests are prevented", async () => {
  let calls = 0;
  let resolveAnalysis;
  const pending = new Promise((resolve) => {
    resolveAnalysis = resolve;
  });
  let getCalls = 0;
  const h = setup(apiMock({
    getPaper: async () => {
      getCalls += 1;
      return getCalls === 1 ? paper({ analysis: null }) : paper({ analysis: { summary: "Persisted" } });
    },
    runAnalysis: () => {
      calls += 1;
      return pending;
    },
  }));

  await h.window.ScholarFlowPaperDetails.load();
  const first = h.element("analyze-btn").listeners.click[0]();
  const second = h.element("analyze-btn").listeners.click[0]();
  assert.equal(calls, 1);

  resolveAnalysis({ analyses_completed: 1 });
  await Promise.all([first, second]);
});

test("analysis completion requires persisted analysis", async () => {
  let getCalls = 0;
  const h = setup(apiMock({
    getPaper: async () => {
      getCalls += 1;
      return getCalls === 1 ? paper({ analysis: null }) : paper({ analysis: null });
    },
    runAnalysis: async () => ({ analyses_completed: 1 }),
  }));

  await h.window.ScholarFlowPaperDetails.load();
  await h.element("analyze-btn").listeners.click[0]();

  assert.match(h.element("analysis-content").textContent, /Analysis failed: Analysis did not persist/);
});

test("favorite success updates state only after backend confirmation", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({ is_favorite: false }),
    setPaperFavorite: async () => ({ success: true, is_favorite: true }),
  }));

  await h.window.ScholarFlowPaperDetails.load();
  await h.element("favorite-btn").listeners.click[0]();

  assert.equal(h.element("favorite-text").textContent, "Favorited");
  assert.match(h.element("inspector-status-text").textContent, /Favorited/);
});

test("favorite failure does not change state", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({ is_favorite: false }),
    setPaperFavorite: async () => ({ success: false }),
  }));

  await h.window.ScholarFlowPaperDetails.load();
  await h.element("favorite-btn").listeners.click[0]();

  assert.equal(h.element("favorite-text").textContent, "Favorite");
  assert.match(h.element("inspector-status-text").textContent, /Favorite failed/);
});

test("PDF/source link is enabled only for a valid URL", async () => {
  const h = setup(apiMock({ getPaper: async () => paper({ pdf_url: "javascript:alert(1)", paper_url: null }) }));

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(h.element("open-original-btn").disabled, true);
  assert.match(h.element("open-original-btn").title, /No PDF or source URL/);
});

test("hostile paper text is rendered safely", async () => {
  const h = setup(apiMock({ getPaper: async () => paper({ title: "<img src=x onerror=alert(1)>", authors: "<b>bad</b>" }) }));
  const malicious = "<img src=x onerror=alert(1)>";

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(h.element("paper-title").textContent, malicious);
  assert.equal(h.element("paper-title").children.some((child) => child.tagName === "img"), false);
});

test("unsupported actions are disabled or unavailable", async () => {
  const h = setup(apiMock({ getPaper: async () => paper() }));

  await h.window.ScholarFlowPaperDetails.load();

  assert.equal(h.element("plan-reading-btn").disabled, true);
  assert.equal(h.element("markReadBtn").disabled, false);
  assert.equal(h.element("cite-btn").disabled, true);
  assert.match(h.element("notes-content").textContent, /not supported/);
  assert.match(h.element("planner-content").textContent, /not available/);
  assert.match(h.element("bibtex-content").textContent, /not supported/);
});

test("mark read control reflects an unread paper", async () => {
  const h = setup(apiMock({ getPaper: async () => paper({ status: "unread" }) }));
  await h.window.ScholarFlowPaperDetails.load();
  assert.equal(h.element("markReadText").textContent, "Mark as Read");
});

test("mark read control reflects a read paper", async () => {
  const h = setup(apiMock({ getPaper: async () => paper({ status: "reading" }) }));
  await h.window.ScholarFlowPaperDetails.load();
  assert.equal(h.element("markReadText").textContent, "Mark as Unread");
});

test("marking read sends the expected status and updates only after confirmation", async () => {
  let received = null;
  let resolveUpdate;
  const pending = new Promise((resolve) => {
    resolveUpdate = resolve;
  });
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    updatePaperStatus: async (paperId, status) => {
      received = { paperId, status };
      await pending;
      return { success: true, paper_id: paperId, status };
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const run = h.window.ScholarFlowPaperDetails.markRead();
  assert.equal(received.paperId, 42);
  assert.equal(received.status, "reading");
  assert.equal(h.element("markReadText").textContent, "Mark as Read");

  resolveUpdate();
  await run;
  assert.equal(h.element("markReadText").textContent, "Mark as Unread");
  assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, "reading");
});

test("marking unread sends the unread status", async () => {
  let received = null;
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "reading" }),
    updatePaperStatus: async (paperId, status) => {
      received = { paperId, status };
      return { success: true, paper_id: paperId, status };
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  await h.window.ScholarFlowPaperDetails.markRead();

  assert.equal(received.status, "unread");
  assert.equal(h.element("markReadText").textContent, "Mark as Read");
});

test("failed status update preserves the previous UI state", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    updatePaperStatus: async () => {
      throw new Error("paper not found");
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const result = await h.window.ScholarFlowPaperDetails.markRead();

  assert.equal(result, undefined);
  assert.equal(h.element("markReadText").textContent, "Mark as Read");
  assert.match(h.element("analysis-content").textContent, /Status update failed: paper not found/);
});

test("duplicate mark read requests are prevented", async () => {
  let calls = 0;
  let resolveUpdate;
  const pending = new Promise((resolve) => {
    resolveUpdate = resolve;
  });
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    updatePaperStatus: () => {
      calls += 1;
      return pending;
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const first = h.window.ScholarFlowPaperDetails.markRead();
  const second = h.window.ScholarFlowPaperDetails.markRead();

  assert.equal(calls, 1);
  resolveUpdate({ success: true, status: "reading" });
  await Promise.all([first, second]);
});

test("mark read button is wired to the handler", async () => {
  let called = 0;
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    updatePaperStatus: async (paperId, status) => {
      called += 1;
      return { success: true, status };
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  h.element("markReadBtn").click();

  assert.equal(called, 1);
});

test("status control exposes supported user statuses and reflects persisted value", async () => {
  const h = setup(apiMock({ getPaper: async () => paper({ status: "analyzed" }) }));
  await h.window.ScholarFlowPaperDetails.load();

  const select = h.element("paper-status-select");
  assert.equal(select.value, "analyzed");
  assert.deepEqual(select.children.map((option) => option.value), ["unread", "reading", "analyzed", "archived"]);
  assert.equal(select.children[2].textContent, "Analyzed");
  assert.equal(select.disabled, false);
});

test("each supported user-selectable status is sent and persists", async () => {
  const cases = [
    ["unread", "reading"],
    ["reading", "unread"],
    ["analyzed", "reading"],
    ["archived", "reading"],
  ];
  for (const [nextStatus, initialStatus] of cases) {
    let received = null;
    const h = setup(apiMock({
      getPaper: async () => paper({ status: initialStatus }),
      updatePaperStatus: async (paperId, status) => {
        received = { paperId, status };
        return { success: true, paper_id: paperId, status };
      },
    }));
    await h.window.ScholarFlowPaperDetails.load();

    const result = await h.window.ScholarFlowPaperDetails.setStatus(nextStatus);

    assert.equal(result.ok, true, nextStatus);
    assert.deepEqual(received, { paperId: 42, status: nextStatus });
    assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, nextStatus);
    assert.equal(h.element("paper-status-select").value, nextStatus);
  }
});

test("archived and analyzed statuses persist after reload", async () => {
  for (const status of ["archived", "analyzed"]) {
    const h = setup(apiMock({ getPaper: async () => paper({ status }) }));
    await h.window.ScholarFlowPaperDetails.load();

    assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, status);
    assert.equal(h.element("paper-status-select").value, status);
    assert.equal(h.element("paper-status-select").getAttribute("data-status"), status);
  }
});

test("invalid status values are rejected without calling the API", async () => {
  let calls = 0;
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    updatePaperStatus: async () => {
      calls += 1;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const bogus = await h.window.ScholarFlowPaperDetails.setStatus("bogus");
  const quarantined = await h.window.ScholarFlowPaperDetails.setStatus("quarantined");

  assert.equal(bogus.ok, false);
  assert.equal(quarantined.ok, false);
  assert.equal(calls, 0);
  assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, "unread");
});

test("quarantined status is displayed but protected from user changes", async () => {
  let calls = 0;
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "quarantined" }),
    updatePaperStatus: async () => {
      calls += 1;
      return { success: true };
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const select = h.element("paper-status-select");
  assert.equal(select.value, "quarantined");
  assert.equal(select.disabled, true);
  assert.equal(select.title, "Quarantined papers are protected system state.");
  const protectedOption = select.children.find((option) => option.value === "quarantined");
  assert.ok(protectedOption);
  assert.equal(protectedOption.disabled, true);
  assert.equal(h.element("markReadBtn").disabled, true);

  await h.window.ScholarFlowPaperDetails.markRead();
  const result = await h.window.ScholarFlowPaperDetails.setStatus("reading");

  assert.equal(result.ok, false);
  assert.equal(calls, 0);
  assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, "quarantined");
});

test("failed status change restores the persisted selection", async () => {
  const h = setup(apiMock({
    getPaper: async () => paper({ status: "reading" }),
    updatePaperStatus: async () => {
      throw new Error("status write failed");
    },
  }));
  await h.window.ScholarFlowPaperDetails.load();

  const result = await h.window.ScholarFlowPaperDetails.setStatus("archived");

  assert.equal(result.ok, false);
  assert.equal(h.window.ScholarFlowPaperDetails.state.paper.status, "reading");
  assert.equal(h.element("paper-status-select").value, "reading");
  assert.match(h.element("inspector-status-text").textContent, /Status update failed/);
});

test("successful status change emits papers:changed", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("papers:changed", (detail) => events.push(detail));
  const h = setup(Object.assign(apiMock({
    getPaper: async () => paper({ status: "reading" }),
    updatePaperStatus: async (paperId, status) => ({ success: true, paper_id: paperId, status }),
  }), { events: bus }));
  await h.window.ScholarFlowPaperDetails.load();

  await h.window.ScholarFlowPaperDetails.setStatus("archived");

  assert.equal(events.length, 1);
  assert.equal(events[0].source, "paper_details");
});

test("failed status change does not emit papers:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("papers:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    getPaper: async () => paper({ status: "reading" }),
    updatePaperStatus: async () => { throw new Error("nope"); },
  }), { events: bus }));
  await h.window.ScholarFlowPaperDetails.load();

  await h.window.ScholarFlowPaperDetails.setStatus("archived");

  assert.equal(emitted, 0);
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

test("successful analysis emits papers:changed", async () => {
  const bus = makeBus();
  const events = [];
  bus.on("papers:changed", (d) => events.push(d));
  const h = setup(Object.assign(apiMock({
    getPaper: async () => paper({ status: "unread", analysis: { summary: "s", model_name: "m", created_at: "2026-11-01T00:00:00Z" } }),
    runAnalysis: async () => ({ analyses_completed: 1 }),
  }), { events: bus }));
  await h.window.ScholarFlowPaperDetails.load();

  await h.window.ScholarFlowPaperDetails.analyze();

  assert.ok(events.length >= 1);
  assert.equal(events[0].source, "paper_details");
});

test("failed analysis does not emit papers:changed", async () => {
  const bus = makeBus();
  let emitted = 0;
  bus.on("papers:changed", () => { emitted += 1; });
  const h = setup(Object.assign(apiMock({
    getPaper: async () => paper({ status: "unread" }),
    runAnalysis: async () => { throw new Error("boom"); },
  }), { events: bus }));
  await h.window.ScholarFlowPaperDetails.load();

  await h.window.ScholarFlowPaperDetails.analyze();

  assert.equal(emitted, 0);
});

test("external papers:changed refreshes paper details but self event does not", async () => {
  const bus = makeBus();
  let calls = 0;
  const h = setup(Object.assign(apiMock({
    getPaper: async () => {
      calls += 1;
      return paper({ status: "unread" });
    },
  }), { events: bus }));
  await h.window.ScholarFlowPaperDetails.load();
  const initial = calls;

  bus.emit("papers:changed", { source: "research_library" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);

  bus.emit("papers:changed", { source: "paper_details" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);
});