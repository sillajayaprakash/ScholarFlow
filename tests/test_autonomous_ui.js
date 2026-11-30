"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "literature_watch.html"), "utf8");
const panelScript = fs.readFileSync(path.join(__dirname, "..", "web", "static", "autonomous_panel.js"), "utf8");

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
    this.value = "";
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

  click() {
    (this.listeners.click || []).forEach((handler) => handler({ target: this }));
  }
}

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

function setup(api) {
  const elements = new Map();
  const document = {
    readyState: "loading",
    activeElement: null,
    createElement(tagName) {
      return new FakeElement(tagName);
    },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new FakeElement("div"));
      return elements.get(id);
    },
    addEventListener() {},
  };
  const window = { ScholarFlowAPI: api, location: { href: "" } };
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
  vm.runInContext(panelScript, context);
  return {
    window,
    element(id) {
      if (!elements.has(id)) elements.set(id, new FakeElement("div"));
      return elements.get(id);
    },
  };
}

function settings(overrides = {}) {
  return Object.assign(
    {
      enabled: 0,
      topic: "",
      frequency_seconds: 3600,
      status: "OFF",
      next_run_at: null,
      last_run_at: null,
      last_outcome: null,
      updated_at: "2026-11-30T12:00:00Z",
      is_busy: false,
      is_stopped: false,
    },
    overrides
  );
}

function apiMock(initial, overrides = {}) {
  const calls = { get: 0, configure: 0, enable: 0, pause: 0, resume: 0, disable: 0, payloads: [] };
  const api = {
    events: makeBus(),
    getAutonomousSettings: async () => {
      calls.get += 1;
      return initial;
    },
    configureAutonomous: async (payload) => {
      calls.configure += 1;
      calls.payloads.push(payload);
      return initial;
    },
    enableAutonomous: async () => {
      calls.enable += 1;
      return initial;
    },
    pauseAutonomous: async () => {
      calls.pause += 1;
      return initial;
    },
    resumeAutonomous: async () => {
      calls.resume += 1;
      return initial;
    },
    disableAutonomous: async () => {
      calls.disable += 1;
      return initial;
    },
  };
  Object.assign(api, overrides);
  return { api, calls };
}

function allText(element) {
  if (!element) return "";
  return element.textContent;
}

test("panel is present, local, and loaded after api.js", () => {
  assert.ok(html.includes('id="autonomous-panel"'));
  assert.ok(html.includes('id="autonomous-status"'));
  assert.ok(html.includes('maxlength="500"'));
  assert.ok(html.includes('value="900"'));
  assert.ok(html.includes('value="86400"'));
  const apiIndex = html.indexOf('src="/static/api.js"');
  const panelIndex = html.indexOf('src="/static/autonomous_panel.js"');
  assert.ok(apiIndex >= 0);
  assert.ok(panelIndex > apiIndex);
  assert.ok(!panelScript.includes("innerHTML"));
});

test("page load fetches status only and never enables the agent", async () => {
  const { api, calls } = apiMock(settings());
  const h = setup(api);

  assert.equal(calls.enable, 0);
  assert.equal(calls.get, 0);

  await h.window.ScholarFlowAutonomousPanel.load();

  assert.equal(calls.get, 1);
  assert.equal(calls.enable, 0);
  assert.equal(calls.configure, 0);
  assert.equal(calls.pause, 0);
  assert.equal(calls.resume, 0);
  assert.equal(calls.disable, 0);
});

test("OFF state renders from the backend response", async () => {
  const { api } = apiMock(settings({ status: "OFF", enabled: 0, topic: "AI Agents" }));
  const h = setup(api);
  await h.window.ScholarFlowAutonomousPanel.load();

  assert.equal(h.element("autonomous-status").textContent, "Status: OFF");
  assert.equal(h.element("autonomous-enabled").textContent, "No");
  assert.equal(h.element("autonomous-frequency").textContent, "1 hour");
  assert.equal(h.element("autonomous-topic").value, "AI Agents");
  assert.equal(h.element("autonomous-enable-btn").disabled, false);
  assert.equal(h.element("autonomous-pause-btn").disabled, true);
});

test("PAUSED and RUNNING states render correctly", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  const panel = h.window.ScholarFlowAutonomousPanel;

  panel.render(settings({ status: "PAUSED", enabled: 1 }));
  assert.equal(h.element("autonomous-status").textContent, "Status: PAUSED");
  assert.equal(h.element("autonomous-resume-btn").disabled, false);
  assert.equal(h.element("autonomous-pause-btn").disabled, true);

  panel.render(settings({ status: "RUNNING", enabled: 1 }));
  assert.equal(h.element("autonomous-status").textContent, "Status: RUNNING");
  assert.equal(h.element("autonomous-enable-btn").disabled, true);
});

test("save sends the configured topic and frequency", async () => {
  const { api, calls } = apiMock(settings());
  const h = setup(api);
  h.element("autonomous-topic").value = "  Autonomous Agents  ";
  h.element("autonomous-frequency-select").value = "1800";

  await h.element("autonomous-save-btn").listeners.click[0]();

  assert.equal(calls.configure, 1);
  assert.equal(calls.payloads[0].topic, "Autonomous Agents");
  assert.equal(calls.payloads[0].frequency_seconds, 1800);
});

