"use strict";

const { afterEach, test } = require("node:test");
const assert = require("node:assert/strict");
const api = require("../web/static/api.js");

const originalFetch = global.fetch;

function jsonResponse(data, status = 200) {
  const body = JSON.stringify(data);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: "",
    async text() {
      return body;
    },
  };
}

function textResponse(text, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: "",
    async text() {
      return text;
    },
  };
}

function installFetch(handler) {
  const calls = [];
  global.fetch = async (url, options) => {
    calls.push({ url, options });
    return handler(url, options);
  };
  return calls;
}

afterEach(() => {
  global.fetch = originalFetch;
});

test("successful JSON response uses same-origin GET", async () => {
  const calls = installFetch(() => jsonResponse({ total_papers: 2 }));

  const data = await api.getStats();

  assert.deepEqual(data, { total_papers: 2 });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/stats");
  assert.equal(calls[0].options.method, "GET");
  assert.equal(calls[0].options.headers.Accept, "application/json");
  assert.equal(calls[0].options.body, undefined);
});

test("empty response body returns null", async () => {
  installFetch(() => textResponse(""));

  assert.equal(await api.listPapers(), null);
});

test("non-JSON success response becomes a safe API error", async () => {
  installFetch(() => textResponse("<html>not json</html>"));

  await assert.rejects(api.getStats(), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 200);
    assert.equal(error.code, "invalid_json_response");
    assert.equal(error.message, "Response was not valid JSON.");
    return true;
  });
});

test("HTTP 400 structured error preserves status, code, and details", async () => {
  const calls = installFetch(() => jsonResponse({
    error: "Field 'status' is invalid.",
    code: "invalid_choice",
    details: { field: "status" },
  }, 400));

  await assert.rejects(api.listPapers({ status: "invalid" }), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 400);
    assert.equal(error.code, "invalid_choice");
    assert.deepEqual(error.details, { field: "status" });
    assert.equal(error.message, "Field 'status' is invalid.");
    return true;
  });
  assert.equal(calls.length, 1);
});

test("HTTP 413 structured error preserves body-too-large details", async () => {
  installFetch(() => jsonResponse({
    error: "Request body exceeds maximum size.",
    code: "body_too_large",
    details: { max_bytes: 65536 },
  }, 413));

  await assert.rejects(api.runDiscovery({ topic: "AI" }), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 413);
    assert.equal(error.code, "body_too_large");
    assert.deepEqual(error.details, { max_bytes: 65536 });
    return true;
  });
});

test("HTTP 500 structured error is safe and has no retry", async () => {
  const calls = installFetch(() => jsonResponse({
    error: "Internal server error.",
    code: "internal_error",
  }, 500));

  await assert.rejects(api.getAgentStatus(), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 500);
    assert.equal(error.code, "internal_error");
    assert.equal(error.message, "Internal server error.");
    assert.equal(error.details, undefined);
    return true;
  });
  assert.equal(calls.length, 1);
});

test("non-JSON HTTP error uses a useful fallback message", async () => {
  installFetch(() => textResponse("gateway failure", 500));

  await assert.rejects(api.getStats(), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 500);
    assert.equal(error.code, "non_json_error");
    assert.equal(error.message, "Request failed with HTTP 500");
    return true;
  });
});

test("network failure becomes ApiError and is not successful", async () => {
  installFetch(() => {
    throw new TypeError("socket closed");
  });

  await assert.rejects(api.getAgentStatus(), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.code, "network_error");
    assert.equal(error.message, "Network request failed.");
    assert.equal(error.status, undefined);
    assert.ok(error.cause instanceof TypeError);
    return true;
  });
});

test("query parameters are encoded correctly", async () => {
  const calls = installFetch(() => jsonResponse([]));

  await api.listPapers({ status: "reading", search: "a b&c" });

  assert.equal(calls[0].url, "/api/papers?status=reading&search=a+b%26c");
});

test("paper IDs are encoded safely in URLs", async () => {
  const calls = installFetch(() => jsonResponse({ paper_id: 42 }));

  await api.getPaper("42/7");

  assert.equal(calls[0].url, "/api/papers/42%2F7");
});

