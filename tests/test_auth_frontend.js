"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const appJs = fs.readFileSync(path.join(__dirname, "..", "web", "static", "app.js"), "utf8");
const apiJs = fs.readFileSync(path.join(__dirname, "..", "web", "static", "api.js"), "utf8");

function jsonResponse(data, status = 200) {
  const body = JSON.stringify(data);
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() {
      return body;
    },
  };
}

function setup(options = {}) {
  const store = Object.assign({}, options.sessionStore || {});
  const sessionStorage = {
    getItem(k) {
      if (options.storageThrows) throw new Error("blocked");
      return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
    },
    setItem(k, v) {
      if (options.storageThrows) throw new Error("blocked");
      store[k] = String(v);
    },
    removeItem(k) {
      if (options.storageThrows) throw new Error("blocked");
      delete store[k];
    },
  };

  const elements = new Map();
  const created = [];
  let reloadCount = 0;
  let header = null;

  function makeEl(tagName) {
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
      value: "",
      attributes: {},
      listeners: {},
      _text: "",
    };
    Object.defineProperty(el, "firstChild", { get() { return this.children[0] || null; } });
    Object.defineProperty(el, "textContent", {
      get() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set(v) { this.children = []; this._text = v == null ? "" : String(v); },
    });
    el.appendChild = (c) => { c.parentNode = el; el.children.push(c); return c; };
    el.removeChild = (c) => { el.children = el.children.filter((x) => x !== c); c.parentNode = null; return c; };
    el.addEventListener = (t, h) => { if (!el.listeners[t]) el.listeners[t] = []; el.listeners[t].push(h); };
    el.setAttribute = (n, v) => { el.attributes[n] = String(v); };
    el.getAttribute = (n) => el.attributes[n];
    el.querySelectorAll = () => [];
    el.focus = () => {};
    el.click = () => { (el.listeners.click || []).forEach((h) => h({ target: el })); };
    created.push(el);
    return el;
  }

  const body = makeEl("body");
  const document = {
    readyState: "complete",
    body,
    createElement: makeEl,
    getElementById(id) {
      const found = created.find((el) => el.id === id);
      if (found) return found;
      return elements.has(id) ? elements.get(id) : null;
    },
    querySelector(sel) {
      if (sel === "header") return header;
      return null;
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
  };

  const window = {
    ScholarFlowAPI: undefined,
    location: { href: "", pathname: "/dashboard.html", reload() { reloadCount += 1; } },
    fetch: globalThis.fetch,
    open() {},
    addEventListener() {},
    document,
  };
  window.createElement = document.createElement;
  window.window = window;

  const fetchCalls = [];
  globalThis.fetch = async (url, opts) => {
    fetchCalls.push({ url, opts });
    return (options.fetchHandler || (() => jsonResponse({ total_papers: 0 })))(url, opts);
  };
  window.fetch = globalThis.fetch;

  const context = window;
  context.setTimeout = setTimeout;
  context.clearTimeout = clearTimeout;
  context.AbortController = AbortController;
  context.URLSearchParams = URLSearchParams;
  context.console = console;
  vm.createContext(context);
  vm.runInContext(apiJs, context);
  vm.runInContext(appJs, context);
  if (!window.ScholarFlowAPI && globalThis.ScholarFlowAPI) {
    window.ScholarFlowAPI = globalThis.ScholarFlowAPI;
  }
  window.sessionStorage = sessionStorage;

  return {
    window,
    document,
    sessionStorage,
    store,
    fetchCalls,
    created,
    reloadCount: () => reloadCount,
    setHeader(h) { header = h; },
    element(id) {
      const found = created.find((el) => el.id === id);
      if (found) return found;
      if (!elements.has(id)) {
        const el = makeEl("div");
        el.id = id;
        elements.set(id, el);
      }
      return elements.get(id);
    },
  };
}

test("token is loaded from sessionStorage on init", () => {
  const h = setup({ sessionStore: { "scholarflow.apiKey": "stored-key" } });
  h.window.ScholarFlowAuth.init();
  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), "stored-key");
});

test("storage unavailable falls back to in-memory auth", () => {
  const h = setup({ storageThrows: true });
  h.window.ScholarFlowAuth.init();
  assert.equal(h.window.ScholarFlowAuth.isStorageAvailable(), false);
});

test("unauthorized event shows a single accessible modal", () => {
  const h = setup();
  h.window.ScholarFlowAuth.init();
  h.window.ScholarFlowAPI.events.emit("auth:unauthorized", {});
  const modal = h.document.getElementById("sf-auth-modal");
  assert.ok(modal);
  assert.equal(modal.getAttribute("role"), "dialog");
  assert.equal(modal.getAttribute("aria-modal"), "true");
});

