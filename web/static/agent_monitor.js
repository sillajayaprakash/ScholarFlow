(function () {
  "use strict";

  window.initAgentMonitor = function () {};

  const api = window.ScholarFlowAPI;
  const byId = (id) => document.getElementById(id);

  const state = {
    status: null,
    loading: false,
    loadError: null,
    busyAction: null,
    feedback: null,
    requestId: 0,
  };

  const STATUS_LABELS = {
    IDLE: "Idle",
    RUNNING: "Running",
    COMPLETED: "Completed",
    STOPPED: "Stopped",
    FAILED: "Failed",
    LIMIT_REACHED: "Limit Reached",
  };

  function make(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
  }

  function setFeedback(message, kind) {
    const el = byId("agent-feedback");
    if (!el) return;
    el.textContent = message || "";
    el.className = "font-label-sm text-label-sm px-space-md py-1.5 rounded-lg " +
      (kind === "error" ? "bg-error/15 text-error" : kind === "success" ? "bg-secondary/15 text-secondary" : "bg-surface-container text-on-surface-variant");
    el.hidden = !message;
  }

  function renderStatusBadge() {
    const text = byId("agent-status-text");
    const step = byId("agent-status-step");
    const badge = byId("agent-status-badge");
    if (!text || !step) return;
    if (state.loading && !state.status) {
      text.textContent = "Loading";
      step.textContent = "Fetching status...";
      return;
    }
    if (state.loadError) {
      text.textContent = "Unavailable";
      step.textContent = "Status error";
      if (badge) badge.className = "inline-flex items-center gap-2 px-2.5 py-1 rounded bg-error/15 border border-error/30 text-error font-label-sm text-label-sm";
      return;
    }
    const status = state.status && state.status.status ? String(state.status.status) : "IDLE";
    text.textContent = STATUS_LABELS[status] || status;
    const currentStep = state.status && state.status.current_step ? String(state.status.current_step) : "Ready";
    step.textContent = currentStep;
    if (badge) {
      const color = status === "RUNNING" ? "secondary" : status === "STOPPED" || status === "FAILED" ? "error" : "outline";
      badge.className = `inline-flex items-center gap-2 px-2.5 py-1 rounded bg-surface-container border border-outline-variant/30 text-${color} font-label-sm text-label-sm`;
    }
  }

  function renderKpis() {
    const grid = byId("agent-kpi-grid");
    if (!grid) return;
    grid.textContent = "";
    if (!state.loading || state.status || state.loadError) {
      grid.setAttribute("data-ready", "true");
    }
    const m = (state.status && state.status.metrics) || {};
    const cells = [
      { label: "Engine Status", value: state.status && state.status.status ? (STATUS_LABELS[String(state.status.status)] || String(state.status.status)) : "—", note: state.status && state.status.current_step ? String(state.status.current_step) : "No active step", icon: "memory" },
      { label: "Papers Fetched", value: typeof m.papers_fetched === "number" ? String(m.papers_fetched) : "—", note: "Reported by backend", icon: "download" },
      { label: "Papers Saved", value: typeof m.papers_saved === "number" ? String(m.papers_saved) : "—", note: "Reported by backend", icon: "save" },
      { label: "Analyses Completed", value: typeof m.analyses_completed === "number" ? String(m.analyses_completed) : "—", note: "Reported by backend", icon: "check_circle" },
      { label: "Errors", value: Array.isArray(m.errors) ? String(m.errors.length) : "0", note: Array.isArray(m.errors) && m.errors.length ? m.errors.join("; ") : "No errors", icon: "shield" },
    ];
    for (const cell of cells) {
      const card = make("div", "bg-surface-container-low rounded-xl p-3.5 border border-outline-variant/30 flex flex-col justify-between");
      const top = make("div", "flex items-center justify-between text-outline");
      top.appendChild(make("span", "font-label-sm text-label-sm uppercase tracking-wider", cell.label));
      top.appendChild(make("span", "material-symbols-outlined text-[16px] text-tertiary", cell.icon));
      card.appendChild(top);
      const mid = make("div", "mt-2");
      mid.appendChild(make("div", "font-headline-sm text-headline-sm font-semibold text-on-surface truncate", cell.value));
      mid.appendChild(make("div", "font-label-sm text-label-sm text-on-surface-variant mt-1 truncate", cell.note));
      card.appendChild(mid);
      grid.appendChild(card);
    }
  }

  function renderLogs(container) {
    const logs = state.status && Array.isArray(state.status.logs) ? state.status.logs : [];
    if (logs.length === 0) {
      container.appendChild(make("div", "p-4 text-center font-body-sm text-body-sm text-outline", "No agent activity logs recorded yet."));
      return;
    }
    const table = make("table", "w-full text-left font-body-sm text-body-sm");
    const thead = make("thead", "bg-surface-container-lowest/60 text-outline font-label-sm text-label-sm uppercase tracking-wider");
    const hrow = make("tr");
    for (const h of ["Time", "Event", "Tool", "Message", "Status"]) {
      const th = make("th", "py-2.5 px-4 font-normal", h);
      hrow.appendChild(th);
    }
    thead.appendChild(hrow);
    table.appendChild(thead);
    const tbody = make("tbody", "divide-y divide-surface-container-highest/30 font-mono text-label-sm");
    for (const log of logs) {
      const tr = make("tr", "hover:bg-surface-container-high/40 transition-colors");
      tr.appendChild(make("td", "py-3 px-4 text-outline", log.created_at ? String(log.created_at) : "—"));
      tr.appendChild(make("td", "py-3 px-4 text-on-surface", log.event_type ? String(log.event_type) : "—"));
      tr.appendChild(make("td", "py-3 px-4 text-tertiary", log.tool_name ? String(log.tool_name) : "—"));
      tr.appendChild(make("td", "py-3 px-4 text-on-surface-variant break-words", log.message ? String(log.message) : "—"));
      const statusCell = make("td", "py-3 px-4 text-right");
      statusCell.appendChild(make("span", "inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-surface-container-high text-on-surface-variant", log.status ? String(log.status) : "unknown"));
      tr.appendChild(statusCell);
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    const wrap = make("div", "overflow-x-auto");
    wrap.appendChild(table);
    container.appendChild(wrap);
  }

  function renderMain() {
    const main = byId("agent-main");
    if (!main) return;
    main.textContent = "";
    main.setAttribute("data-ready", "true");
    if (state.loadError) {
      const box = make("div", "bg-surface-container-low rounded-xl p-4 border border-outline-variant/30 flex flex-col items-center gap-3 py-8");
      box.appendChild(make("p", "font-body-sm text-body-sm text-error", `Unable to load agent status: ${state.loadError.message}`));
      const retry = make("button", "px-3 py-1.5 rounded-lg bg-surface-container-high text-primary font-label-sm text-label-sm font-medium", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => loadStatus());
      box.appendChild(retry);
      main.appendChild(box);
      return;
    }
    if (state.loading && !state.status) {
      main.appendChild(make("div", "bg-surface-container-low rounded-xl p-4 border border-outline-variant/30 py-8 text-center font-body-sm text-body-sm text-on-surface-variant", "Loading agent status..."));
      return;
    }

    const logsCard = make("div", "bg-surface-container-low rounded-xl border border-outline-variant/30 flex flex-col");
    const header = make("div", "p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-container-highest/60");
    const left = make("div", "flex items-center gap-3");
    left.appendChild(make("span", "material-symbols-outlined text-[18px] text-tertiary", "terminal"));
    left.appendChild(make("div", "", "Tool Execution Log"));
    header.appendChild(left);
    header.appendChild(make("span", "font-label-sm text-label-sm text-outline", "Recent agent activity (max 50)"));
    logsCard.appendChild(header);
    renderLogs(logsCard);
    main.appendChild(logsCard);
  }

  function renderSidebar() {
    const side = byId("agent-sidebar");
    if (!side) return;
    side.textContent = "";
    side.setAttribute("data-ready", "true");
    const info = make("div", "bg-surface-container-low rounded-xl p-4 border border-outline-variant/30 flex flex-col gap-3");
    info.appendChild(make("h3", "font-headline-sm text-headline-sm font-semibold text-on-surface", "Runtime Controls"));
    info.appendChild(make("p", "font-body-sm text-body-sm text-on-surface-variant", "Discovery, Analysis, and Weekly Brief workflows are available. Pause, resume, live streaming, configuration editing, and scheduling are not exposed by the current API."));
    const stopBtn = make("button", "w-full py-2 px-3 rounded-lg bg-error-container text-on-error font-body-sm text-body-sm font-semibold text-center", "Stop Agent (requires confirmation)");
    stopBtn.type = "button";
    stopBtn.disabled = !!state.busyAction;
    stopBtn.addEventListener("click", () => stopAgent());
    info.appendChild(stopBtn);
    const resetBtn = make("button", "w-full py-2 px-3 rounded-lg bg-surface-container-high text-on-surface font-body-sm text-body-sm text-center", "Reset Stop (requires confirmation)");
    resetBtn.type = "button";
    resetBtn.disabled = !!state.busyAction;
    resetBtn.addEventListener("click", () => resetAgent());
    info.appendChild(resetBtn);
    side.appendChild(info);

    const note = make("div", "bg-surface-container-low rounded-xl p-4 border border-outline-variant/30 flex flex-col gap-2");
    note.appendChild(make("h3", "font-headline-sm text-headline-sm font-semibold text-on-surface", "About this data"));
    note.appendChild(make("p", "font-body-sm text-body-sm text-on-surface-variant", "Status, metrics, and logs are rendered verbatim from the backend. No uptime, throughput, or activity statistics are fabricated."));
    side.appendChild(note);
  }

  function setBusy(action) {
    state.busyAction = action;
    for (const id of ["run-discovery-btn", "run-analysis-btn", "run-brief-btn", "stop-agent-btn", "reset-agent-btn"]) {
      const btn = byId(id);
      if (btn) btn.disabled = !!action;
    }
    renderSidebar();
  }

  async function loadStatus() {
    const requestId = ++state.requestId;
    state.loading = true;
    state.loadError = null;
    renderStatusBadge();
    renderMain();
    if (!api) {
      state.loading = false;
      state.loadError = { message: "API client unavailable." };
      renderStatusBadge();
      renderKpis();
      renderMain();
      renderSidebar();
      return;
    }
    try {
      const data = await api.getAgentStatus();
      if (requestId !== state.requestId) return;
      state.status = data || null;
      state.loading = false;
      renderStatusBadge();
      renderKpis();
      renderMain();
      renderSidebar();
    } catch (error) {
      if (requestId !== state.requestId) return;
      state.loading = false;
      state.loadError = { message: error && error.message ? error.message : "Request failed." };
      renderStatusBadge();
      renderKpis();
      renderMain();
      renderSidebar();
    }
  }

  function validateDiscovery(payload) {
    if (!payload || typeof payload !== "object") return { ok: false, message: "Discovery input is required." };
    const topic = payload.topic === undefined ? "Autonomous AI Agents" : payload.topic;
    if (typeof topic !== "string" || topic.length > 500) return { ok: false, message: "topic must be a string of at most 500 characters." };
    const maxPapers = payload.max_papers === undefined ? 5 : payload.max_papers;
    if (!Number.isInteger(maxPapers) || maxPapers < 1 || maxPapers > 10) return { ok: false, message: "max_papers must be an integer between 1 and 10." };
    const categories = payload.categories;
    if (categories !== undefined) {
      if (!Array.isArray(categories) || categories.length > 10 || categories.some((c) => typeof c !== "string" || c.length > 50)) {
        return { ok: false, message: "categories must be an array of at most 10 strings (max 50 chars each)." };
      }
    }
    return { ok: true, payload: { topic, max_papers: maxPapers, ...(categories !== undefined ? { categories } : {}) } };
  }

  function validateAnalysis(payload) {
    if (!payload || typeof payload !== "object") return { ok: true, payload: { max_papers: 5 } };
    const maxPapers = payload.max_papers === undefined ? 5 : payload.max_papers;
    if (!Number.isInteger(maxPapers) || maxPapers < 1 || maxPapers > 10) return { ok: false, message: "max_papers must be an integer between 1 and 10." };
    const paperId = payload.paper_id;
    if (paperId !== undefined && paperId !== null && (!Number.isInteger(paperId) || paperId < 1)) {
      return { ok: false, message: "paper_id must be a positive integer when provided." };
    }
    return { ok: true, payload: { max_papers: maxPapers, ...(paperId !== undefined && paperId !== null ? { paper_id: paperId } : {}) } };
  }

  async function runWorkflow(kind, payload, validator, apiMethod) {
    if (state.busyAction) return { ok: false, duplicate: true };
    const validation = validator(payload);
    if (!validation.ok) {
      setFeedback(`Unable to run ${kind}: ${validation.message}`, "error");
      return { ok: false };
    }
    setBusy(kind);
    setFeedback(`Running ${kind}...`, "info");
    try {
      const result = await apiMethod(validation.payload);
      const status = result && result.status ? String(result.status) : "UNKNOWN";
      if (status === "ERROR" || status === "FAILED") {
        throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join("; ") : `${kind} returned status ${status}`);
      }
      setFeedback(`${kind} completed (status: ${status}).`, "success");
      await loadStatus();
      return { ok: true, result };
    } catch (error) {
      setFeedback(`Unable to run ${kind}: ${error && error.message ? error.message : "Request failed."}`, "error");
      return { ok: false };
    } finally {
      setBusy(null);
    }
  }

  function runDiscovery(payload) {
    return runWorkflow("Discovery", payload, validateDiscovery, (p) => api.runDiscovery(p));
  }

  function runAnalysis(payload) {
    return runWorkflow("Analysis", payload, validateAnalysis, (p) => api.runAnalysis(p));
  }

  function runBrief() {
    return runWorkflow("Weekly Brief", {}, () => ({ ok: true, payload: {} }), () => api.runWeeklyBrief());
  }

  async function stopAgent() {
    if (state.busyAction) return { ok: false, duplicate: true };
    const reason = typeof state.stopReason === "string" && state.stopReason ? state.stopReason : "Emergency STOP triggered from Agent Monitor UI";
    setBusy("stop");
    setFeedback("Stopping agent...", "info");
    try {
      const result = await api.stopAgent(reason);
      const status = result && result.status ? String(result.status) : "UNKNOWN";
      setFeedback(`Stop requested (status: ${status}).`, "success");
      await loadStatus();
      return { ok: true, result };
    } catch (error) {
      setFeedback(`Unable to stop agent: ${error && error.message ? error.message : "Request failed."}`, "error");
      return { ok: false };
    } finally {
      setBusy(null);
    }
  }

  async function resetAgent() {
    if (state.busyAction) return { ok: false, duplicate: true };
    setBusy("reset");
    setFeedback("Resetting stop state...", "info");
    try {
      const result = await api.resetAgent(true);
      const status = result && result.status ? String(result.status) : "UNKNOWN";
      if (status !== "RECOVERED") {
        throw new Error(`reset returned status ${status}`);
      }
      setFeedback(`Agent stop state reset (status: ${status}).`, "success");
      await loadStatus();
      return { ok: true, result };
    } catch (error) {
      setFeedback(`Unable to reset agent: ${error && error.message ? error.message : "Request failed."}`, "error");
      return { ok: false };
    } finally {
      setBusy(null);
    }
  }

  function setupStaticControls() {
    const discovery = byId("run-discovery-btn");
    if (discovery) discovery.addEventListener("click", () => runDiscovery({}));
    const analysis = byId("run-analysis-btn");
    if (analysis) analysis.addEventListener("click", () => runAnalysis({}));
    const brief = byId("run-brief-btn");
    if (brief) brief.addEventListener("click", () => runBrief());
    const stop = byId("stop-agent-btn");
    if (stop) stop.addEventListener("click", () => stopAgent());
    const reset = byId("reset-agent-btn");
    if (reset) reset.addEventListener("click", () => resetAgent());
  }

  function init() {
    if (!byId("agent-main")) return;
    state.status = null;
    state.loadError = null;
    for (const id of ["agent-kpi-grid", "agent-main", "agent-sidebar"]) {
      const el = byId(id);
      if (el) {
        el.textContent = "";
        el.removeAttribute("data-ready");
      }
    }
    setupStaticControls();
    loadStatus();
  }

  window.ScholarFlowAgentMonitor = {
    init,
    setupStaticControls,
    loadStatus,
    renderMain,
    renderStatusBadge,
    renderKpis,
    runDiscovery,
    runAnalysis,
    runBrief,
    stopAgent,
    resetAgent,
    validateDiscovery,
    validateAnalysis,
    state,
  };

  setupStaticControls();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
