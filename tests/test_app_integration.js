"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const appJs = fs.readFileSync(path.join(__dirname, "..", "web", "static", "app.js"), "utf8");
const apiJs = fs.readFileSync(path.join(__dirname, "..", "web", "static", "api.js"), "utf8");

function setup() {
  const fetchCalls = [];
  const globalFetch = globalThis.fetch;
  globalThis.fetch = async (...args) => {
    fetchCalls.push(args);
    return new Response(JSON.stringify({}), { status: 200 });
  };

  const elements = new Map();
  const window = {
    ScholarFlowAPI: undefined,
    location: { href: "", pathname: "/dashboard.html" },
    fetch: globalThis.fetch,
    open() {},
    addEventListener() {},
    document: {
      readyState: "complete",
      createElement(tagName) {
        const el = {
          tagName,
          children: [],
          parentNode: null,
          className: "",
          style: {},
          hidden: false,
          disabled: false,
          title: "",
          type: "",
          href: "",
          id: "",
          attributes: {},
          listeners: {},
          _text: "",
        };
        Object.defineProperty(el, "firstChild", {
          get() { return this.children[0] || null; },
        });
        Object.defineProperty(el, "textContent", {
          get() { return this._text + this.children.map((child) => child.textContent).join(""); },
          set(value) { this.children = []; this._text = value == null ? "" : String(value); },
        });
        el.appendChild = (child) => { child.parentNode = this; this.children.push(child); return child; };
        el.removeChild = (child) => { this.children = this.children.filter((item) => item !== child); child.parentNode = null; return child; };
        el.addEventListener = (type, handler) => { if (!this.listeners[type]) this.listeners[type] = []; this.listeners[type].push(handler); };
        el.setAttribute = (name, value) => { this.attributes[name] = String(value); };
        el.getAttribute = (name) => this.attributes[name];
        el.querySelectorAll = () => [];
        el.click = () => { (this.listeners.click || []).forEach((handler) => handler({ target: this })); };
        return el;
      },
      getElementById(id) {
        if (!elements.has(id)) elements.set(id, window.createElement("div"));
        return elements.get(id);
      },
      querySelectorAll() { return []; },
      addEventListener() {},
      querySelector() { return null; },
    },
  };

  window.createElement = window.document.createElement;

  const context = window;
  vm.createContext(context);
  vm.runInContext(apiJs, context);
  vm.runInContext(appJs, context);

  // In the VM IIFE, `root` resolves to `globalThis` (Node's global),
  // not the VM context window. Copy ScholarFlowAPI to window so tests
  // can access it the same way browser code would.
  if (!window.ScholarFlowAPI && globalThis.ScholarFlowAPI) {
    window.ScholarFlowAPI = globalThis.ScholarFlowAPI;
  }

  globalThis.fetch = globalFetch;

  return {
    window,
    document: window.document,
    fetchCalls,
    element(id) {
      if (!elements.has(id)) elements.set(id, window.createElement("div"));
      return elements.get(id);
    },
  };
}

test("app.js initializes the shared API client", () => {
  const { window } = setup();
  assert.ok(window.ScholarFlowAPI, "ScholarFlowAPI must be exposed on window");
  assert.ok(window.ScholarFlowAPI.request, "api.request must exist");
  assert.ok(window.ScholarFlowAPI.events, "api.events must exist");
  assert.ok(typeof window.ScholarFlowAPI.events.on === "function", "api.events.on must be a function");
  assert.ok(typeof window.ScholarFlowAPI.events.emit === "function", "api.events.emit must be a function");
});

test("app.js event system delivers to registered listeners", () => {
  const { window } = setup();
  const received = [];
  const off = window.ScholarFlowAPI.events.on("papers:changed", (detail) => received.push(detail));
  window.ScholarFlowAPI.events.emit("papers:changed", { source: "test" });
  assert.equal(received.length, 1);
  assert.equal(received[0].source, "test");
  off();
});

test("app.js event system: unsubscribe stops delivery", () => {
  const { window } = setup();
  let calls = 0;
  const off = window.ScholarFlowAPI.events.on("plans:changed", () => { calls += 1; });
  window.ScholarFlowAPI.events.emit("plans:changed", {});
  off();
  window.ScholarFlowAPI.events.emit("plans:changed", {});
  assert.equal(calls, 1);
});

test("app.js event system: emit with no listeners is a no-op", () => {
  const { window } = setup();
  assert.doesNotThrow(() => window.ScholarFlowAPI.events.emit("nobody:changed", {}));
});

test("app.js event system: a throwing listener does not break other listeners", () => {
  const { window } = setup();
  let second = 0;
  window.ScholarFlowAPI.events.on("briefs:changed", () => { throw new Error("boom"); });
  window.ScholarFlowAPI.events.on("briefs:changed", () => { second += 1; });
  assert.doesNotThrow(() => window.ScholarFlowAPI.events.emit("briefs:changed", {}));
  assert.equal(second, 1);
});

test("app.js event system: different event types are isolated", () => {
  const { window } = setup();
  let papers = 0;
  let plans = 0;
  window.ScholarFlowAPI.events.on("papers:changed", () => { papers += 1; });
  window.ScholarFlowAPI.events.on("plans:changed", () => { plans += 1; });
  window.ScholarFlowAPI.events.emit("papers:changed", {});
  assert.equal(papers, 1);
  assert.equal(plans, 0);
});

test("app.js init functions exist and are callable no-ops", () => {
  const { window } = setup();
  const initFns = [
    "initDashboard",
    "initLiteratureWatch",
    "initResearchLibrary",
    "initPaperDetails",
    "initReadingPlanner",
    "initWeeklyBrief",
    "initAgentMonitor",
  ];
  for (const name of initFns) {
    assert.ok(typeof window[name] === "function", `${name} must be a function`);
    assert.doesNotThrow(() => window[name](), `${name} must not throw`);
  }
});

test("app.js init functions do not make raw fetch calls", () => {
  const { window, fetchCalls } = setup();
  for (const name of ["initDashboard", "initLiteratureWatch", "initResearchLibrary", "initPaperDetails", "initReadingPlanner", "initWeeklyBrief", "initAgentMonitor"]) {
    window[name]();
  }
  assert.equal(fetchCalls.length, 0, "init functions must not make raw fetch calls");
});

test("app.js preserves navigation router and toast helper", () => {
  const { window } = setup();
  assert.ok(typeof window.showToast === "function", "showToast must be preserved");
  assert.ok(typeof window.formatDate === "function", "formatDate must be preserved");
});