test("enable, pause, resume, and disable use the correct routes", async () => {
  const { api, calls } = apiMock(settings({ enabled: 1, status: "SCHEDULED" }));
  const h = setup(api);
  const panel = h.window.ScholarFlowAutonomousPanel;

  await panel.enable();
  await panel.pause();
  await panel.resume();
  await panel.disable();

  assert.equal(calls.enable, 1);
  assert.equal(calls.pause, 1);
  assert.equal(calls.resume, 1);
  assert.equal(calls.disable, 1);
});

test("duplicate actions are prevented while a request is pending", async () => {
  let resolveEnable;
  const pending = new Promise((resolve) => {
    resolveEnable = resolve;
  });
  let calls = 0;
  const { api } = apiMock(settings(), {
    enableAutonomous: () => {
      calls += 1;
      return pending;
    },
  });
  const h = setup(api);
  const panel = h.window.ScholarFlowAutonomousPanel;

  const first = panel.enable();
  const second = panel.enable();
  assert.equal(calls, 1);

  resolveEnable(settings({ enabled: 1, status: "SCHEDULED" }));
  await Promise.all([first, second]);
  assert.equal(calls, 1);
});

test("API failure shows feedback and retains the previous state", async () => {
  const { api } = apiMock(settings({ status: "OFF", topic: "Saved Topic" }), {
    configureAutonomous: async () => {
      throw new Error("backend unavailable");
    },
  });
  const h = setup(api);
  const panel = h.window.ScholarFlowAutonomousPanel;
  await panel.load();
  h.element("autonomous-topic").value = "New Topic";

  await h.element("autonomous-save-btn").listeners.click[0]();

  assert.match(h.element("autonomous-feedback").textContent, /backend unavailable/);
  assert.equal(h.element("autonomous-status").textContent, "Status: OFF");
  assert.equal(h.element("autonomous-enabled").textContent, "No");
  assert.equal(h.element("autonomous-topic").value, "New Topic");
});

test("emergency STOP disables enable and resume without a bypass", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "STOPPED", enabled: 1, is_stopped: true })
  );

  assert.equal(h.element("autonomous-status").textContent, "Status: STOPPED");
  assert.equal(h.element("autonomous-enable-btn").disabled, true);
  assert.equal(h.element("autonomous-resume-btn").disabled, true);
  assert.match(h.element("autonomous-enable-btn").title, /emergency-stopped/);
});

test("normal SCHEDULED renders normally when not stopped", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "SCHEDULED", enabled: 1, is_stopped: false })
  );

  assert.equal(h.element("autonomous-status").textContent, "Status: SCHEDULED");
  assert.equal(h.element("autonomous-enable-btn").disabled, true);
  assert.equal(h.element("autonomous-pause-btn").disabled, false);
  assert.equal(h.element("autonomous-resume-btn").disabled, true);
  assert.doesNotMatch(h.element("autonomous-outcome").textContent, /Emergency stop is active/);
});

test("normal PAUSED renders normally when not stopped", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "PAUSED", enabled: 1, is_stopped: false })
  );

  assert.equal(h.element("autonomous-status").textContent, "Status: PAUSED");
  assert.equal(h.element("autonomous-resume-btn").disabled, false);
  assert.doesNotMatch(h.element("autonomous-outcome").textContent, /Emergency stop is active/);
});

test("is_stopped overrides SCHEDULED and shows the emergency message", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "SCHEDULED", enabled: 1, is_stopped: true })
  );

  assert.equal(h.element("autonomous-status").textContent, "Status: STOPPED");
  assert.match(h.element("autonomous-outcome").textContent, /Emergency stop is active/);
  assert.match(h.element("autonomous-outcome").textContent, /cannot resume/);
  assert.equal(h.element("autonomous-enable-btn").disabled, true);
  assert.equal(h.element("autonomous-resume-btn").disabled, true);
});

test("is_stopped overrides RUNNING", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "RUNNING", enabled: 1, is_stopped: true })
  );

  assert.equal(h.element("autonomous-status").textContent, "Status: STOPPED");
  assert.equal(h.element("autonomous-pause-btn").disabled, true);
});

test("emergency stop rendering never exposes credentials", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ status: "RUNNING", enabled: 1, is_stopped: true, api_key: "topsecret" })
  );

  assert.doesNotMatch(allText(h.element("autonomous-panel")), /topsecret/);
});

test("credentials are never rendered into the panel", () => {
  const { api } = apiMock(settings());
  const h = setup(api);
  h.window.ScholarFlowAutonomousPanel.render(
    settings({ api_key: "topsecret", status: "OFF" })
  );

  assert.doesNotMatch(allText(h.element("autonomous-panel")), /topsecret/);
});

test("topic length and frequency choices are validated before the API call", async () => {
  const { api, calls } = apiMock(settings());
  const h = setup(api);
  const panel = h.window.ScholarFlowAutonomousPanel;

  h.element("autonomous-topic").value = "x".repeat(501);
  await panel.save();
  assert.equal(calls.configure, 0);
  assert.match(h.element("autonomous-feedback").textContent, /500 characters or fewer/);

  h.element("autonomous-topic").value = "Valid";
  h.element("autonomous-frequency-select").value = "123";
  await panel.save();
  assert.equal(calls.configure, 0);
  assert.match(h.element("autonomous-feedback").textContent, /supported discovery frequency/);
});