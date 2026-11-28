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