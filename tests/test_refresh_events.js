"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const api = require("../web/static/api.js");

test("events emit delivers to registered listeners", () => {
  const received = [];
  const off = api.events.on("papers:changed", (detail) => received.push(detail));
  api.events.emit("papers:changed", { source: "dashboard" });
  assert.equal(received.length, 1);
  assert.equal(received[0].source, "dashboard");
  off();
});

test("unsubscribe stops delivery", () => {
  let calls = 0;
  const off = api.events.on("plans:changed", () => { calls += 1; });
  api.events.emit("plans:changed", {});
  off();
  api.events.emit("plans:changed", {});
  assert.equal(calls, 1);
});

test("emit with no listeners is a no-op", () => {
  assert.doesNotThrow(() => api.events.emit("nobody:changed", {}));
});

test("a throwing listener does not break other listeners", () => {
  let second = 0;
  api.events.on("briefs:changed", () => { throw new Error("boom"); });
  api.events.on("briefs:changed", () => { second += 1; });
  assert.doesNotThrow(() => api.events.emit("briefs:changed", {}));
  assert.equal(second, 1);
});

test("different event types are isolated", () => {
  let papers = 0;
  let plans = 0;
  api.events.on("papers:changed", () => { papers += 1; });
  api.events.on("plans:changed", () => { plans += 1; });
  api.events.emit("papers:changed", {});
  assert.equal(papers, 1);
  assert.equal(plans, 0);
});