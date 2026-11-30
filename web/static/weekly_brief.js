(function () {
  "use strict";

  window.initWeeklyBrief = function () {};

  const api = window.ScholarFlowAPI;
  const SELF = "weekly_brief";
  const emitEvent = (type, detail) => {
    if (api && api.events && typeof api.events.emit === "function") {
      api.events.emit(type, Object.assign({ source: SELF }, detail || {}));
    }
  };
  const onEvent = (type, handler) => {
    if (api && api.events && typeof api.events.on === "function") api.events.on(type, handler);
  };
  const byId = (id) => document.getElementById(id);

  const state = {
    briefs: [],
    loading: false,
    loadError: null,
    generating: false,
    generateError: null,
    generateSuccess: null,
    requestId: 0,
  };

  function make(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
  }

  function isPositiveInt(value) {
    return typeof value === "number" && Number.isInteger(value) && value >= 1;
  }

  function isValidDate(value) {
    if (typeof value !== "string") return false;
    const m = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return false;
    const y = Number(m[1]);
    const mo = Number(m[2]);
    const d = Number(m[3]);
    const dt = new Date(Date.UTC(y, mo - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
  }

  function isStrictIsoDate(value) {
    return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && isValidDate(value);
  }

  function readDateRange() {
    const startInput = byId("brief-start-date");
    const endInput = byId("brief-end-date");
    const weekStart = startInput && startInput.value ? String(startInput.value).trim() : "";
    const weekEnd = endInput && endInput.value ? String(endInput.value).trim() : "";
    if (!weekStart && !weekEnd) return { ok: true, payload: {} };
    if (!weekStart || !weekEnd) {
      return { ok: false, message: "Select both a start and end date, or leave both empty." };
    }
    if (!isStrictIsoDate(weekStart) || !isStrictIsoDate(weekEnd)) {
      return { ok: false, message: "Dates must be valid YYYY-MM-DD values." };
    }
    if (weekStart > weekEnd) {
      return { ok: false, message: "Start date must be on or before end date." };
    }
    return { ok: true, payload: { week_start: weekStart, week_end: weekEnd } };
  }

  function formatDate(value) {
    if (!isValidDate(value)) return "Date unavailable";
    return value.slice(0, 10);
  }

  function setGlobalStatus(message, kind) {
    const el = byId("brief-global-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "font-label-sm text-label-sm px-space-md py-1.5 rounded-lg " +
      (kind === "error" ? "bg-error/15 text-error" : kind === "success" ? "bg-secondary/15 text-secondary" : "bg-surface-container text-on-surface-variant");
    el.hidden = !message;
  }

  function renderKpis() {
    const grid = byId("brief-kpi-grid");
    if (!grid) return;
    grid.textContent = "";
    grid.setAttribute("data-ready", "true");
    const count = state.briefs.length;
    const cells = [
      { label: "Briefs Loaded", value: String(count), note: "From backend", icon: "description" },
      { label: "Latest Week Start", value: state.briefs.length && isValidDate(state.briefs[0].week_start) ? formatDate(state.briefs[0].week_start) : "—", note: "Most recent brief", icon: "calendar_today" },
      { label: "Papers Analyzed (latest)", value: state.briefs.length && typeof state.briefs[0].papers_analyzed === "number" ? String(state.briefs[0].papers_analyzed) : "—", note: "Reported by backend", icon: "analytics" },
      { label: "Data Sufficiency", value: state.briefs.length ? "Recorded" : "None", note: "No invented metrics", icon: "verified" },
    ];
    for (const cell of cells) {
      const card = make("div", "bg-surface-container rounded-xl p-space-lg flex flex-col justify-between gap-space-sm shadow-sm");
      const top = make("div", "flex items-center justify-between");
      top.appendChild(make("span", "font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider", cell.label));
      top.appendChild(make("span", "material-symbols-outlined text-[18px] text-primary", cell.icon));
      card.appendChild(top);
      const bottom = make("div", "flex items-baseline justify-between gap-space-sm");
      bottom.appendChild(make("span", "font-display-lg text-display-lg text-on-surface", cell.value));
      bottom.appendChild(make("span", "font-label-sm text-label-sm text-secondary bg-secondary/10 px-space-sm py-0.5 rounded", cell.note));
      card.appendChild(bottom);
      grid.appendChild(card);
    }
  }

  function renderEmpty(container) {
    const empty = make("section", "bg-surface-container rounded-xl p-space-lg flex flex-col gap-space-md shadow-sm items-center text-center py-10");
    empty.appendChild(make("span", "material-symbols-outlined text-[32px] text-outline", "hourglass_empty"));
    empty.appendChild(make("h3", "font-body-md text-body-md font-medium text-on-surface", "No weekly brief generated yet"));
    empty.appendChild(make("p", "font-body-sm text-body-sm text-outline", "Generate a brief to synthesize analyzed papers into a factual weekly digest."));
    container.appendChild(empty);
  }

  function buildBriefCard(brief, index) {
    const card = make("section", "bg-surface-container rounded-xl p-space-lg flex flex-col gap-space-md shadow-sm");
    const header = make("div", "flex items-center justify-between");
    const left = make("div", "flex items-center gap-space-sm");
    left.appendChild(make("span", "font-label-sm text-label-sm text-primary bg-primary/10 px-space-sm py-0.5 rounded", `#${index + 1}`));
    const start = isValidDate(brief.week_start) ? formatDate(brief.week_start) : "Week start unavailable";
    const end = isValidDate(brief.week_end) ? formatDate(brief.week_end) : "Week end unavailable";
    left.appendChild(make("h2", "font-headline-md text-headline-md text-on-surface", `${start} – ${end}`));
    header.appendChild(left);
    const meta = make("span", "font-label-sm text-label-sm text-outline", typeof brief.papers_analyzed === "number" ? `${brief.papers_analyzed} papers analyzed` : "papers analyzed unavailable");
    header.appendChild(meta);
    card.appendChild(header);

    const content = brief.content;
    const body = make("div", "bg-surface-container-low p-space-md rounded-lg font-body-sm text-body-sm text-on-surface-variant whitespace-pre-wrap break-words");
    if (typeof content === "string" && content.trim() !== "") {
      body.textContent = content;
    } else {
      body.textContent = "Brief content unavailable.";
    }
    card.appendChild(body);

    const footer = make("div", "flex flex-wrap items-center gap-space-sm font-label-sm text-label-sm text-outline");
    footer.appendChild(make("span", "", `Generated: ${brief.created_at ? String(brief.created_at) : "unknown"}`));
    if (isPositiveInt(brief.id)) {
      footer.appendChild(make("span", "text-outline-variant", "·"));
      footer.appendChild(make("span", "", `Brief ID: ${brief.id}`));
    }
    card.appendChild(footer);
    return card;
  }

  function renderBriefs() {
    const main = byId("brief-main");
    if (!main) return;
    main.textContent = "";
    main.setAttribute("data-ready", "true");
    if (state.loadError) {
      const box = make("section", "bg-surface-container rounded-xl p-space-lg shadow-sm flex flex-col items-center gap-space-sm py-8");
      box.appendChild(make("p", "font-body-sm text-body-sm text-error", `Unable to load weekly briefs: ${state.loadError.message}`));
      const retry = make("button", "px-space-md py-1.5 rounded-lg bg-surface-container-high text-primary font-label-sm text-label-sm font-medium", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => loadBriefs());
      box.appendChild(retry);
      main.appendChild(box);
      return;
    }
    if (state.loading && state.briefs.length === 0) {
      main.appendChild(make("section", "bg-surface-container rounded-xl p-space-lg shadow-sm py-8 text-center font-body-sm text-body-sm text-on-surface-variant", "Loading weekly briefs..."));
      return;
    }
    if (state.briefs.length === 0) {
      renderEmpty(main);
      return;
    }
    state.briefs.forEach((brief, idx) => main.appendChild(buildBriefCard(brief, idx)));
  }

  function renderSidebar() {
    const side = byId("brief-sidebar");
    if (!side) return;
    side.textContent = "";
    const status = make("div", "bg-surface-container rounded-xl p-space-lg flex flex-col gap-space-md shadow-sm");
    const header = make("div", "flex items-center justify-between");
    header.appendChild(make("h3", "font-headline-sm text-headline-sm text-on-surface", "Brief Generation Status"));
    const badgeText = state.generating ? "Generating" : state.generateError ? "Failed" : state.briefs.length ? "Loaded" : "Empty";
    header.appendChild(make("span", "font-label-sm text-label-sm text-secondary bg-secondary/10 px-space-sm py-0.5 rounded", badgeText));
    status.appendChild(header);
    const rows = make("div", "flex flex-col gap-space-sm");
    const lastRow = make("div", "flex items-center justify-between py-space-xs bg-surface-container-low px-space-md rounded-lg");
    lastRow.appendChild(make("span", "font-body-sm text-body-sm text-on-surface-variant", "Briefs available"));
    lastRow.appendChild(make("span", "font-label-md text-label-md text-on-surface", String(state.briefs.length)));
    rows.appendChild(lastRow);
    const noteRow = make("div", "flex items-center justify-between py-space-xs bg-surface-container-low px-space-md rounded-lg");
    noteRow.appendChild(make("span", "font-body-sm text-body-sm text-on-surface-variant", "Detailed analytics"));
    noteRow.appendChild(make("span", "font-label-md text-label-md text-outline", "Not exposed"));
    rows.appendChild(noteRow);
    status.appendChild(rows);
    side.appendChild(status);

    const note = make("div", "bg-surface-container rounded-xl p-space-lg flex flex-col gap-space-sm shadow-sm");
    note.appendChild(make("h3", "font-headline-sm text-headline-sm text-on-surface", "About this data"));
    note.appendChild(make("p", "font-body-sm text-body-sm text-on-surface-variant", "Briefs are rendered verbatim from the backend. Trend charts, recommendations, reading-progress metrics, and per-paper breakdowns are not provided by the current API and are not fabricated."));
    side.appendChild(note);
  }

  function renderGenerateFeedback() {
    const el = byId("brief-generate-feedback");
    if (!el) return;
    el.textContent = "";
    if (state.generateError) {
      el.appendChild(make("div", "bg-error/15 text-error rounded-lg p-space-sm font-body-sm text-body-sm", `Unable to generate brief: ${state.generateError.message}`));
    } else if (state.generateSuccess) {
      el.appendChild(make("div", "bg-secondary/15 text-secondary rounded-lg p-space-sm font-body-sm text-body-sm", state.generateSuccess));
    }
    el.hidden = !(state.generateError || state.generateSuccess);
  }

  function renderWeekLabel() {
    const label = byId("week-range-label");
    if (!label) return;
    if (state.briefs.length && isValidDate(state.briefs[0].week_start)) {
      const s = formatDate(state.briefs[0].week_start);
      const e = isValidDate(state.briefs[0].week_end) ? formatDate(state.briefs[0].week_end) : s;
      label.textContent = `${s} – ${e}`;
    } else if (state.loading) {
      label.textContent = "Loading briefs...";
    } else {
      label.textContent = "No briefs";
    }
  }

  async function loadBriefs() {
    const requestId = ++state.requestId;
    state.loading = true;
    state.loadError = null;
    renderBriefs();
    renderKpis();
    renderWeekLabel();
    if (!api) {
      state.loading = false;
      state.loadError = { message: "API client unavailable." };
      renderBriefs();
      renderKpis();
      return;
    }
    try {
      const briefs = await api.listWeeklyBriefs();
      if (requestId !== state.requestId) return;
      state.briefs = Array.isArray(briefs) ? briefs : [];
      state.loading = false;
      renderBriefs();
      renderKpis();
      renderSidebar();
      renderWeekLabel();
    } catch (error) {
      if (requestId !== state.requestId) return;
      state.loading = false;
      state.briefs = [];
      state.loadError = { message: error && error.message ? error.message : "Request failed." };
      renderBriefs();
      renderKpis();
      renderSidebar();
      renderWeekLabel();
    }
  }

  async function generateBrief() {
    if (state.generating) return { ok: false, duplicate: true };
    const range = readDateRange();
    if (!range.ok) {
      state.generateError = { message: range.message };
      state.generateSuccess = null;
      renderGenerateFeedback();
      renderSidebar();
      return { ok: false };
    }
    state.generating = true;
    state.generateError = null;
    state.generateSuccess = null;
    renderGenerateFeedback();
    renderSidebar();
    const beforeIds = new Set(state.briefs.map((b) => b.id).filter((id) => isPositiveInt(id)));
    try {
      const result = await api.runWeeklyBrief(range.payload);
      const status = result && result.status ? String(result.status) : "UNKNOWN";
      if (status === "ERROR" || status === "FAILED") {
        throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join("; ") : `generation returned status ${status}`);
      }
      await loadBriefs();
      const afterIds = state.briefs.map((b) => b.id).filter((id) => isPositiveInt(id));
      const persisted = afterIds.some((id) => !beforeIds.has(id)) || (beforeIds.size === 0 && state.briefs.length > 0);
      if (!persisted) {
        state.generateError = { message: "generation completed but no new brief was persisted" };
        state.generateSuccess = null;
        renderGenerateFeedback();
        renderSidebar();
        return { ok: false, result };
      }
      state.generateSuccess = "Weekly brief generated and verified in the archive.";
      state.generateError = null;
      renderGenerateFeedback();
      renderSidebar();
      emitEvent("briefs:changed");
      return { ok: true, result };
    } catch (error) {
      state.generateError = { message: error && error.message ? error.message : "Request failed." };
      state.generateSuccess = null;
      renderGenerateFeedback();
      renderSidebar();
      return { ok: false };
    } finally {
      state.generating = false;
      renderSidebar();
    }
  }

  function markUnsupported() {
    const exportBtn = byId("export-brief-btn");
    if (exportBtn) {
      exportBtn.disabled = true;
      exportBtn.title = "Export is not supported by the current API";
    }
    const prev = byId("prev-week-btn");
    if (prev) {
      prev.disabled = true;
      prev.title = "Historical navigation is not supported by the current API";
    }
    const next = byId("next-week-btn");
    if (next) {
      next.disabled = true;
      next.title = "Historical navigation is not supported by the current API";
    }
  }

  function setupStaticControls() {
    markUnsupported();
    const genBtn = byId("generate-brief-btn");
    if (genBtn) {
      genBtn.addEventListener("click", () => generateBrief());
    }
  }

  function init() {
    if (!byId("brief-main")) return;
    if (!byId("brief-global-status")) {
      const layout = byId("brief-layout");
      if (layout && layout.parentNode) {
        const status = make("div", "", "");
        status.id = "brief-global-status";
        status.hidden = true;
        layout.parentNode.insertBefore(status, layout);
      }
    }
    if (!byId("brief-generate-feedback")) {
      const layout = byId("brief-layout");
      if (layout && layout.parentNode) {
        const fb = make("div", "", "");
        fb.id = "brief-generate-feedback";
        fb.hidden = true;
        layout.parentNode.insertBefore(fb, layout.nextSibling);
      }
    }
  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    loadBriefs();
  };
  onEvent("briefs:changed", reloadFromEvent);
  onEvent("papers:changed", reloadFromEvent);

  setupStaticControls();
    renderKpis();
    renderSidebar();
    loadBriefs();
  }

  window.ScholarFlowWeeklyBrief = {
    init,
    setupStaticControls,
    loadBriefs,
    generateBrief,
    renderBriefs,
    renderKpis,
    readDateRange,
    state,
  };

  setupStaticControls();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