test("POST workflow request uses POST, JSON body, and content type", async () => {
  const calls = installFetch(() => jsonResponse({ status: "COMPLETED" }));
  const payload = { topic: "AI", categories: ["cs.AI"], max_papers: 3 };

  await api.runDiscovery(payload);

  assert.equal(calls[0].options.method, "POST");
  assert.equal(calls[0].options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(calls[0].options.body), payload);
});

test("reset sends the backend confirmation flag explicitly", async () => {
  const calls = installFetch(() => jsonResponse({ status: "RECOVERED" }));

  await api.resetAgent(true);
  await api.resetAgent(false);

  assert.deepEqual(JSON.parse(calls[0].options.body), { confirm: true });
  assert.deepEqual(JSON.parse(calls[1].options.body), { confirm: false });
});

test("failed STOP rejects instead of reporting false success", async () => {
  installFetch(() => jsonResponse({
    error: "Internal server error.",
    code: "internal_error",
  }, 500));

  await assert.rejects(api.stopAgent("test stop"), (error) => {
    assert.ok(error instanceof api.ApiError);
    assert.equal(error.status, 500);
    return true;
  });
});

test("reading-plan status payload includes only provided optional fields", async () => {
  const calls = installFetch(() => jsonResponse({ success: true }));

  await api.updateReadingPlanStatus(7, "in_progress");
  await api.updateReadingPlanStatus(7, "in_progress", { progress_percent: 45 });
  await api.updateReadingPlanStatus(7, "in_progress", { notes: "Chapter 2" });
  await api.updateReadingPlanStatus(7, "completed", { progress_percent: 100, notes: "Done" });

  assert.equal(calls[0].url, "/api/reading-plans/7/status");
  assert.deepEqual(JSON.parse(calls[0].options.body), { status: "in_progress" });
  assert.deepEqual(JSON.parse(calls[1].options.body), { status: "in_progress", progress_percent: 45 });
  assert.deepEqual(JSON.parse(calls[2].options.body), { status: "in_progress", notes: "Chapter 2" });
  assert.deepEqual(JSON.parse(calls[3].options.body), {
    status: "completed",
    progress_percent: 100,
    notes: "Done",
  });
});

test("reading-plan status keeps request options separate from payload", async () => {
  const calls = installFetch(() => jsonResponse({ success: true }));

  await api.updateReadingPlanStatus(7, "pending", { progress_percent: 0, notes: "", timeout: 5000 });

  assert.deepEqual(JSON.parse(calls[0].options.body), {
    status: "pending",
    progress_percent: 0,
    notes: "",
  });
  assert.equal(calls[0].options.method, "POST");
  assert.equal(calls[0].options.headers["Content-Type"], "application/json");
});

test("weekly brief without dates preserves the bodyless request contract", async () => {
  const calls = installFetch(() => jsonResponse({ status: "COMPLETED" }));

  await api.runWeeklyBrief();

  assert.equal(calls[0].url, "/api/workflows/brief");
  assert.equal(calls[0].options.method, "POST");
  assert.equal(calls[0].options.body, undefined);
});

test("weekly brief forwards an inclusive date range", async () => {
  const calls = installFetch(() => jsonResponse({ status: "COMPLETED" }));

  await api.runWeeklyBrief({ week_start: "2026-11-17", week_end: "2026-11-23" });

  assert.deepEqual(JSON.parse(calls[0].options.body), {
    week_start: "2026-11-17",
    week_end: "2026-11-23",
  });
});

test("weekly brief omits missing date fields and keeps request options separate", async () => {
  const calls = installFetch(() => jsonResponse({ status: "COMPLETED" }));

  await api.runWeeklyBrief({ week_end: "2026-11-23" }, { timeout: 5000 });

  assert.deepEqual(JSON.parse(calls[0].options.body), { week_end: "2026-11-23" });
  assert.equal(calls[0].options.headers["Content-Type"], "application/json");
});

