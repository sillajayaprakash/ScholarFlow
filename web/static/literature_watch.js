(function () {
  "use strict";

  window.initLiteratureWatch = function () {};

  const api = window.ScholarFlowAPI;
  const state = { papers: [], filter: "all", scanRunning: false, loading: false };
  const SELF = "literature_watch";
  const emitEvent = (type, detail) => {
    if (api && api.events && typeof api.events.emit === "function") {
      api.events.emit(type, Object.assign({ source: SELF }, detail || {}));
    }
  };
  const onEvent = (type, handler) => {
    if (api && api.events && typeof api.events.on === "function") api.events.on(type, handler);
  };
  const byId = (id) => document.getElementById(id);
  const setText = (id, value) => {
    const node = byId(id);
    if (node) { node.textContent = value == null ? "" : String(value); node.setAttribute("data-ready", "true"); }
  };
  const clear = (node) => {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
    node.setAttribute("data-ready", "true");
  };
  const make = (tag, className, value) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = String(value);
    return node;
  };
  const formatNumber = (value) => {
    const number = Number(value);
    return Number.isFinite(number) ? number.toLocaleString() : "0";
  };
  const formatDate = (value) => {
    if (!value) return "N/A";
    const text = String(value);
    return text.length >= 10 ? text.slice(0, 10) : text;
  };
  const relativeTime = (value) => {
    const timestamp = Date.parse(value);
    if (!Number.isFinite(timestamp)) return "N/A";
    const diff = Date.now() - timestamp;
    if (diff < 60000) return "Just now";
    if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
    if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
    return `${Math.floor(diff / 86400000)}d ago`;
  };
  const truncate = (value, limit) => {
    const text = value == null ? "" : String(value);
    return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
  };
  const errorText = (error) => (error && error.message ? error.message : "Request failed.");

  function setGlobalStatus(message, kind) {
    setText("diagnostic-text", message);
    setText("diagnostic-log-id", kind === "error" ? "Backend request failed" : "ScholarFlow API");
  }

  function sectionEmpty(container, message) {
    clear(container);
    if (container) {
      container.appendChild(make(
        "div",
        "p-space-sm rounded-lg bg-surface-container-low text-on-surface-variant font-body-sm text-body-sm",
        message
      ));
    }
  }

  function sectionError(container, message, retry) {
    clear(container);
    if (!container) return;
    const box = make("div", "p-space-sm rounded-lg bg-error/10 text-error font-body-sm text-body-sm", message);
    if (retry) {
      const button = make("button", "mt-space-xs px-space-sm py-1 rounded bg-error/20 text-error font-label-sm text-label-sm", "Retry");
      button.type = "button";
      button.addEventListener("click", retry);
      box.appendChild(button);
    }
    container.appendChild(box);
  }

  function setLoading(container, message) {
    clear(container);
    if (container) {
      container.appendChild(make(
        "div",
        "p-space-sm rounded-lg bg-surface-container-low text-outline font-body-sm text-body-sm",
        message
      ));
    }
  }

  function setButtonLoading(button, loading) {
    if (!button) return;
    button.disabled = loading;
    button.setAttribute("aria-busy", loading ? "true" : "false");
  }

  async function withButton(button, action) {
    if (!button || button.disabled) return;
    setButtonLoading(button, true);
    try {
      await action();
    } catch (error) {
      setGlobalStatus(`Action failed: ${errorText(error)}`, "error");
    } finally {
      setButtonLoading(button, false);
    }
  }

  function disableControl(id, reason) {
    const control = byId(id);
    if (!control) return;
    control.disabled = true;
    control.title = reason;
    control.setAttribute("aria-disabled", "true");
  }

  function iconButton(icon, title, className) {
    const button = make("button", className);
    button.type = "button";
    button.title = title;
    button.appendChild(make("span", "material-symbols-outlined text-[18px]", icon));
    return button;
  }

  function textButton(icon, label, className) {
    const button = make("button", className);
    button.type = "button";
    button.appendChild(make("span", "material-symbols-outlined text-[15px]", icon));
    button.appendChild(make("span", "", label));
    return button;
  }

  function filteredPapers() {
    const now = Date.now();
    if (state.filter === "relevant") {
      return state.papers.filter((paper) => Number(paper.relevance_score) >= 0.9);
    }
    if (state.filter === "recent") {
      return state.papers.filter((paper) => {
        const timestamp = Date.parse(paper.created_at || paper.published_date);
        return Number.isFinite(timestamp) && now - timestamp <= 86400000;
      });
    }
    return state.papers;
  }

  function setFilterButton(id, active) {
    const button = byId(id);
    if (!button) return;
    button.className = active
      ? "px-space-sm py-1 rounded-lg bg-primary-container text-on-primary-container font-label-sm text-label-sm font-medium shadow-sm"
      : "px-space-sm py-1 rounded-lg bg-surface-container hover:bg-surface-container-high text-on-surface-variant hover:text-on-surface font-label-sm text-label-sm transition-colors";
    button.setAttribute("aria-pressed", active ? "true" : "false");
  }

  function renderPapers(papers) {
    const list = byId("papers-list");
    if (!list) return;
    if (!Array.isArray(papers) || papers.length === 0) {
      clear(list);
      const empty = byId("papers-empty-state");
      if (empty) empty.hidden = false;
      setText("empty-title", "No papers match the current filter");
      setText("empty-text", "Run a manual discovery scan or reset the filters to load papers from the local library.");
      setText("papers-count", "0 shown");
      return;
    }

    clear(list);
    const empty = byId("papers-empty-state");
    if (empty) empty.hidden = true;
    setText("papers-count", `${papers.length} shown`);

    papers.slice(0, 10).forEach((paper) => {
      const article = make("article", "p-space-md rounded-xl bg-surface-container-low hover:bg-surface-container transition-all flex flex-col gap-space-sm group");
      const top = make("div", "flex items-start justify-between gap-space-md");
      const meta = make("div", "flex items-center gap-space-xs flex-wrap font-label-sm text-label-sm text-outline");
      const score = Number(paper.relevance_score);
      const match = Number.isFinite(score) ? `${Math.round(score <= 1 ? score * 100 : score)}% Match` : "New";
      const matchBadge = make("span", "inline-flex items-center gap-1 px-2 py-0.5 rounded bg-secondary/10 text-secondary font-semibold");
      matchBadge.appendChild(make("span", "w-1.5 h-1.5 rounded-full bg-secondary"));
      matchBadge.appendChild(make("span", "", match));
      meta.appendChild(matchBadge);
      meta.appendChild(make("span", "", "•"));
      meta.appendChild(make("span", "font-mono text-tertiary", paper.arxiv_id ? `arXiv:${paper.arxiv_id}` : paper.source || "Paper"));
      meta.appendChild(make("span", "", "•"));
      meta.appendChild(make("span", "", formatDate(paper.published_date || paper.created_at)));
      meta.appendChild(make("span", "", "•"));
      meta.appendChild(make("span", "text-on-surface-variant font-mono", paper.source || "local"));
      const categories = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean);
      if (categories.length > 0) {
        meta.appendChild(make("span", "", "•"));
        meta.appendChild(make("span", "px-1.5 py-0.5 rounded bg-surface-container text-primary font-medium", categories[0]));
      }

      const bookmark = iconButton(paper.is_favorite ? "bookmark" : "bookmark_border", paper.is_favorite ? "Remove bookmark" : "Bookmark", "p-1 text-outline hover:text-on-surface transition-colors");
      bookmark.addEventListener("click", () => withButton(bookmark, async () => {
        const next = !paper.is_favorite;
        const result = await api.setPaperFavorite(paper.id, next);
        if (!result || result.success !== true) throw new Error("Bookmark update did not succeed.");
        paper.is_favorite = next;
        bookmark.textContent = "";
        bookmark.appendChild(make("span", "material-symbols-outlined text-[18px]", next ? "bookmark" : "bookmark_border"));
        bookmark.title = next ? "Remove bookmark" : "Bookmark";
        setGlobalStatus(next ? "Paper bookmarked." : "Bookmark removed.", "success");
        emitEvent("papers:changed");
      }));
      top.appendChild(meta);
      top.appendChild(bookmark);
      article.appendChild(top);

      const title = make("h3", "font-headline-sm text-headline-sm font-semibold text-on-surface hover:text-primary transition-colors cursor-pointer leading-snug", paper.title || "Untitled paper");
      title.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(paper.id)}`;
      });
      article.appendChild(title);
      article.appendChild(make("p", "font-body-sm text-body-sm text-outline mt-1", paper.authors || "Unknown authors"));
      article.appendChild(make("p", "font-body-md text-body-md text-on-surface-variant leading-relaxed", truncate(paper.abstract, 280) || "No abstract available."));

      const footer = make("div", "flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm pt-space-xs");
      const tags = make("div", "flex items-center gap-space-xs flex-wrap");
      categories.slice(0, 3).forEach((category) => {
        tags.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container text-on-surface-variant", `#${category.replace(/\s+/g, "")}`));
      });
      const actions = make("div", "flex items-center gap-space-xs shrink-0");

      const analyze = textButton("auto_awesome", "AI Analyze", "flex items-center gap-1 px-space-sm py-1 rounded bg-surface-container hover:bg-surface-container-high text-primary font-label-sm text-label-sm transition-colors");
      analyze.addEventListener("click", () => withButton(analyze, async () => {
        const result = await api.runAnalysis({ paper_id: paper.id, max_papers: 1 });
        if (!result || Number(result.analyses_completed) < 1) {
          throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "Analysis did not complete.");
        }
        setGlobalStatus("Analysis completed.", "success");
        emitEvent("papers:changed");
      }));
      actions.appendChild(analyze);

      const planner = textButton("event_upcoming", "Add to Planner", "flex items-center gap-1 px-space-sm py-1 rounded bg-surface-container hover:bg-surface-container-high text-on-surface-variant hover:text-on-surface font-label-sm text-label-sm transition-colors");
      planner.disabled = true;
      planner.title = "Open the paper and use Reading Planner to schedule it.";
      actions.appendChild(planner);

      const save = textButton("library_add", "Save to Library", "flex items-center gap-1 px-space-sm py-1 rounded bg-surface-container hover:bg-surface-container-high text-on-surface-variant hover:text-on-surface font-label-sm text-label-sm transition-colors");
      save.addEventListener("click", () => withButton(save, async () => {
        const result = await api.setPaperFavorite(paper.id, true);
        if (!result || result.success !== true) throw new Error("Paper could not be saved.");
        setGlobalStatus("Paper saved to library.", "success");
        emitEvent("papers:changed");
      }));
      actions.appendChild(save);

      footer.appendChild(tags);
      footer.appendChild(actions);
      article.appendChild(footer);
      list.appendChild(article);
    });
  }

  function applyFilter() {
    setFilterButton("filter-all-btn", state.filter === "all");
    setFilterButton("filter-relevant-btn", state.filter === "relevant");
    setFilterButton("filter-recent-btn", state.filter === "recent");
    renderPapers(filteredPapers());
  }

  async function loadPapers() {
    const list = byId("papers-list");
    setLoading(list, "Loading discovered papers...");
    try {
      const papers = await api.listPapers({});
      if (!Array.isArray(papers)) throw new Error("Invalid papers response.");
      state.papers = papers;
      const now = Date.now();
      const week = 7 * 86400000;
      const currentWeek = papers.filter((paper) => {
        const timestamp = Date.parse(paper.created_at);
        return Number.isFinite(timestamp) && timestamp >= now - week;
      }).length;
      const previousWeek = papers.filter((paper) => {
        const timestamp = Date.parse(paper.created_at);
        return Number.isFinite(timestamp) && timestamp >= now - (2 * week) && timestamp < now - week;
      }).length;
      const delta = currentWeek - previousWeek;
      setText("stat-new-papers", formatNumber(currentWeek));
      setText("stat-new-papers-badge", `${delta >= 0 ? "+" : ""}${formatNumber(delta)} vs last week`);
      setText("stat-new-papers-icon", delta < 0 ? "trending_down" : "trending_up");
      setText("stat-new-papers-note", `${formatNumber(papers.length)} loaded papers (max 100)`);
      applyFilter();
      return true;
    } catch (error) {
      sectionError(list, `Unable to load papers: ${errorText(error)}`, loadPapers);
      setText("stat-new-papers", "—");
      setText("stat-new-papers-badge", "Unavailable");
      setText("stat-new-papers-note", "Papers unavailable");
      setText("papers-count", "Unavailable");
      setGlobalStatus(`Papers unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  function renderLogs(logs) {
    const list = byId("scan-activity-list");
    if (!list) return;
    if (!Array.isArray(logs) || logs.length === 0) {
      sectionEmpty(list, "No agent activity reported.");
      return;
    }
    clear(list);
    logs.slice(0, 5).forEach((log) => {
      const row = make("div", "relative flex flex-col gap-0.5");
      const dot = make("span", "absolute -left-6 top-1 w-2.5 h-2.5 rounded-full bg-secondary");
      row.appendChild(dot);
      const meta = make("div", "flex items-center gap-space-xs font-label-sm text-label-sm text-outline");
      meta.appendChild(make("span", "font-mono text-tertiary", relativeTime(log.created_at)));
      meta.appendChild(make("span", "", "•"));
      meta.appendChild(make("span", "text-on-surface font-medium", log.message || "Agent event"));
      row.appendChild(meta);
      if (log.tool_name || log.status) {
        row.appendChild(make("p", "font-body-sm text-body-sm text-on-surface-variant", `${log.tool_name || "Agent"}${log.status ? ` • ${log.status}` : ""}`));
      }
      list.appendChild(row);
    });
  }

  async function loadAgent() {
    try {
      const data = await api.getAgentStatus();
      if (!data || typeof data !== "object") throw new Error("Invalid agent status response.");
      const status = data.status || "IDLE";
      const metrics = data.metrics || {};
      const logs = Array.isArray(data.logs) ? data.logs : [];
      const latest = logs[0];
      setText("daemon-status", `Status: ${status}`);
      const dot = byId("daemon-status-dot");
      if (dot) dot.className = `w-2 h-2 rounded-full ${status === "RUNNING" ? "bg-secondary animate-pulse" : "bg-outline"}`;
      setText("daemon-last-scan", latest ? relativeTime(latest.created_at) : "No scans");
      setText("daemon-papers-fetched", `${formatNumber(metrics.papers_fetched)} raw`);
      setText("daemon-duplicates", `${formatNumber(metrics.duplicates_skipped)} removed`);
      setText("daemon-shortlisted", `${formatNumber(metrics.papers_saved)} papers`);
      setText("stat-last-scan", latest ? relativeTime(latest.created_at) : "No scans");
      setText("stat-last-scan-badge", status);
      setText("stat-last-scan-note", latest ? `${latest.tool_name || "Agent"} • ${latest.status || "unknown"}` : "No agent logs");
      const lastDot = byId("stat-last-scan-dot");
      if (lastDot) lastDot.className = "w-1.5 h-1.5 rounded-full bg-secondary";
      renderLogs(logs);
      return true;
    } catch (error) {
      setText("daemon-status", "Status: Unavailable");
      setText("daemon-last-scan", "Unavailable");
      setText("daemon-papers-fetched", "—");
      setText("daemon-duplicates", "—");
      setText("daemon-shortlisted", "—");
      setText("stat-last-scan", "Unavailable");
      setText("stat-last-scan-badge", "Unavailable");
      setText("stat-last-scan-note", "Agent status unavailable");
      sectionError(byId("scan-activity-list"), `Unable to load agent status: ${errorText(error)}`, loadAgent);
      setGlobalStatus(`Agent status unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  async function handleScan() {
    if (state.scanRunning || !api) return;
    const topicInput = byId("literature-topic-input");
    const rawTopic = topicInput && typeof topicInput.value === "string" ? topicInput.value : "";
    const topic = rawTopic.trim();
    if (!topic) {
      setGlobalStatus("Enter a research topic before scanning.", "error");
      return;
    }
    if (topic.length > 200) {
      setGlobalStatus("Research topic must be 200 characters or fewer.", "error");
      return;
    }
    state.scanRunning = true;
    const scanButton = byId("scanNowBtn");
    const ingestButton = byId("trigger-ingestion-btn");
    setButtonLoading(scanButton, true);
    setButtonLoading(ingestButton, true);
    setGlobalStatus("Running manual discovery scan...", "info");
    try {
      const result = await api.runDiscovery({ topic, max_papers: 5 });
      if (!result || result.status !== "COMPLETED") {
        const detail = result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "No completion status returned.";
        throw new Error(`Scan did not complete: ${detail}`);
      }
      setGlobalStatus(`Scan complete: ${formatNumber(result.papers_saved)} papers saved.`, "success");
      emitEvent("papers:changed");
      await initLiteratureWatchData();
    } catch (error) {
      setGlobalStatus(`Scan failed: ${errorText(error)}`, "error");
    } finally {
      state.scanRunning = false;
      setButtonLoading(scanButton, false);
      setButtonLoading(ingestButton, false);
    }
  }

  function markUnsupported() {
    disableControl("openModalBtn", "Topic management is not implemented in the backend.");
    disableControl("topicSearchInput", "Topic filtering is unavailable without topic management.");
    disableControl("topic-sort-select", "Topic sorting is unavailable without topic management.");
    disableControl("topic-filter-select", "Topic filtering is unavailable without topic management.");

    sectionEmpty(byId("topics-grid"), "Configured research topics are unavailable because the backend has no topic-management API.");
    setText("topic-count", "—");
    setText("stat-monitored-topics", "—");
    setText("stat-monitored-topics-badge", "Unavailable");
    setText("stat-monitored-topics-note", "Topic management is not implemented in the backend.");
    const monitoredDot = byId("stat-monitored-topics-dot");
    if (monitoredDot) monitoredDot.className = "w-1.5 h-1.5 rounded-full bg-outline";

    setText("harvest-cycle-label", "Harvest Cycle: Manual Scan Only");
    setText("page-description", "Discover academic preprints from the local ScholarFlow library and run manual scans. Automatic topic monitoring is not implemented.");
    setText("live-status-label", "Sub-Process Unavailable");
    setText("live-cycle-label", "Manual scans only");
    setText("live-description", "Automatic topic monitoring is not implemented. Use Scan Now for a manual discovery run.");
    setText("live-progress-label", "0%");
    const banner = byId("liveScanningBanner");
    if (banner) banner.setAttribute("data-ready", "true");
    const liveBar = byId("live-progress-bar");
    if (liveBar) liveBar.style.width = "0%";
    const spinner = byId("live-spinner");
    if (spinner) spinner.className = "material-symbols-outlined text-primary text-[24px]";

    sectionEmpty(byId("archive-coverage-list"), "Archive coverage metrics are not exposed by the backend.");

    const form = byId("addTopicForm");
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        setGlobalStatus("Topic creation is unavailable.", "error");
      });
    }
  }

  async function initLiteratureWatchData() {
    if (!api) {
      setGlobalStatus("API client unavailable.", "error");
      return;
    }
    if (state.loading) return;
    state.loading = true;
    setGlobalStatus("Loading Literature Watch data...", "info");
    const results = await Promise.allSettled([loadPapers(), loadAgent()]);
    state.loading = false;
    const failures = results.filter((result) => result.status === "rejected" || result.value === false).length;
    if (failures > 0) {
      setGlobalStatus(`${failures} Literature Watch section(s) could not be loaded.`, "error");
    } else {
      setGlobalStatus("Literature Watch data loaded.", "success");
    }
  }

  const scanButton = byId("scanNowBtn");
  if (scanButton) scanButton.addEventListener("click", handleScan);
  const ingestButton = byId("trigger-ingestion-btn");
  if (ingestButton) ingestButton.addEventListener("click", handleScan);
  const allButton = byId("filter-all-btn");
  if (allButton) allButton.addEventListener("click", () => { state.filter = "all"; applyFilter(); });
  const relevantButton = byId("filter-relevant-btn");
  if (relevantButton) relevantButton.addEventListener("click", () => { state.filter = "relevant"; applyFilter(); });
  const recentButton = byId("filter-recent-btn");
  if (recentButton) recentButton.addEventListener("click", () => { state.filter = "recent"; applyFilter(); });
  const resetButton = byId("reset-filters-btn");
  if (resetButton) resetButton.addEventListener("click", () => { state.filter = "all"; applyFilter(); });

  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    initLiteratureWatchData();
  };
  onEvent("papers:changed", reloadFromEvent);
  onEvent("plans:changed", reloadFromEvent);
  onEvent("briefs:changed", reloadFromEvent);

  markUnsupported();

  window.ScholarFlowLiteratureWatch = {
    init: initLiteratureWatchData,
    loadPapers,
    loadAgent,
    handleScan,
    applyFilter,
    renderPapers,
    renderLogs,
    setGlobalStatus,
    state,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initLiteratureWatchData);
  } else {
    initLiteratureWatchData();
  }
})();

(function () {
  const btn = document.getElementById('diagnostic-close-btn');
  if (btn) btn.addEventListener('click', () => { const banner = document.getElementById('diagnosticBanner'); if (banner) banner.remove(); });
})();
