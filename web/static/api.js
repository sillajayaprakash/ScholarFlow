/**
 * ScholarFlow shared frontend API client.
 *
 * Uses same-origin relative URLs only. No CORS, storage, retries, or
 * third-party dependencies are introduced here.
 */
(function (root) {
  "use strict";

  const DEFAULT_TIMEOUT_MS = 120000;

  class ApiError extends Error {
    constructor(message, options = {}) {
      super(message);
      this.name = "ApiError";
      this.status = options.status;
      this.code = options.code;
      this.details = options.details;
      this.cause = options.cause;
    }
  }

  function isRecord(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function getFetch() {
    const fetchImpl = root.fetch;
    if (typeof fetchImpl !== "function") {
      throw new ApiError("Fetch API is unavailable.", { code: "fetch_unavailable" });
    }
    return fetchImpl;
  }

  function buildUrl(path, query) {
    const params = new URLSearchParams();
    if (isRecord(query)) {
      for (const [key, value] of Object.entries(query)) {
        if (value === undefined || value === null) continue;
        if (Array.isArray(value)) {
          for (const item of value) {
            if (item !== undefined && item !== null) params.append(key, String(item));
          }
        } else {
          params.append(key, String(value));
        }
      }
    }
    const queryString = params.toString();
    return queryString ? `${path}?${queryString}` : path;
  }

  function encodePathId(value) {
    if (value === undefined || value === null || value === "") {
      throw new TypeError("Paper ID is required.");
    }
    return encodeURIComponent(String(value));
  }

  async function parseResponse(response) {
    const text = await response.text();
    if (text === "") return { data: null, parseError: false };
    try {
      return { data: JSON.parse(text), parseError: false };
    } catch {
      return { data: undefined, parseError: true };
    }
  }

  function errorFromResponse(response, parsed) {
    if (isRecord(parsed.data)) {
      const code = typeof parsed.data.code === "string" && parsed.data.code
        ? parsed.data.code
        : "http_error";
      const message = typeof parsed.data.error === "string" && parsed.data.error
        ? parsed.data.error
        : `Request failed with HTTP ${response.status}`;
      const details = isRecord(parsed.data.details) ? parsed.data.details : undefined;
      return new ApiError(message, {
        status: response.status,
        code,
        details,
      });
    }

    return new ApiError(`Request failed with HTTP ${response.status}`, {
      status: response.status,
      code: parsed.parseError ? "non_json_error" : "http_error",
      details: parsed.parseError ? { responseType: "non-json" } : undefined,
    });
  }

  let authToken = null;

  function setAuthToken(token) {
    authToken = typeof token === "string" && token ? token : null;
  }

  function clearAuthToken() {
    authToken = null;
  }

  function getAuthToken() {
    return authToken;
  }

  async function request(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const timeout = options.timeout === undefined ? DEFAULT_TIMEOUT_MS : options.timeout;
    const url = buildUrl(path, options.query);
    const fetchImpl = getFetch();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    const token = options.token !== undefined ? options.token : authToken;
    const suppressUnauthorized = options.suppressUnauthorized === true;

    try {
      const requestOptions = {
        method,
        headers: { Accept: "application/json" },
        signal: controller.signal,
      };

      if (typeof token === "string" && token) {
        requestOptions.headers["Authorization"] = `Bearer ${token}`;
      }

      if (options.body !== undefined) {
        requestOptions.headers["Content-Type"] = "application/json";
        requestOptions.body = JSON.stringify(options.body);
      }

      const response = await fetchImpl(url, requestOptions);
      const parsed = await parseResponse(response);

      if (!response.ok) {
        if (response.status === 401 && !suppressUnauthorized) {
          events.emit("auth:unauthorized", {});
        }
        throw errorFromResponse(response, parsed);
      }
      if (parsed.parseError) {
        throw new ApiError("Response was not valid JSON.", {
          status: response.status,
          code: "invalid_json_response",
        });
      }

      return parsed.data;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      if (error && error.name === "AbortError") {
        throw new ApiError("Request timed out.", { code: "timeout" });
      }
      throw new ApiError("Network request failed.", {
        code: "network_error",
        cause: error,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  const eventListeners = Object.create(null);
  const events = {
    on(type, handler) {
      if (typeof handler !== "function") return () => {};
      if (!eventListeners[type]) eventListeners[type] = [];
      eventListeners[type].push(handler);
      return () => {
        eventListeners[type] = (eventListeners[type] || []).filter((h) => h !== handler);
      };
    },
    emit(type, detail) {
      const list = eventListeners[type];
      if (!list || list.length === 0) return;
      for (const handler of list.slice()) {
        try {
          handler(detail || {});
        } catch {
          // A listener failure must not break the mutation flow.
        }
      }
    },
  };

  const api = {
    ApiError,
    request,
    events,
    setAuthToken,
    clearAuthToken,
    getAuthToken,

    /**
     * Validate a candidate token without mutating global auth state and
     * without triggering the global unauthorized handler.
     * Resolves to true when the token is accepted, false otherwise.
     */
    async validateToken(candidate) {
      if (typeof candidate !== "string" || !candidate) return false;
      try {
        await request("/api/stats", { token: candidate, suppressUnauthorized: true });
        return true;
      } catch {
        return false;
      }
    },

    /** GET /api/stats */
    getStats() {
      return request("/api/stats");
    },

    /** GET /api/papers?status=&search= */
    listPapers(filters = {}) {
      return request("/api/papers", {
        query: {
          status: filters.status,
          search: filters.search,
        },
      });
    },

    /** GET /api/papers/<id> */
    getPaper(paperId) {
      return request(`/api/papers/${encodePathId(paperId)}`);
    },

    /** GET /api/reading-plans */
    listReadingPlans() {
      return request("/api/reading-plans");
    },

    /** GET /api/weekly-briefs */
    listWeeklyBriefs() {
      return request("/api/weekly-briefs");
    },

    /** GET /api/agent/status */
    getAgentStatus() {
      return request("/api/agent/status");
    },

    /** POST /api/workflows/discovery */
    runDiscovery(payload, options = {}) {
      return request("/api/workflows/discovery", {
        ...options,
        method: "POST",
        body: payload,
      });
    },

    /** POST /api/workflows/analysis */
    runAnalysis(payload, options = {}) {
      return request("/api/workflows/analysis", {
        ...options,
        method: "POST",
        body: payload,
      });
    },

    /** POST /api/workflows/brief */
    runWeeklyBrief(payload = {}, options = {}) {
      const body = {};
      if (payload && typeof payload === "object") {
        if (payload.week_start !== undefined) body.week_start = payload.week_start;
        if (payload.week_end !== undefined) body.week_end = payload.week_end;
      }
      return request("/api/workflows/brief", {
        ...options,
        method: "POST",
        ...(Object.keys(body).length ? { body } : {}),
      });
    },

    /** POST /api/agent/stop */
    stopAgent(reason, options = {}) {
      const body = reason === undefined ? {} : { reason };
      return request("/api/agent/stop", {
        ...options,
        method: "POST",
        body,
      });
    },

    /** POST /api/agent/reset; backend requires confirm === true. */
    resetAgent(confirm, options = {}) {
      return request("/api/agent/reset", {
        ...options,
        method: "POST",
        body: { confirm: confirm === true },
      });
    },

    /** POST /api/papers/<id>/favorite */
    setPaperFavorite(paperId, isFavorite, options = {}) {
      return request(`/api/papers/${encodePathId(paperId)}/favorite`, {
        ...options,
        method: "POST",
        body: { is_favorite: isFavorite === true },
      });
    },

    /** POST /api/papers/<id>/status */
    updatePaperStatus(paperId, status, options = {}) {
      return request(`/api/papers/${encodePathId(paperId)}/status`, {
        ...options,
        method: "POST",
        body: { status },
      });
    },

    /** POST /api/reading-plans */
    createReadingPlan(payload, options = {}) {
      return request("/api/reading-plans", {
        ...options,
        method: "POST",
        body: payload,
      });
    },

    /** GET /api/autonomous */
    getAutonomousSettings(options = {}) {
      return request("/api/autonomous", options);
    },

    /** POST /api/autonomous/configure */
    configureAutonomous(payload, options = {}) {
      return request("/api/autonomous/configure", {
        ...options,
        method: "POST",
        body: payload,
      });
    },

    /** POST /api/autonomous/enable */
    enableAutonomous(options = {}) {
      return request("/api/autonomous/enable", {
        ...options,
        method: "POST",
        body: {},
      });
    },

    /** POST /api/autonomous/pause */
    pauseAutonomous(options = {}) {
      return request("/api/autonomous/pause", {
        ...options,
        method: "POST",
        body: {},
      });
    },

    /** POST /api/autonomous/resume */
    resumeAutonomous(options = {}) {
      return request("/api/autonomous/resume", {
        ...options,
        method: "POST",
        body: {},
      });
    },

    /** POST /api/autonomous/disable */
    disableAutonomous(options = {}) {
      return request("/api/autonomous/disable", {
        ...options,
        method: "POST",
        body: {},
      });
    },

    /** POST /api/reading-plans/<id>/status */
    updateReadingPlanStatus(planId, status, options = {}) {
      const body = { status };
      if (options.progress_percent !== undefined) body.progress_percent = options.progress_percent;
      if (options.notes !== undefined) body.notes = options.notes;
      const { progress_percent, notes, ...requestOptions } = options;
      return request(`/api/reading-plans/${encodePathId(planId)}/status`, {
        ...requestOptions,
        method: "POST",
        body,
      });
    },
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.ScholarFlowAPI = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);