test("existing endpoint method and path contracts", async () => {
  const cases = [
    ["getStats", [], "/api/stats", "GET"],
    ["listPapers", [{}], "/api/papers", "GET"],
    ["getPaper", [1], "/api/papers/1", "GET"],
    ["listReadingPlans", [], "/api/reading-plans", "GET"],
    ["listWeeklyBriefs", [], "/api/weekly-briefs", "GET"],
    ["getAgentStatus", [], "/api/agent/status", "GET"],
    ["runDiscovery", [{}], "/api/workflows/discovery", "POST"],
    ["runAnalysis", [{}], "/api/workflows/analysis", "POST"],
    ["runWeeklyBrief", [], "/api/workflows/brief", "POST"],
    ["stopAgent", ["test"], "/api/agent/stop", "POST"],
    ["resetAgent", [true], "/api/agent/reset", "POST"],
    ["setPaperFavorite", [1, true], "/api/papers/1/favorite", "POST"],
    ["createReadingPlan", [{}], "/api/reading-plans", "POST"],
  ];

  for (const [method, args, expectedPath, expectedMethod] of cases) {
    const calls = installFetch(() => jsonResponse({}));
    await api[method](...args);
    assert.equal(calls.length, 1, method);
    assert.equal(calls[0].url, expectedPath, method);
    assert.equal(calls[0].options.method, expectedMethod, method);
  }
});

test("updatePaperStatus sends POST with status only", async () => {
  const calls = installFetch(() => jsonResponse({ success: true, paper_id: 7, status: "reading" }));

  await api.updatePaperStatus(7, "reading");

  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/papers/7/status");
  assert.equal(calls[0].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[0].options.body), { status: "reading" });
});

test("updatePaperStatus encodes paper ID safely in URL", async () => {
  const calls = installFetch(() => jsonResponse({ success: true }));

  await api.updatePaperStatus("42/7", "archived");

  assert.equal(calls[0].url, "/api/papers/42%2F7/status");
  assert.deepEqual(JSON.parse(calls[0].options.body), { status: "archived" });
});

afterEach(() => {
  api.clearAuthToken();
});

test("no token produces no Authorization header", async () => {
  const calls = installFetch(() => jsonResponse({ total_papers: 0 }));
  api.clearAuthToken();

  await api.getStats();

  assert.equal(calls[0].options.headers.Authorization, undefined);
});

test("valid token produces a Bearer Authorization header on GET", async () => {
  const calls = installFetch(() => jsonResponse({ total_papers: 0 }));
  api.setAuthToken("secret-key");

  await api.getStats();

  assert.equal(calls[0].options.headers.Authorization, "Bearer secret-key");
});

test("token is injected on POST requests too", async () => {
  const calls = installFetch(() => jsonResponse({ success: true }));
  api.setAuthToken("secret-key");

  await api.setPaperFavorite(1, true);

  assert.equal(calls[0].options.headers.Authorization, "Bearer secret-key");
  assert.equal(calls[0].options.method, "POST");
});

test("clearing the token removes the Authorization header", async () => {
  const calls = installFetch(() => jsonResponse({ total_papers: 0 }));
  api.setAuthToken("secret-key");
  api.clearAuthToken();

  await api.getStats();

  assert.equal(calls[0].options.headers.Authorization, undefined);
});

test("401 produces an unauthorized ApiError and emits the event", async () => {
  installFetch(() => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401));
  let events = 0;
  const off = api.events.on("auth:unauthorized", () => { events += 1; });
  api.setAuthToken("bad");

  await assert.rejects(() => api.getStats(), (err) => {
    assert.equal(err.status, 401);
    assert.equal(err.code, "unauthorized");
    return true;
  });
  assert.equal(events, 1);
  off();
});

test("candidate validation suppresses the global unauthorized event", async () => {
  installFetch(() => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401));
  let events = 0;
  const off = api.events.on("auth:unauthorized", () => { events += 1; });

  const ok = await api.validateToken("bad");

  assert.equal(ok, false);
  assert.equal(events, 0);
  off();
});

test("validateToken resolves true for an accepted candidate", async () => {
  installFetch(() => jsonResponse({ total_papers: 1 }));

  const ok = await api.validateToken("good");

  assert.equal(ok, true);
});

test("token never appears in URL, body, or error output", async () => {
  const calls = installFetch(() => jsonResponse({ error: "Authentication required.", code: "unauthorized" }, 401));
  api.setAuthToken("super-secret-token");

  let error;
  try {
    await api.getStats();
  } catch (e) {
    error = e;
  }

  assert.ok(error);
  assert.equal(calls[0].url.indexOf("super-secret-token"), -1);
  assert.equal(String(calls[0].options.body).indexOf("super-secret-token"), -1);
  assert.equal(JSON.stringify(error).indexOf("super-secret-token"), -1);
  assert.equal(String(error.message).indexOf("super-secret-token"), -1);
});
