"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const webDir = path.join(__dirname, "..", "web");
const pages = [
  "agent_monitor.html",
  "dashboard.html",
  "literature_watch.html",
  "paper_details.html",
  "reading_planner.html",
  "research_library.html",
  "weekly_brief.html",
];

test("no inline script blocks remain", () => {
  for (const page of pages) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)[^>]*>/i, `${page} has inline script`);
  }
});

test("no inline event handlers remain", () => {
  for (const page of pages) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.doesNotMatch(html, /\son(?:click|change|submit|load|error|input|keydown|keyup)=/i, `${page} has inline handler`);
  }
});

test("external integration scripts exist and are referenced", () => {
  const refs = {
    "agent_monitor.html": "agent_monitor.js",
    "dashboard.html": "dashboard.js",
    "literature_watch.html": "literature_watch.js",
    "paper_details.html": "paper_details.js",
    "reading_planner.html": "reading_planner.js",
    "research_library.html": "research_library.js",
    "weekly_brief.html": "weekly_brief.js",
  };
  for (const [page, script] of Object.entries(refs)) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.ok(html.includes(`/static/${script}`), `${page} missing ${script}`);
    assert.ok(fs.existsSync(path.join(webDir, "static", script)), `${script} missing`);
  }
});

test("tailwind config and nav script externalized", () => {
  assert.ok(fs.existsSync(path.join(webDir, "static", "tailwind.config.js")));
  assert.ok(fs.existsSync(path.join(webDir, "static", "paper_details_nav.js")));
});

test("migrated listeners are present", () => {
  const lit = fs.readFileSync(path.join(webDir, "static", "literature_watch.js"), "utf8");
  assert.ok(lit.includes("diagnostic-close-btn"));
  const pd = fs.readFileSync(path.join(webDir, "static", "paper_details.js"), "utf8");
  assert.ok(pd.includes("plan-reading-btn"));
  assert.ok(pd.includes("copy-bibtex-btn"));
});
test("no inline style blocks remain", () => {
  for (const page of pages) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.doesNotMatch(html, /<style>/i, page + " has inline style block");
  }
});

test("external css files exist and are linked", () => {
  for (const css of ["preinit.css", "base.css"]) {
    assert.ok(fs.existsSync(path.join(webDir, "static", css)), css + " missing");
  }
  const html = fs.readFileSync(path.join(webDir, "dashboard.html"), "utf8");
  assert.ok(html.includes("/static/preinit.css"));
  assert.ok(html.includes("/static/base.css"));
});


test("no static style attributes remain", () => {
  for (const page of pages) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.doesNotMatch(html, /style="/, page + " has style attribute");
  }
});

test("width utility and icon classes exist", () => {
  const css = fs.readFileSync(path.join(webDir, "static", "base.css"), "utf8");
  assert.ok(css.includes(".sf-w-100"));
  assert.ok(css.includes(".icon-filled"));
});

test("dynamic width via CSSOM is the only remaining style usage", () => {
  const files = ["app.js", "dashboard.js", "literature_watch.js", "reading_planner.js", "research_library.js"];
  for (const f of files) {
    const js = fs.readFileSync(path.join(webDir, "static", f), "utf8");
    const matches = js.match(/\.style\.[a-zA-Z]+/g) || [];
    for (const m of matches) assert.ok(m === ".style.width", f + " unexpected " + m);
  }
});


test("tailwind CDN removed and local css linked", () => {
  const cssPath = path.join(webDir, "static", "tailwind.css");
  assert.ok(fs.existsSync(cssPath), "tailwind.css missing");
  assert.ok(fs.statSync(cssPath).size > 1000, "tailwind.css empty");
  for (const page of pages) {
    const html = fs.readFileSync(path.join(webDir, page), "utf8");
    assert.ok(!html.includes("cdn.tailwindcss.com"), page + " still uses CDN");
    assert.ok(html.includes("/static/tailwind.css"), page + " missing local tailwind");
  }
});

test("custom theme utilities present in compiled css", () => {
  const css = fs.readFileSync(path.join(webDir, "static", "tailwind.css"), "utf8");
  for (const cls of [".bg-surface-container-lowest", ".font-headline-sm", ".text-on-surface"]) {
    assert.ok(css.includes(cls), "missing " + cls);
  }
});

test("dynamic state classes present", () => {
  const css = fs.readFileSync(path.join(webDir, "static", "tailwind.css"), "utf8");
  const base = fs.readFileSync(path.join(webDir, "static", "base.css"), "utf8");
  assert.ok(css.includes(".cursor-pointer"));
  assert.ok(css.includes(".hidden"));
  assert.ok(base.includes(".icon-filled"));
});