test("multiple 401 events do not duplicate the modal", () => {
  const h = setup();
  h.window.ScholarFlowAuth.init();
  h.window.ScholarFlowAPI.events.emit("auth:unauthorized", {});
  h.window.ScholarFlowAPI.events.emit("auth:unauthorized", {});
  const modals = h.created.filter((el) => el.id === "sf-auth-modal");
  assert.equal(modals.length, 1);
});

test("empty submission makes no request and shows an error", async () => {
  const h = setup();
  h.window.ScholarFlowAuth.init();
  await h.window.ScholarFlowAuth.login("   ");
  assert.equal(h.fetchCalls.length, 0);
  assert.equal(h.element("sf-auth-error").hidden, false);
});

test("invalid token is not persisted", async () => {
  const h = setup({ fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401) });
  h.window.ScholarFlowAuth.init();
  await h.window.ScholarFlowAuth.login("bad");
  assert.equal(h.store["scholarflow.apiKey"], undefined);
  assert.match(h.element("sf-auth-error").textContent, /Invalid API key/);
});

test("valid token is persisted and triggers reload", async () => {
  const h = setup({ fetchHandler: () => jsonResponse({ total_papers: 1 }) });
  h.window.ScholarFlowAuth.init();
  await h.window.ScholarFlowAuth.login("good");
  assert.equal(h.store["scholarflow.apiKey"], "good");
  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), "good");
  assert.ok(h.reloadCount() >= 1);
});

test("logout clears the token and reloads", () => {
  const h = setup({ sessionStore: { "scholarflow.apiKey": "stored-key" } });
  h.window.ScholarFlowAuth.init();
  h.window.ScholarFlowAuth.logout();
  assert.equal(h.store["scholarflow.apiKey"], undefined);
  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), null);
  assert.ok(h.reloadCount() >= 1);
});

test("repeated init does not duplicate the logout control", () => {
  const h = setup();
  const header = h.element("header");
  h.setHeader(header);
  h.window.ScholarFlowAuth.init();
  h.window.ScholarFlowAuth.init();
  const buttons = h.created.filter((el) => el.id === "sf-logout-btn");
  assert.equal(buttons.length, 1);
});

test("HTTP 401 clears the in-memory token", async () => {
  const h = setup({
    sessionStore: { "scholarflow.apiKey": "stored-key" },
    fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401),
  });
  h.window.ScholarFlowAuth.init();
  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), "stored-key");

  await assert.rejects(() => h.window.ScholarFlowAPI.getStats());

  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), null);
});

test("HTTP 401 removes the sessionStorage token", async () => {
  const h = setup({
    sessionStore: { "scholarflow.apiKey": "stored-key" },
    fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401),
  });
  h.window.ScholarFlowAuth.init();

  await assert.rejects(() => h.window.ScholarFlowAPI.getStats());

  assert.equal(h.store["scholarflow.apiKey"], undefined);
});

test("multiple simultaneous 401s open only one modal", async () => {
  const h = setup({
    fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401),
  });
  h.window.ScholarFlowAuth.init();

  await Promise.all([
    assert.rejects(() => h.window.ScholarFlowAPI.getStats()),
    assert.rejects(() => h.window.ScholarFlowAPI.getStats()),
    assert.rejects(() => h.window.ScholarFlowAPI.getStats()),
  ]);

  const modals = h.created.filter((el) => el.id === "sf-auth-modal");
  assert.equal(modals.length, 1);
});

test("candidate validation 401 does not clear the session or emit unauthorized", async () => {
  const h = setup({
    sessionStore: { "scholarflow.apiKey": "stored-key" },
    fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401),
  });
  h.window.ScholarFlowAuth.init();
  let events = 0;
  h.window.ScholarFlowAPI.events.on("auth:unauthorized", () => { events += 1; });

  const ok = await h.window.ScholarFlowAPI.validateToken("bad");

  assert.equal(ok, false);
  assert.equal(events, 0);
  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), "stored-key");
  assert.equal(h.store["scholarflow.apiKey"], "stored-key");
  const modals = h.created.filter((el) => el.id === "sf-auth-modal");
  assert.equal(modals.length, 0);
});

test("HTTP 500 does not clear the token", async () => {
  const h = setup({
    sessionStore: { "scholarflow.apiKey": "stored-key" },
    fetchHandler: () => jsonResponse({ error: "Server error.", code: "server_error" }, 500),
  });
  h.window.ScholarFlowAuth.init();

  await assert.rejects(() => h.window.ScholarFlowAPI.getStats());

  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), "stored-key");
  assert.equal(h.store["scholarflow.apiKey"], "stored-key");
});

test("storage exceptions do not prevent in-memory token clearing", async () => {
  const h = setup({
    storageThrows: true,
    fetchHandler: () => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401),
  });
  h.window.ScholarFlowAuth.init();
  h.window.ScholarFlowAPI.setAuthToken("memory-key");

  await assert.rejects(() => h.window.ScholarFlowAPI.getStats());

  assert.equal(h.window.ScholarFlowAPI.getAuthToken(), null);
});