(function () {
  "use strict";

  window.initDashboard = function () {};

  const api = window.ScholarFlowAPI;
  const state = { scanRunning: false, loading: false };
  const SELF = "dashboard";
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
  const truncate = (value, limit) => {
    const text = value == null ? "" : String(value);
    return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
  };
  const errorText = (error) => (error && error.message ? error.message : "Request failed.");

  function setGlobalStatus(message, kind) {
    setText("dashboard-sync-status", message);
    const summary = byId("dashboard-scan-summary");
    if (summary) summary.textContent = kind === "success" ? message : kind === "error" ? "Dashboard update failed" : "Connecting...";
    const retry = byId("dashboard-retry-btn");
    if (retry) retry.hidden = kind !== "error";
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
    button.appendChild(make("span", "material-symbols-outlined text-[16px]", icon));
    button.appendChild(make("span", "", label));
    return button;
  }

  async function loadStats() {
    try {
      const stats = await api.getStats();
      if (!stats || typeof stats !== "object") throw new Error("Invalid stats response.");
      const totalPapers = Number(stats.total_papers) || 0;
      const analyzed = Number(stats.analyzed_papers) || 0;
      const totalPlans = Number(stats.total_plans) || 0;
      const completedPlans = Number(stats.completed_plans) || 0;
      const pendingPlans = Math.max(0, totalPlans - completedPlans);
      const progress = totalPlans ? Math.round((completedPlans / totalPlans) * 100) : 0;

      setText("stat-total-papers", formatNumber(totalPapers));
      setText("stat-library-papers", formatNumber(totalPapers));
      setText("stat-analyzed-papers", `${formatNumber(analyzed)} analyzed`);
      setText("stat-reading-progress", `${progress}%`);
      setText("stat-reading-detail", `${formatNumber(completedPlans)}/${formatNumber(totalPlans)} plans`);
      setText("stat-deadlines", formatNumber(pendingPlans));
      setText("stat-deadlines-detail", pendingPlans ? "Pending plans" : "No pending plans");
      const bar = byId("stat-reading-bar");
      if (bar) { bar.style.width = `${progress}%`; bar.setAttribute("data-ready", "true"); }
      return true;
    } catch (error) {
      setText("stat-total-papers", "—");
      setText("stat-library-papers", "—");
      setText("stat-analyzed-papers", "Unavailable");
      setText("stat-reading-progress", "—");
      setText("stat-reading-detail", "Unavailable");
      setText("stat-deadlines", "—");
      setText("stat-deadlines-detail", "Unavailable");
      const bar = byId("stat-reading-bar");
      if (bar) bar.setAttribute("data-ready", "true");
      setGlobalStatus(`Stats unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  function renderPapers(papers) {
    const list = byId("recent-papers-list");
    if (!list) return;
    if (!Array.isArray(papers) || papers.length === 0) {
      sectionEmpty(list, "No recent papers found.");
      setText("recent-papers-count", "No recent papers");
      return;
    }

    clear(list);
    papers.slice(0, 3).forEach((paper) => {
      const article = make("article", "bg-surface-container p-space-lg rounded-xl flex flex-col gap-space-sm shadow-sm hover:bg-surface-container-high transition-all");
      const top = make("div", "flex flex-col sm:flex-row sm:items-start justify-between gap-space-xs");
      const badges = make("div", "flex flex-wrap items-center gap-space-xs");
      const score = Number(paper.relevance_score);
      const match = Number.isFinite(score) ? `${Math.round(score <= 1 ? score * 100 : score)}% Match` : "New";
      badges.appendChild(make("span", "font-label-sm text-label-sm text-secondary bg-secondary/10 px-2 py-0.5 rounded font-mono font-medium", match));
      badges.appendChild(make("span", "font-label-sm text-label-sm text-outline bg-surface-container-lowest px-2 py-0.5 rounded", paper.source || paper.arxiv_id || "Paper"));
      badges.appendChild(make("span", "font-label-sm text-label-sm text-on-surface-variant", formatDate(paper.published_date || paper.created_at)));

      const actions = make("div", "flex items-center gap-space-xs self-end sm:self-auto");
      const bookmark = iconButton(paper.is_favorite ? "bookmark" : "bookmark_border", paper.is_favorite ? "Remove bookmark" : "Bookmark", "text-outline hover:text-secondary p-1 transition-colors");
      bookmark.addEventListener("click", () => withButton(bookmark, async () => {
        const next = !paper.is_favorite;
        const result = await api.setPaperFavorite(paper.id, next);
        if (!result || result.success !== true) throw new Error("Favorite update did not succeed.");
        paper.is_favorite = next;
        bookmark.textContent = "";
        bookmark.appendChild(make("span", "material-symbols-outlined text-[18px]", next ? "bookmark" : "bookmark_border"));
        bookmark.title = next ? "Remove bookmark" : "Bookmark";
        setGlobalStatus(next ? "Paper saved to library." : "Paper removed from library.", "success");
        emitEvent("papers:changed");
      }));
      actions.appendChild(bookmark);

      const open = iconButton("open_in_new", "Open PDF", "text-outline hover:text-on-surface p-1 transition-colors");
      if (paper.pdf_url) {
        open.addEventListener("click", () => window.open(paper.pdf_url, "_blank", "noopener,noreferrer"));
      } else {
        open.disabled = true;
        open.title = "No PDF URL available.";
      }
      actions.appendChild(open);
      top.appendChild(badges);
      top.appendChild(actions);
      article.appendChild(top);

      const title = make("h3", "font-headline-sm text-headline-sm text-on-surface hover:text-primary transition-colors cursor-pointer leading-snug", paper.title || "Untitled paper");
      title.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(paper.id)}`;
      });
      article.appendChild(title);
      article.appendChild(make("div", "font-body-sm text-body-sm text-outline flex items-center gap-space-xs flex-wrap", paper.authors || "Unknown authors"));
      article.appendChild(make("p", "font-body-md text-body-md text-on-surface-variant line-clamp-2 leading-relaxed", truncate(paper.abstract, 260) || "No abstract available."));

      const categories = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean).slice(0, 3);
      const footer = make("div", "flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm pt-space-xs mt-space-xs");
      const categoryWrap = make("div", "flex items-center gap-space-xs flex-wrap");
      categories.forEach((category) => categoryWrap.appendChild(make("span", "font-label-sm text-label-sm bg-surface-container-lowest text-on-surface-variant px-space-sm py-0.5 rounded", category)));
      const actionWrap = make("div", "flex items-center gap-space-xs");

      const summary = textButton("auto_fix_high", "AI Summary", "px-space-sm py-1 rounded bg-surface-container-highest hover:bg-surface-variant text-on-surface font-body-sm text-body-sm flex items-center gap-1 transition-colors");
      summary.addEventListener("click", () => withButton(summary, async () => {
        const result = await api.runAnalysis({ paper_id: paper.id, max_papers: 1 });
        if (!result || Number(result.analyses_completed) < 1) {
          throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "Analysis did not complete.");
        }
        setGlobalStatus("Analysis completed.", "success");
        emitEvent("papers:changed");
      }));
      actionWrap.appendChild(summary);

      const planner = textButton("calendar_add_on", "Add to Planner", "px-space-sm py-1 rounded bg-surface-container-highest hover:bg-surface-variant text-on-surface font-body-sm text-body-sm flex items-center gap-1 transition-colors");
      planner.disabled = true;
      planner.title = "Open a paper and use Reading Planner to schedule it.";
      actionWrap.appendChild(planner);

      const save = textButton("bookmark_add", "Save to Library", "px-space-md py-1 rounded bg-secondary/15 hover:bg-secondary/25 text-secondary font-body-sm text-body-sm font-medium flex items-center gap-1 transition-colors");
      save.addEventListener("click", () => withButton(save, async () => {
        const result = await api.setPaperFavorite(paper.id, true);
        if (!result || result.success !== true) throw new Error("Paper could not be saved.");
        setGlobalStatus("Paper saved to library.", "success");
        emitEvent("papers:changed");
      }));
      actionWrap.appendChild(save);

      footer.appendChild(categoryWrap);
      footer.appendChild(actionWrap);
      article.appendChild(footer);
      list.appendChild(article);
    });
    setText("recent-papers-count", `Showing ${Math.min(3, papers.length)} of ${papers.length} recent papers`);
  }

  async function loadPapers() {
    const list = byId("recent-papers-list");
    setLoading(list, "Loading recent papers...");
    try {
      const papers = await api.listPapers({});
      if (!Array.isArray(papers)) throw new Error("Invalid papers response.");
      renderPapers(papers);
      return true;
    } catch (error) {
      sectionError(list, `Unable to load recent papers: ${errorText(error)}`, loadPapers);
      setText("recent-papers-count", "Recent papers unavailable");
      setGlobalStatus(`Papers unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  function renderLogs(logs) {
    const list = byId("agent-trace-list");
    if (!list) return;
    if (!Array.isArray(logs) || logs.length === 0) {
      sectionEmpty(list, "No agent activity reported.");
      return;
    }
    clear(list);
    list.appendChild(make("div", "absolute left-2.5 top-2 bottom-2 w-0.5 bg-surface-variant"));
    logs.slice(0, 4).forEach((log) => {
      const row = make("div", "flex items-start gap-space-sm relative z-10");
      const dot = make("div", "w-5 h-5 rounded-full bg-secondary/20 flex items-center justify-center flex-shrink-0 mt-0.5");
      dot.appendChild(make("div", "w-2 h-2 rounded-full bg-secondary"));
      row.appendChild(dot);
      const body = make("div", "flex flex-col min-w-0");
      body.appendChild(make("span", "font-body-sm text-body-sm text-on-surface leading-tight", log.message || "Agent event"));
      body.appendChild(make("span", "font-label-sm text-label-sm text-outline", `${formatDate(log.created_at)} • ${log.status || "unknown"}${log.tool_name ? ` • ${log.tool_name}` : ""}`));
      row.appendChild(body);
      list.appendChild(row);
    });
  }

  async function loadAgent() {
    try {
      const data = await api.getAgentStatus();
      if (!data || typeof data !== "object") throw new Error("Invalid agent status response.");
      const status = data.status || "IDLE";
      setText("agent-status-text", `Agent Status: ${status}`);
      setText("agent-current-step", data.current_step || "Ready");
      const metrics = data.metrics || {};
      setText("agent-metric-1-label", "Papers Saved");
      setText("agent-metric-1-value", formatNumber(metrics.papers_saved));
      setText("agent-metric-2-label", "Analyses");
      setText("agent-metric-2-value", formatNumber(metrics.analyses_completed));
      renderLogs(data.logs);
      return true;
    } catch (error) {
      setText("agent-status-text", "Agent Status: Unavailable");
      setText("agent-current-step", "Status unavailable.");
      setText("agent-metric-1-value", "—");
      setText("agent-metric-2-value", "—");
      sectionError(byId("agent-trace-list"), `Unable to load agent status: ${errorText(error)}`, loadAgent);
      setGlobalStatus(`Agent status unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  function renderPlans(plans) {
    const list = byId("reading-queue-list");
    if (list) {
      const pending = (Array.isArray(plans) ? plans : []).filter((plan) => plan.plan_status !== "completed").slice(0, 3);
      if (pending.length === 0) {
        sectionEmpty(list, "No pending reading tasks.");
      } else {
        clear(list);
        pending.forEach((plan) => {
          const task = make("div", "p-space-sm rounded-lg bg-surface-container-low hover:bg-surface-container-high transition-colors flex flex-col gap-1");
          const top = make("div", "flex items-start justify-between gap-space-xs");
          top.appendChild(make("span", "font-body-sm text-body-sm font-medium text-on-surface leading-snug", plan.title || "Untitled reading task"));
          const priority = String(plan.priority || "medium").toLowerCase();
          const priorityClass = priority === "high"
            ? "font-label-sm text-label-sm text-error bg-error/10 px-1.5 py-0.2 rounded font-medium flex-shrink-0"
            : "font-label-sm text-label-sm text-outline bg-surface-container px-1.5 py-0.2 rounded flex-shrink-0";
          top.appendChild(make("span", priorityClass, priority.charAt(0).toUpperCase() + priority.slice(1)));
          task.appendChild(top);
          const meta = make("div", "flex items-center gap-space-xs text-outline font-label-sm text-label-sm");
          meta.appendChild(make("span", "material-symbols-outlined text-[14px]", "schedule"));
          meta.appendChild(make("span", "", `Est. ${plan.estimated_minutes || 30} min`));
          meta.appendChild(make("span", "", "•"));
          meta.appendChild(make("span", "text-on-surface-variant", `Due ${formatDate(plan.scheduled_date)}`));
          task.appendChild(meta);
          list.appendChild(task);
        });
      }
    }

    const completedList = byId("completed-tasks-list");
    if (completedList) {
      const completed = (Array.isArray(plans) ? plans : []).filter((plan) => plan.plan_status === "completed").slice(0, 3);
      if (completed.length === 0) {
        sectionEmpty(completedList, "No completed tasks reported.");
      } else {
        clear(completedList);
        completed.forEach((plan) => {
          const row = make("div", "flex items-start gap-space-sm p-space-sm rounded-lg bg-surface-container-low");
          const icon = make("div", "p-1 rounded bg-secondary/10 text-secondary flex items-center justify-center flex-shrink-0 mt-0.5");
          icon.appendChild(make("span", "material-symbols-outlined text-[16px]", "check"));
          row.appendChild(icon);
          const body = make("div", "flex flex-col min-w-0");
          body.appendChild(make("span", "font-body-sm text-body-sm font-medium text-on-surface", plan.title || "Completed task"));
          body.appendChild(make("span", "font-label-sm text-label-sm text-outline", `Completed ${formatDate(plan.completed_at || plan.created_at)} • ${plan.estimated_minutes || 30} min`));
          row.appendChild(body);
          completedList.appendChild(row);
        });
      }
      setText("completed-tasks-count", `${(Array.isArray(plans) ? plans : []).filter((plan) => plan.plan_status === "completed").length} Finished`);
    }
    setText("reading-queue-count", `${(Array.isArray(plans) ? plans : []).filter((plan) => plan.plan_status !== "completed").length} Pending`);
  }

  async function loadPlans() {
    const list = byId("reading-queue-list");
    setLoading(list, "Loading reading tasks...");
    try {
      const plans = await api.listReadingPlans();
      if (!Array.isArray(plans)) throw new Error("Invalid reading plans response.");
      renderPlans(plans);
      return true;
    } catch (error) {
      sectionError(list, `Unable to load reading tasks: ${errorText(error)}`, loadPlans);
      sectionError(byId("completed-tasks-list"), "Completed tasks unavailable.", loadPlans);
      setText("reading-queue-count", "Unavailable");
      setText("completed-tasks-count", "Unavailable");
      setGlobalStatus(`Reading tasks unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  async function loadBriefs() {
    try {
      const briefs = await api.listWeeklyBriefs();
      if (!Array.isArray(briefs)) throw new Error("Invalid weekly briefs response.");
      const latest = briefs[0];
      if (!latest) {
        setText("weekly-brief-period", "No briefs");
        setText("weekly-brief-teaser", "No weekly brief has been generated yet.");
        setText("weekly-brief-completeness-label", "No brief data");
        const bar = byId("weekly-brief-bar");
        if (bar) bar.style.width = "0%";
      } else {
        setText("weekly-brief-period", `${formatDate(latest.week_start)} - ${formatDate(latest.week_end)}`);
        setText("weekly-brief-teaser", truncate(latest.content, 260));
        setText("weekly-brief-completeness-label", `${formatNumber(latest.papers_analyzed)} papers analyzed`);
        const bar = byId("weekly-brief-bar");
        if (bar) bar.style.width = "100%";
      }
      return true;
    } catch (error) {
      setText("weekly-brief-period", "Unavailable");
      setText("weekly-brief-teaser", `Unable to load weekly brief: ${errorText(error)}`);
      setText("weekly-brief-completeness-label", "Unavailable");
      setGlobalStatus(`Weekly brief unavailable: ${errorText(error)}`, "error");
      return false;
    }
  }

  async function handleRunScan() {
    if (state.scanRunning || !api) return;
    const topicInput = byId("dashboard-topic-input");
    const rawTopic = topicInput && typeof topicInput.value === "string" ? topicInput.value : "";
    const topic = rawTopic.trim();
    if (!topic) {
      setGlobalStatus("Enter a research topic before running a scan.", "error");
      return;
    }
    if (topic.length > 200) {
      setGlobalStatus("Research topic must be 200 characters or fewer.", "error");
      return;
    }
    state.scanRunning = true;
    const button = byId("run-scan-btn");
    setButtonLoading(button, true, "Running...");
    setGlobalStatus("Running research scan...", "info");
    try {
      const result = await api.runDiscovery({ topic, max_papers: 5 });
      if (!result || result.status !== "COMPLETED") {
        const detail = result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "No completion status returned.";
        throw new Error(`Scan did not complete: ${detail}`);
      }
      setGlobalStatus(`Scan complete: ${formatNumber(result.papers_saved)} papers saved.`, "success");
      emitEvent("papers:changed");
      await initDashboardData();
    } catch (error) {
      setGlobalStatus(`Scan failed: ${errorText(error)}`, "error");
    } finally {
      state.scanRunning = false;
      setButtonLoading(button, false);
    }
  }

  function markUnsupportedControls() {
    disableControl("configure-pipelines-btn", "Pipeline configuration is not available in this build.");
    disableControl("add-topic-btn", "Topic management is not available in this build.");
    disableControl("load-more-btn", "Pagination is not available in this build.");
    disableControl("export-bibtex-btn", "BibTeX export is not available in this build.");
    disableControl("add-reading-task-btn", "Open a paper and use Reading Planner to schedule it.");

    const filterBar = byId("dashboard-filter-bar");
    if (filterBar && filterBar.querySelectorAll) {
      filterBar.querySelectorAll("button, select").forEach((control) => {
        control.disabled = true;
        control.title = "Filtering is not available in this build.";
      });
    }
    const viewToggle = byId("dashboard-view-toggle");
    if (viewToggle && viewToggle.querySelectorAll) {
      viewToggle.querySelectorAll("button").forEach((control) => {
        control.disabled = true;
        control.title = "View switching is not available in this build.";
      });
    }

    const topics = byId("active-topics-list");
    if (topics) sectionEmpty(topics, "No monitored topic data is exposed by the API.");
    setText("dashboard-topic-summary", "topic data unavailable");

    const briefButton = byId("view-full-brief-btn");
    if (briefButton) {
      briefButton.addEventListener("click", () => {
        window.location.href = "/weekly_brief.html";
      });
    }
  }

  async function initDashboardData() {
    if (!api) {
      setGlobalStatus("API client unavailable.", "error");
      return;
    }
    if (state.loading) return;
    state.loading = true;
    setGlobalStatus("Loading dashboard data...", "info");
    const retry = byId("dashboard-retry-btn");
    if (retry) retry.hidden = true;

    const results = await Promise.allSettled([loadStats(), loadPapers(), loadAgent(), loadPlans(), loadBriefs()]);
    state.loading = false;
    const failures = results.filter((result) => result.status === "rejected" || result.value === false).length;
    if (failures > 0) {
      setGlobalStatus(`${failures} dashboard section(s) could not be loaded.`, "error");
    } else {
      setGlobalStatus("Dashboard data loaded.", "success");
    }
  }

  const retryButton = byId("dashboard-retry-btn");
  if (retryButton) retryButton.addEventListener("click", initDashboardData);
  const runScanButton = byId("run-scan-btn");
  if (runScanButton) runScanButton.addEventListener("click", handleRunScan);
  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    initDashboardData();
  };
  onEvent("papers:changed", reloadFromEvent);
  onEvent("plans:changed", reloadFromEvent);
  onEvent("briefs:changed", reloadFromEvent);
  markUnsupportedControls();

  window.ScholarFlowDashboard = {
    init: initDashboardData,
    loadStats,
    loadPapers,
    loadAgent,
    loadPlans,
    loadBriefs,
    renderPapers,
    renderLogs,
    renderPlans,
    handleRunScan,
    setGlobalStatus,
    state,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initDashboardData);
  } else {
    initDashboardData();
  }
})();
