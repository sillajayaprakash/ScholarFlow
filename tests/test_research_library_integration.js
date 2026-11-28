"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "research_library.html"), "utf8");
const scriptMatch = html.match(/<script id="research-library-integration">([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "research library integration script must exist");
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
    listPapers: async () => [],
    setPaperFavorite: async () => ({ success: true }),
    runAnalysis: async () => ({ analyses_completed: 1 }),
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
    status: "unread",
    is_favorite: false,
    created_at: "2026-11-28T00:00:00Z",
    published_date: "2026-11-01",
    ...overrides,
  };
}

test("research library loads api.js before app.js and has no unsafe HTML rendering", () => {
  const apiIndex = html.indexOf('src="/static/api.js"');
  const appIndex = html.indexOf('src="/static/app.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(appIndex > apiIndex);
  assert.ok(html.includes('id="papers-list"'));
  assert.ok(html.includes('id="recently-added-list"'));
  assert.ok(!integrationScript.includes("innerHTML"));
});

test("unsupported controls are disabled and unavailable", () => {
  const h = setup(apiMock());

  assert.equal(h.element("import-paper-btn").disabled, true);
  assert.equal(h.element("export-library-btn").disabled, true);
  assert.equal(h.element("load-more-btn").disabled, true);
  assert.equal(h.element("bulk-export-btn").disabled, true);
  assert.equal(h.element("grid-view-btn").disabled, true);
  assert.equal(h.element("drawer-open-pdf-btn").disabled, true);
  assert.equal(h.element("drawer-annotate-btn").disabled, true);
  assert.match(h.element("insights-content").textContent, /not exposed/i);
  assert.match(h.element("drawer-content").textContent, /Paper Details screen/i);
  assert.equal(h.element("search-mode-label").textContent, "Local API Search");
});

test("papers and derived library data render successfully", async () => {
  const h = setup(apiMock({
    listPapers: async () => [
      paper({ id: 1, title: "First Paper", status: "reading", is_favorite: true }),
      paper({ id: 2, title: "Second Paper", status: "analyzed" }),
    ],
  }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();

  assert.equal(h.element("stat-loaded").textContent, "2");
  assert.equal(h.element("stat-reading").textContent, "1");
  assert.equal(h.element("stat-unread").textContent, "0");
  assert.equal(h.element("stat-favorites").textContent, "1");
  assert.match(h.element("papers-list").textContent, /First Paper/);
  assert.match(h.element("papers-list").textContent, /Second Paper/);
  assert.match(h.element("recently-added-list").textContent, /First Paper/);
  assert.match(h.element("stat-loaded-note").textContent, /max 100/);
});

test("supported and protected paper statuses render clear library labels", () => {
  const h = setup(apiMock());
  const papers = [
    paper({ id: 1, status: "unread" }),
    paper({ id: 2, status: "reading" }),
    paper({ id: 3, status: "analyzed" }),
    paper({ id: 4, status: "archived" }),
    paper({ id: 5, status: "quarantined" }),
  ];

  h.window.ScholarFlowResearchLibrary.renderPapers(papers);

  const list = h.element("papers-list");
  const labels = papers.map((_, index) => list.children[index].children[0].children[0].children[0].textContent);
  assert.deepEqual(labels, ["Unread", "Reading", "Analyzed", "Archived", "Quarantined"]);
});

test("search and status filters are sent to the real API contract", async () => {
  const calls = [];
  const h = setup(apiMock({
    listPapers: async (filters) => {
      calls.push(filters);
      return [];
    },
  }));

  h.window.ScholarFlowResearchLibrary.state.search = "agent";
  h.window.ScholarFlowResearchLibrary.state.status = "unread";
  await h.window.ScholarFlowResearchLibrary.loadPapers();

  assert.equal(calls[0].status, "unread");
  assert.equal(calls[0].search, "agent");
});

test("empty library shows the empty state", async () => {
  const h = setup(apiMock({ listPapers: async () => [] }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();

  assert.equal(h.element("empty-state").hidden, false);
  assert.match(h.element("empty-state-title").textContent, /No papers in your library/);
  assert.match(h.element("papers-count").textContent, /max 100/);
});

test("no search results shows a no-results state", async () => {
  const h = setup(apiMock({ listPapers: async () => [] }));
  h.window.ScholarFlowResearchLibrary.state.search = "zzzz";

  await h.window.ScholarFlowResearchLibrary.loadPapers();

  assert.match(h.element("empty-state-title").textContent, /No papers match/);
});

test("loading state is visible and clears", async () => {
  let resolvePapers;
  const pending = new Promise((resolve) => {
    resolvePapers = resolve;
  });
  const h = setup(apiMock({ listPapers: () => pending }));

  const result = h.window.ScholarFlowResearchLibrary.loadPapers();
  assert.match(h.element("papers-list").textContent, /Loading papers/);

  resolvePapers([paper({ title: "Loaded Paper" })]);
  await result;
  assert.match(h.element("papers-list").textContent, /Loaded Paper/);
});

test("API failure renders retry state and recovers", async () => {
  let shouldFail = true;
  const h = setup(apiMock({
    listPapers: async () => {
      if (shouldFail) throw new Error("temporary failure");
      return [paper({ title: "Recovered Paper" })];
    },
  }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  assert.match(h.element("papers-list").textContent, /Unable to load papers: temporary failure/);

  shouldFail = false;
  const retry = h.element("papers-list").children[0].children[0];
  await retry.listeners.click[0]();

  assert.match(h.element("papers-list").textContent, /Recovered Paper/);
});

test("favorite action calls the backend and reports success only after confirmation", async () => {
  let calls = 0;
  const h = setup(apiMock({
    listPapers: async () => [paper({ id: 7, title: "Favorite Paper" })],
    setPaperFavorite: async () => {
      calls += 1;
      return { success: true, is_favorite: true };
    },
  }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const article = h.element("papers-list").children[0];
  const top = article.children[0];
  const actions = top.children[1];
  const star = actions.children[0];
  await star.listeners.click[0]();

  assert.equal(calls, 1);
  assert.match(h.element("index-status").textContent, /added to favorites/);
});

test("favorite failure is visible and not reported as success", async () => {
  const h = setup(apiMock({
    listPapers: async () => [paper({ id: 7, title: "Favorite Paper" })],
    setPaperFavorite: async () => ({ success: false }),
  }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const article = h.element("papers-list").children[0];
  const star = article.children[0].children[1].children[0];
  await star.listeners.click[0]();

  assert.match(h.element("index-status").textContent, /Action failed/);
  assert.doesNotMatch(h.element("index-status").textContent, /added to favorites/);
});

test("duplicate favorite requests are prevented", async () => {
  let calls = 0;
  let resolveFavorite;
  const pending = new Promise((resolve) => {
    resolveFavorite = resolve;
  });
  const h = setup(apiMock({
    listPapers: async () => [paper({ id: 7, title: "Favorite Paper" })],
    setPaperFavorite: () => {
      calls += 1;
      return pending;
    },
  }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const star = h.element("papers-list").children[0].children[0].children[1].children[0];
  const first = star.listeners.click[0]();
  const second = star.listeners.click[0]();
  assert.equal(calls, 1);

  resolveFavorite({ success: true, is_favorite: true });
  await Promise.all([first, second]);
});

test("paper navigation uses the existing details screen", async () => {
  const h = setup(apiMock({ listPapers: async () => [paper({ id: 42, title: "Navigation Paper" })] }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const title = h.element("papers-list").children[0].children[1].children[0];
  title.listeners.click[0]();

  assert.equal(h.window.location.href, "/paper_details.html?id=42");
});

test("dynamic paper text is rendered safely", async () => {
  const h = setup(apiMock());
  const malicious = "<img src=x onerror=alert(1)>";

  h.window.ScholarFlowResearchLibrary.renderPapers([paper({ title: malicious, authors: malicious, abstract: malicious })]);

  const article = h.element("papers-list").children[0];
  const title = article.children[1].children[0];
  assert.equal(title.textContent, malicious);
  assert.equal(article.children.some((child) => child.tagName === "img"), false);
});

test("missing metadata is clearly marked", async () => {
  const h = setup(apiMock());

  h.window.ScholarFlowResearchLibrary.renderPapers([paper({
    title: "Metadata Paper",
    authors: null,
    abstract: null,
    categories: null,
    source: null,
    arxiv_id: null,
    relevance_score: null,
    published_date: null,
  })]);

  const text = h.element("papers-list").textContent;
  assert.match(text, /Authors unavailable/);
  assert.match(text, /Abstract unavailable/);
  assert.match(text, /date unavailable/i);
  assert.match(text, /Relevance N\/A/);
  assert.match(text, /No categories/);
});

test("rendered cards disable unsupported actions", async () => {
  const h = setup(apiMock({ listPapers: async () => [paper()] }));

  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const article = h.element("papers-list").children[0];
  const actionBar = article.children[4];
  const left = actionBar.children[0];
  const planner = left.children[2];
  const remove = actionBar.children[1];

  assert.equal(planner.disabled, true);
  assert.equal(remove.disabled, true);
  assert.equal(article.children[0].children[1].children[1].disabled, true);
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
      (listeners[type] || []).slice().forEach((handler) => handler(detail || {}));
    },
  };
}

test("external papers:changed refreshes the library but self event does not", async () => {
  const bus = makeBus();
  let calls = 0;
  const h = setup(Object.assign(apiMock({
    listPapers: async () => {
      calls += 1;
      return [paper()];
    },
  }), { events: bus }));
  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const initial = calls;

  bus.emit("papers:changed", { source: "dashboard" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);

  bus.emit("papers:changed", { source: "research_library" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls, initial + 1);
});

test("plan and brief events do not reload the library", async () => {
  const bus = makeBus();
  let calls = 0;
  const h = setup(Object.assign(apiMock({
    listPapers: async () => {
      calls += 1;
      return [paper()];
    },
  }), { events: bus }));
  await h.window.ScholarFlowResearchLibrary.loadPapers();
  const initial = calls;

  bus.emit("plans:changed", { source: "reading_planner" });
  bus.emit("briefs:changed", { source: "weekly_brief" });
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(calls, initial);
});