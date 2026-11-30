(function () {
  "use strict";

  window.initResearchLibrary = function () {};

  const api = window.ScholarFlowAPI;
  const state = { papers: [], status: "all", search: "", sort: "recent", requestId: 0, loading: false };
  const SELF = "research_library";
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
    if (!value) return "Date unavailable";
    const text = String(value);
    return text.length >= 10 ? text.slice(0, 10) : text;
  };
  const truncate = (value, limit) => {
    const text = value == null ? "" : String(value);
    return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
  };
  const errorText = (error) => (error && error.message ? error.message : "Request failed.");

  function setGlobalStatus(message) {
    setText("index-status", message);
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
      setGlobalStatus(`Action failed: ${errorText(error)}`);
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
    button.appendChild(make("span", "material-symbols-outlined text-[20px]", icon));
    return button;
  }

  function textButton(icon, label, className) {
    const button = make("button", className);
    button.type = "button";
    button.appendChild(make("span", "material-symbols-outlined text-[16px]", icon));
    button.appendChild(make("span", "", label));
    return button;
  }

  function apiFilters() {
    const status = ["unread", "reading", "analyzed"].includes(state.status) ? state.status : undefined;
    return { status, search: state.search || undefined };
  }

  function sortPapers(papers) {
    const copy = papers.slice();
    if (state.sort === "date") {
      copy.sort((a, b) => String(b.published_date || "").localeCompare(String(a.published_date || "")));
    } else if (state.sort === "relevance") {
      copy.sort((a, b) => (Number(b.relevance_score) || 0) - (Number(a.relevance_score) || 0));
    } else {
      copy.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    }
    return copy;
  }

  function visiblePapers() {
    let papers = state.papers;
    if (state.status === "favorites") papers = papers.filter((paper) => paper.is_favorite);
    return sortPapers(papers);
  }

  function statusChip(status) {
    const value = status || "unread";
    if (value === "unread") {
      return make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-outline bg-surface-container font-label-sm text-label-sm", "Unread");
    }
    if (value === "analyzed") {
      return make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-secondary bg-secondary/15 font-label-sm text-label-sm font-medium", "Analyzed");
    }
    if (value === "reading") {
      return make("span", "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-amber-300 bg-amber-400/10 font-label-sm text-label-sm", "Reading");
    }
    if (value === "archived") {
      return make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-outline bg-surface-container font-label-sm text-label-sm", "Archived");
    }
    if (value === "quarantined") {
      return make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-error bg-error/10 font-label-sm text-label-sm", "Quarantined");
    }
    return make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-outline bg-surface-container font-label-sm text-label-sm", "Unknown");
  }

  function renderCounts(papers) {
    const total = papers.length;
    const reading = papers.filter((paper) => paper.status === "reading").length;
    const unread = papers.filter((paper) => paper.status === "unread").length;
    const analyzed = papers.filter((paper) => paper.status === "analyzed").length;
    const favorites = papers.filter((paper) => paper.is_favorite).length;
    const readingPct = total ? Math.round((reading / total) * 100) : 0;

    setText("stat-loaded", formatNumber(total));
    setText("stat-loaded-badge", "Loaded");
    setText("stat-loaded-note", "Loaded via API (max 100)");
    setText("stat-reading", formatNumber(reading));
    setText("stat-reading-badge", `${readingPct}% of loaded`);
    setText("stat-reading-note", "In progress");
    setText("stat-unread", formatNumber(unread));
    setText("stat-unread-badge", `${formatNumber(unread)} in queue`);
    setText("stat-unread-note", "In research queue");
    setText("stat-favorites", formatNumber(favorites));
    setText("stat-favorites-badge", "Starred");
    setText("stat-favorites-note", "Starred papers");

    setText("filter-all-btn", `All Papers (${formatNumber(total)})`);
    setText("filter-unread-btn", `Unread (${formatNumber(unread)})`);
    setText("filter-reading-btn", `Reading (${formatNumber(reading)})`);
    setText("filter-favorites-btn", `Favorites (${formatNumber(favorites)})`);
    setText("filter-analyzed-count", `AI Analyzed (${formatNumber(analyzed)})`);
  }

  function renderReadingProgress(papers) {
    const total = papers.length;
    const analyzed = papers.filter((paper) => paper.status === "analyzed").length;
    const pct = total ? Math.round((analyzed / total) * 100) : 0;
    setText("reading-progress-fraction", `${formatNumber(analyzed)} / ${formatNumber(total)} analyzed (${pct}%)`);
    setText("reading-progress-percent", `${pct}%`);
    setText("reading-progress-note", "Based on loaded papers (max 100)");
    setText("weekly-goal-label", "Unavailable");
    const ring = byId("reading-progress-ring");
    if (ring) ring.setAttribute("stroke-dasharray", `${pct}, 100`);
    const goalBar = byId("weekly-goal-bar");
    if (goalBar) goalBar.style.width = "0%";
  }

  function renderRecentlyAdded(papers) {
    const list = byId("recently-added-list");
    if (!list) return;
    const recent = papers.slice().sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || ""))).slice(0, 3);
    if (recent.length === 0) {
      sectionEmpty(list, "No recently added papers.");
      return;
    }
    clear(list);
    recent.forEach((paper) => {
      const link = make("a", "p-space-sm rounded-lg hover:bg-surface-container transition-colors flex justify-between items-center group");
      link.href = `/paper_details.html?id=${encodeURIComponent(paper.id)}`;
      const body = make("div", "flex flex-col truncate pr-2");
      body.appendChild(make("span", "font-body-sm text-body-sm text-on-surface group-hover:text-primary transition-colors truncate", paper.title || "Untitled paper"));
      body.appendChild(make("span", "font-label-sm text-label-sm text-outline", paper.authors || "Authors unavailable"));
      link.appendChild(body);
      link.appendChild(make("span", "font-label-sm text-label-sm text-secondary shrink-0", formatDate(paper.created_at)));
      list.appendChild(link);
    });
  }

  function renderTags(papers) {
    const list = byId("quick-tags-list");
    if (!list) return;
    const counts = new Map();
    papers.forEach((paper) => {
      String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean).forEach((category) => {
        counts.set(category, (counts.get(category) || 0) + 1);
      });
    });
    clear(list);
    if (counts.size === 0) {
      sectionEmpty(list, "No categories available.");
      return;
    }
    [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).forEach(([category, count]) => {
      const button = make("button", "px-2.5 py-1 rounded bg-surface hover:bg-surface-container-high text-on-surface font-label-sm text-label-sm transition-colors", `#${category.replace(/\s+/g, "")} ${count}`);
      button.type = "button";
      button.disabled = true;
      button.title = "Tag filtering is not supported by the backend.";
      list.appendChild(button);
    });
  }

  function renderPapers(papers) {
    const list = byId("papers-list");
    if (!list) return;
    const empty = byId("empty-state");
    if (!Array.isArray(papers) || papers.length === 0) {
      clear(list);
      if (empty) empty.hidden = false;
      const hasFilter = state.status !== "all" || state.search;
      setText("empty-state-label", "Library State");
      setText("empty-state-title", hasFilter ? "No papers match this view" : "No papers in your library yet");
      setText("empty-state-text", hasFilter
        ? "Try a different search or status filter. Results are limited to the latest 100 papers returned by the API."
        : "Discover research papers and save them here to build your personal knowledge base.");
      setText("papers-count", "Showing 0 of 0 loaded papers (max 100)");
      return;
    }

    if (empty) empty.hidden = true;
    clear(list);
    setText("papers-count", `Showing ${papers.length} of ${state.papers.length} loaded papers (max 100)`);

    papers.forEach((paper) => {
      const article = make("article", "p-space-lg rounded-xl bg-surface-container-low hover:bg-surface-container transition-all shadow-sm flex flex-col gap-space-md");
      const top = make("div", "flex flex-wrap items-center justify-between gap-space-xs");
      const chips = make("div", "flex flex-wrap items-center gap-space-xs");
      chips.appendChild(statusChip(paper.status));
      if (paper.status === "analyzed") {
        const ai = make("span", "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-secondary bg-secondary/10 font-label-sm text-label-sm");
        ai.appendChild(make("span", "material-symbols-outlined text-[14px]", "neurology"));
        ai.appendChild(make("span", "", "AI Analyzed"));
        chips.appendChild(ai);
      }
      const score = paper.relevance_score === null || paper.relevance_score === undefined || paper.relevance_score === "" ? NaN : Number(paper.relevance_score);
      chips.appendChild(make(
        "span",
        "font-label-sm text-label-sm text-primary font-medium px-2 py-0.5 bg-primary/10 rounded",
        Number.isFinite(score) ? `${Math.round(score <= 1 ? score * 100 : score)}% Relevance` : "Relevance N/A"
      ));

      const actions = make("div", "flex items-center gap-space-xs");
      const star = iconButton(paper.is_favorite ? "star" : "star_border", paper.is_favorite ? "Remove favorite" : "Add favorite", paper.is_favorite ? "text-amber-400 hover:opacity-80 transition-opacity p-1" : "text-outline hover:text-amber-400 transition-colors p-1");
      if (paper.is_favorite) star.firstChild.className += " icon-filled";
      star.addEventListener("click", () => withButton(star, async () => {
        const next = !paper.is_favorite;
        const result = await api.setPaperFavorite(paper.id, next);
        if (!result || result.success !== true) throw new Error("Favorite update did not succeed.");
        paper.is_favorite = next;
        setGlobalStatus(next ? "Paper added to favorites." : "Paper removed from favorites.");
        renderCounts(state.papers);
        applyView();
        emitEvent("papers:changed");
      }));
      actions.appendChild(star);
      const options = iconButton("more_vert", "Quick options unavailable", "text-outline hover:text-on-surface transition-colors p-1");
      options.disabled = true;
      options.title = "Quick options are not supported by the backend.";
      actions.appendChild(options);
      top.appendChild(chips);
      top.appendChild(actions);
      article.appendChild(top);

      const titleWrap = make("div", "");
      const title = make("h2", "font-headline-sm text-headline-sm text-on-surface font-semibold hover:text-primary transition-colors cursor-pointer leading-snug", paper.title || "Untitled paper");
      title.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(paper.id)}`;
      });
      titleWrap.appendChild(title);
      const byline = make("div", "mt-1 flex flex-wrap items-center gap-x-2 text-on-surface-variant font-body-sm text-body-sm");
      byline.appendChild(make("span", "font-medium text-on-surface", paper.authors || "Authors unavailable"));
      byline.appendChild(make("span", "", "—"));
      byline.appendChild(make("span", "text-outline", paper.source || "Source unavailable"));
      titleWrap.appendChild(byline);
      const meta = make("div", "mt-1 flex items-center gap-space-sm font-label-sm text-label-sm text-outline");
      meta.appendChild(make("span", "", paper.published_date ? `Published ${formatDate(paper.published_date)}` : "Published date unavailable"));
      meta.appendChild(make("span", "", "•"));
      const category = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean)[0];
      meta.appendChild(make("span", "font-label-md text-label-md text-tertiary", category || "Category unavailable"));
      if (paper.arxiv_id) {
        meta.appendChild(make("span", "", "•"));
        meta.appendChild(make("span", "", `arXiv:${paper.arxiv_id}`));
      }
      titleWrap.appendChild(meta);
      article.appendChild(titleWrap);

      article.appendChild(make("p", "font-body-md text-body-md text-on-surface-variant line-clamp-2 leading-relaxed", truncate(paper.abstract, 280) || "Abstract unavailable."));

      const tags = make("div", "flex flex-wrap items-center gap-space-xs");
      const categories = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean);
      if (categories.length === 0) {
        tags.appendChild(make("span", "px-2 py-0.5 rounded bg-surface-container text-outline font-label-sm text-label-sm", "No categories"));
      } else {
        categories.slice(0, 4).forEach((tag) => {
          tags.appendChild(make("span", "px-2 py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm", `#${tag.replace(/\s+/g, "")}`));
        });
      }
      article.appendChild(tags);

      const actionBar = make("div", "pt-space-sm flex flex-wrap items-center justify-between gap-space-sm");
      const left = make("div", "flex items-center gap-space-sm");
      const open = textButton("visibility", "Open Paper", "inline-flex items-center gap-1.5 px-space-md py-1 rounded bg-primary-container text-on-primary-container hover:bg-primary transition-all font-body-sm text-body-sm font-medium shadow-sm");
      open.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(paper.id)}`;
      });
      left.appendChild(open);
      const analyze = textButton("auto_awesome", "AI Summary", "inline-flex items-center gap-1.5 px-space-md py-1 rounded bg-surface text-secondary hover:bg-surface-container-high transition-colors font-body-sm text-body-sm");
      analyze.addEventListener("click", () => withButton(analyze, async () => {
        const result = await api.runAnalysis({ paper_id: paper.id, max_papers: 1 });
        if (!result || Number(result.analyses_completed) < 1) {
          throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "Analysis did not complete.");
        }
        paper.status = "analyzed";
        setGlobalStatus("Analysis completed.");
        renderCounts(state.papers);
        applyView();
        emitEvent("papers:changed");
      }));
      left.appendChild(analyze);
      const planner = textButton("calendar_today", "Add to Planner", "inline-flex items-center gap-1.5 px-space-sm py-1 rounded bg-surface text-on-surface-variant hover:text-on-surface hover:bg-surface-container-high transition-colors font-body-sm text-body-sm");
      planner.disabled = true;
      planner.title = "Use Reading Planner from the paper details screen.";
      left.appendChild(planner);

      const remove = iconButton("delete", "Remove from library unavailable", "text-outline hover:text-error transition-colors p-1");
      remove.disabled = true;
      remove.title = "Paper removal is not supported by the backend.";
      actionBar.appendChild(left);
      actionBar.appendChild(remove);
      article.appendChild(actionBar);
      list.appendChild(article);
    });
  }

  function applyView() {
    const papers = visiblePapers();
    renderPapers(papers);
  }

  async function loadPapers() {
    const requestId = ++state.requestId;
    state.loading = true;
    setLoading(byId("papers-list"), "Loading papers...");
    setGlobalStatus("Loading papers...");
    try {
      const filters = apiFilters();
      const papers = await api.listPapers(filters);
      if (requestId !== state.requestId) return false;
      if (!Array.isArray(papers)) throw new Error("Invalid papers response.");
      state.papers = papers;
      renderCounts(papers);
      renderReadingProgress(papers);
      renderRecentlyAdded(papers);
      renderTags(papers);
      applyView();
      setGlobalStatus("Library synchronized.");
      return true;
    } catch (error) {
      if (requestId !== state.requestId) return false;
      sectionError(byId("papers-list"), `Unable to load papers: ${errorText(error)}`, loadPapers);
      setText("stat-loaded", "—");
      setText("stat-reading", "—");
      setText("stat-unread", "—");
      setText("stat-favorites", "—");
      setText("papers-count", "Papers unavailable");
      setGlobalStatus(`Papers unavailable: ${errorText(error)}`);
      return false;
    } finally {
      if (requestId === state.requestId) state.loading = false;
    }
  }

  function markUnsupported() {
    disableControl("import-paper-btn", "Paper import is not supported by the backend.");
    disableControl("export-library-btn", "Library export is not supported by the backend.");
    disableControl("load-more-btn", "Pagination is not supported by the backend.");
    disableControl("bulk-export-btn", "Bulk export is not supported by the backend.");
    disableControl("grid-view-btn", "Grid view is not available in this build.");
    disableControl("drawer-open-pdf-btn", "Open a paper from the list to view details.");
    disableControl("drawer-annotate-btn", "Annotation is not supported by the backend.");
    setText("search-mode-label", "Local API Search");
    setText("drawer-preview-badge", "Unavailable");
    sectionEmpty(byId("insights-content"), "Research insights are not exposed by the backend.");
    sectionEmpty(byId("drawer-content"), "Paper details are available on the Paper Details screen. Open a paper from the list.");
    setText("weekly-goal-label", "Unavailable");
  }

  async function initResearchLibraryData() {
    if (!api) {
      setGlobalStatus("API client unavailable.");
      return;
    }
    if (state.loading) return;
    const ok = await loadPapers();
    if (!ok) setGlobalStatus("Library could not be loaded.");
  }

  const search = byId("library-search");
  let searchTimer = null;
  if (search) {
    search.addEventListener("input", (event) => {
      state.search = event.target.value.trim();
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(loadPapers, 250);
    });
  }

  const filters = [
    ["filter-all-btn", "all"],
    ["filter-unread-btn", "unread"],
    ["filter-reading-btn", "reading"],
    ["filter-favorites-btn", "favorites"],
    ["filter-analyzed-btn", "analyzed"],
  ];
  filters.forEach(([id, status]) => {
    const button = byId(id);
    if (button) button.addEventListener("click", () => {
      state.status = status;
      loadPapers();
    });
  });

  const sort = byId("library-sort");
  if (sort) sort.addEventListener("change", (event) => {
    state.sort = event.target.value;
    applyView();
  });

  const emptyExplore = byId("empty-explore-btn");
  if (emptyExplore) emptyExplore.addEventListener("click", () => {
    window.location.href = "/literature_watch.html";
  });

  markUnsupported();

  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    loadPapers();
  };
  onEvent("papers:changed", reloadFromEvent);

  window.ScholarFlowResearchLibrary = {
    init: initResearchLibraryData,
    loadPapers,
    applyView,
    renderPapers,
    renderCounts,
    state,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initResearchLibraryData);
  } else {
    initResearchLibraryData();
  }
})();
