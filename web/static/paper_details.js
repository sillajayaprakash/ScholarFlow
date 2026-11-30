(function () {
  "use strict";

  window.initPaperDetails = function () {};

  const api = window.ScholarFlowAPI;
  const state = { paper: null, loading: false, analyzing: false, favoriting: false, markingRead: false };
  const USER_PAPER_STATUSES = ["unread", "reading", "analyzed", "archived"];
  const PAPER_STATUS_LABELS = {
    unread: "Unread",
    reading: "Reading",
    analyzed: "Analyzed",
    archived: "Archived",
    quarantined: "Quarantined",
  };
  const SELF = "paper_details";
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
  const formatDate = (value) => {
    if (!value) return "Date unavailable";
    const text = String(value);
    return text.length >= 10 ? text.slice(0, 10) : text;
  };
  const errorText = (error) => (error && error.message ? error.message : "Request failed.");
  const isMissing = (value) => value === null || value === undefined || value === "";

  function safeUrl(value) {
    if (!value) return null;
    try {
      const url = new URL(String(value), window.location.origin);
      return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
    } catch {
      return null;
    }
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

  function disableControl(id, reason) {
    const control = byId(id);
    if (!control) return;
    control.disabled = true;
    control.title = reason;
    control.setAttribute("aria-disabled", "true");
  }

  function paperIdFromLocation() {
    const params = new URLSearchParams(window.location.search);
    const value = params.get("id");
    return value && /^[1-9]\d*$/.test(value) ? value : null;
  }

  function renderFavorite() {
    const paper = state.paper;
    const favorite = !!(paper && paper.is_favorite);
    setText("favorite-text", favorite ? "Favorited" : "Favorite");
    setText("favorite-icon", favorite ? "bookmark" : "bookmark_border");
    const button = byId("favorite-btn");
    if (button) button.title = favorite ? "Remove favorite" : "Add favorite";
  }

  function isPaperRead(paper) {
    if (!paper) return false;
    return paper.status !== undefined && paper.status !== null && paper.status !== "unread";
  }

  function renderStatusControl() {
    const select = byId("paper-status-select");
    if (!select) return;
    const paper = state.paper;
    const current = paper && typeof paper.status === "string" && paper.status ? paper.status : "unread";
    const isProtected = current === "quarantined";
    clear(select);
    const statuses = USER_PAPER_STATUSES.slice();
    if (!statuses.includes(current)) statuses.push(current);
    statuses.forEach((status) => {
      const label = PAPER_STATUS_LABELS[status] || status;
      const option = make("option", "", status === "quarantined" ? `${label} (protected)` : label);
      option.value = status;
      if (status === "quarantined") option.disabled = true;
      select.appendChild(option);
    });
    select.value = current;
    select.disabled = isProtected || state.markingRead;
    select.title = isProtected
      ? "Quarantined papers are protected system state."
      : "Update paper status";
    select.setAttribute("data-status", current);
  }

  function renderReadStatus() {
    const paper = state.paper;
    const read = isPaperRead(paper);
    setText("markReadText", read ? "Mark as Unread" : "Mark as Read");
    setText("markReadIcon", read ? "check_circle" : "radio_button_unchecked");
    const button = byId("markReadBtn");
    const isProtected = !!(paper && paper.status === "quarantined");
    if (button) {
      button.title = isProtected
        ? "Quarantined papers are protected system state."
        : (read ? "Mark as unread" : "Mark as read");
      button.disabled = isProtected || state.markingRead;
    }
    renderStatusControl();
  }

  function renderOpenOriginal() {
    const paper = state.paper;
    const pdf = safeUrl(paper && paper.pdf_url);
    const source = safeUrl(paper && paper.paper_url);
    const url = pdf || source;
    const button = byId("open-original-btn");
    if (!button) return;
    if (url) {
      button.disabled = false;
      button.title = pdf ? "Open PDF" : "Open source page";
      button.onclick = () => window.open(url, "_blank", "noopener,noreferrer");
    } else {
      button.disabled = true;
      button.title = "No PDF or source URL available.";
      button.onclick = null;
    }
  }

  function renderMeta(paper) {
    const chips = byId("paper-meta-chips");
    if (chips) {
      clear(chips);
      const source = paper.source || (paper.arxiv_id ? `arXiv:${paper.arxiv_id}` : "Source unavailable");
      chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container-high text-primary font-medium", source));
      chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container text-on-surface-variant flex items-center gap-1", formatDate(paper.published_date)));
      const score = isMissing(paper.relevance_score) ? NaN : Number(paper.relevance_score);
      if (Number.isFinite(score)) {
        chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-secondary/15 text-secondary flex items-center gap-1 font-medium", `${Math.round(score <= 1 ? score * 100 : score)}% Relevance`));
      } else {
        chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container text-outline", "Relevance unavailable"));
      }
      const category = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean)[0];
      if (category) chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-tertiary-container/20 text-tertiary", category));
    }

    setText("paper-title", paper.title || "Untitled paper");
    const authors = byId("paper-authors");
    if (authors) {
      clear(authors);
      authors.appendChild(make("span", "font-medium text-on-surface", paper.authors || "Authors unavailable"));
    }
    const tags = byId("paper-tags");
    if (tags) {
      clear(tags);
      const categories = String(paper.categories || "").split(",").map((item) => item.trim()).filter(Boolean);
      if (categories.length === 0) {
        tags.appendChild(make("span", "font-label-sm text-label-sm text-outline px-1.5 py-0.5 rounded bg-surface-container", "No categories"));
      } else {
        categories.forEach((category) => {
          tags.appendChild(make("span", "font-label-sm text-label-sm text-outline px-1.5 py-0.5 rounded bg-surface-container", `#${category.replace(/\s+/g, "")}`));
        });
      }
    }
    setText("breadcrumb-id", paper.arxiv_id ? `arXiv:${paper.arxiv_id}` : `Paper #${paper.id}`);
  }

  function renderAnalysis(paper) {
    const analysis = paper.analysis;
    const content = byId("analysis-content");
    const findings = byId("findings-content");
    const limitations = byId("limitations-content");
    const methodology = byId("methodology-content");
    const inspectorStatus = byId("inspector-status-text");
    const statusBlock = byId("analysisStatusBlock");

    if (!analysis) {
      sectionEmpty(content, "No AI analysis is available for this paper yet.");
      sectionEmpty(findings, "No analyzed findings available.");
      sectionEmpty(limitations, "No analyzed limitations available.");
      sectionEmpty(methodology, "No analyzed methodology available.");
      setText("inspector-status-text", "Not analyzed");
      if (statusBlock) {
        clear(statusBlock);
        statusBlock.appendChild(make("div", "font-body-sm text-body-sm text-outline", "Run Analyze to generate a backend analysis."));
      }
      return;
    }

    clear(content);
    const blocks = [
      ["Summary", analysis.summary],
      ["Research Problem", analysis.research_problem],
      ["Methodology", analysis.methodology],
      ["Key Findings", analysis.key_findings],
      ["Limitations", analysis.limitations],
      ["Contributions", analysis.contributions],
      ["Relevance Explanation", analysis.relevance_explanation],
    ];
    blocks.forEach(([label, value]) => {
      if (isMissing(value)) return;
      const block = make("div", "mb-space-md");
      block.appendChild(make("div", "font-label-sm text-label-sm uppercase tracking-wider text-outline mb-1 font-semibold", label));
      block.appendChild(make("p", "font-body-md text-body-md text-on-surface-variant leading-relaxed", String(value)));
      content.appendChild(block);
    });
    if (!content.children.length) sectionEmpty(content, "Analysis record has no readable fields.");

    sectionEmpty(findings, analysis.key_findings || "No analyzed findings available.");
    sectionEmpty(limitations, analysis.limitations || "No analyzed limitations available.");
    sectionEmpty(methodology, analysis.methodology || "No analyzed methodology available.");
    setText("inspector-status-text", "Analyzed");
    if (statusBlock) {
      clear(statusBlock);
      statusBlock.appendChild(make("div", "font-body-sm text-body-sm text-outline", `Model: ${analysis.model_name || "unknown"}`));
      statusBlock.appendChild(make("div", "font-body-sm text-body-sm text-outline", `Analyzed: ${formatDate(analysis.created_at)}`));
    }
  }

  function renderPaper(paper) {
    state.paper = paper;
    renderMeta(paper);
    renderFavorite();
    renderReadStatus();
    renderOpenOriginal();
    renderAnalysis(paper);
  }

  function showInvalidId() {
    state.paper = null;
    setText("paper-title", "Invalid paper ID");
    setText("breadcrumb-id", "Invalid ID");
    setText("paper-authors", "A positive integer paper ID is required.");
    const chips = byId("paper-meta-chips");
    if (chips) {
      clear(chips);
      chips.appendChild(make("span", "font-label-sm text-label-sm px-2 py-0.5 rounded bg-error/10 text-error", "Invalid paper ID"));
    }
    sectionError(byId("analysis-content"), "Invalid paper ID. Open a paper from Research Library.", null);
    setText("inspector-status-text", "Unavailable");
    disableControl("open-original-btn", "Invalid paper ID.");
    disableControl("favorite-btn", "Invalid paper ID.");
    disableControl("analyze-btn", "Invalid paper ID.");
    disableControl("markReadBtn", "Invalid paper ID.");
    disableControl("paper-status-select", "Invalid paper ID.");
  }

  function showNotFound() {
    state.paper = null;
    setText("paper-title", "Paper not found");
    setText("breadcrumb-id", "Not found");
    setText("paper-authors", "The requested paper does not exist in the local library.");
    const chips = byId("paper-meta-chips");
    if (chips) clear(chips);
    const tags = byId("paper-tags");
    if (tags) clear(tags);
    sectionError(byId("analysis-content"), "Paper not found. Return to Research Library and open another paper.", null);
    setText("inspector-status-text", "Unavailable");
    disableControl("open-original-btn", "Paper not found.");
    disableControl("favorite-btn", "Paper not found.");
    disableControl("analyze-btn", "Paper not found.");
    disableControl("markReadBtn", "Paper not found.");
    disableControl("paper-status-select", "Paper not found.");
  }

  function showLoadError(error) {
    state.paper = null;
    setText("paper-title", "Unable to load paper");
    setText("breadcrumb-id", "Error");
    setText("paper-authors", "The paper request failed.");
    const chips = byId("paper-meta-chips");
    if (chips) clear(chips);
    const tags = byId("paper-tags");
    if (tags) clear(tags);
    sectionError(byId("analysis-content"), `Unable to load paper: ${errorText(error)}`, loadPaper);
    setText("inspector-status-text", "Error");
    disableControl("open-original-btn", "Paper unavailable.");
    disableControl("favorite-btn", "Paper unavailable.");
    disableControl("analyze-btn", "Paper unavailable.");
    disableControl("markReadBtn", "Paper unavailable.");
    disableControl("paper-status-select", "Paper unavailable.");
  }

  async function loadPaper() {
    const id = paperIdFromLocation();
    if (!id) {
      showInvalidId();
      return;
    }
    if (!api) {
      showLoadError(new Error("API client unavailable."));
      return;
    }
    state.loading = true;
    setText("paper-title", "Loading paper...");
    setText("breadcrumb-id", id);
    setLoading(byId("analysis-content"), "Loading paper...");
    setText("inspector-status-text", "Loading");
    const analyzeButton = byId("analyze-btn");
    const favoriteButton = byId("favorite-btn");
    const openButton = byId("open-original-btn");
    setButtonLoading(analyzeButton, true);
    setButtonLoading(favoriteButton, true);
    setButtonLoading(openButton, true);
    try {
      const paper = await api.getPaper(id);
      if (!paper || isMissing(paper.id)) {
        showNotFound();
        return;
      }
      renderPaper(paper);
    } catch (error) {
      if (error && error.status === 404) showNotFound();
      else showLoadError(error);
    } finally {
      state.loading = false;
      if (state.paper) {
        setButtonLoading(analyzeButton, false);
        setButtonLoading(favoriteButton, false);
      }
    }
  }

  async function handleAnalyze() {
    if (!state.paper || state.analyzing) return;
    state.analyzing = true;
    const button = byId("analyze-btn");
    setButtonLoading(button, true);
    setText("inspector-status-text", "Analyzing...");
    setLoading(byId("analysis-content"), "Running backend analysis...");
    try {
      const result = await api.runAnalysis({ paper_id: state.paper.id, max_papers: 1 });
      if (!result || Number(result.analyses_completed) < 1) {
        throw new Error(result && Array.isArray(result.errors) && result.errors.length ? result.errors.join(", ") : "Analysis did not complete.");
      }
      const updated = await api.getPaper(state.paper.id);
      if (!updated || !updated.analysis) throw new Error("Analysis did not persist.");
      renderPaper(updated);
      setText("inspector-status-text", "Analyzed");
      emitEvent("papers:changed");
    } catch (error) {
      setText("inspector-status-text", "Analysis failed");
      sectionError(byId("analysis-content"), `Analysis failed: ${errorText(error)}`, handleAnalyze);
    } finally {
      state.analyzing = false;
      if (state.paper) setButtonLoading(button, false);
    }
  }

  async function handleFavorite() {
    if (!state.paper || state.favoriting) return;
    state.favoriting = true;
    const button = byId("favorite-btn");
    setButtonLoading(button, true);
    try {
      const next = !state.paper.is_favorite;
      const result = await api.setPaperFavorite(state.paper.id, next);
      if (!result || result.success !== true) throw new Error("Favorite update did not succeed.");
      state.paper.is_favorite = next;
      renderFavorite();
      setText("inspector-status-text", next ? "Favorited" : "Favorite removed");
      emitEvent("papers:changed");
    } catch (error) {
      setText("inspector-status-text", "Favorite failed");
      sectionError(byId("analysis-content"), `Favorite update failed: ${errorText(error)}`, handleFavorite);
    } finally {
      state.favoriting = false;
      if (state.paper) setButtonLoading(button, false);
    }
  }

  async function handleMarkRead() {
    if (!state.paper || state.markingRead) return;
    if (state.paper.status === "quarantined") {
      setText("inspector-status-text", "Quarantined paper is protected");
      return;
    }
    state.markingRead = true;
    const button = byId("markReadBtn");
    setButtonLoading(button, true);
    const nextStatus = isPaperRead(state.paper) ? "unread" : "reading";
    try {
      const result = await api.updatePaperStatus(state.paper.id, nextStatus);
      if (!result || result.success !== true) throw new Error("Status update did not succeed.");
      state.paper.status = result.status || nextStatus;
      renderReadStatus();
      setText("inspector-status-text", nextStatus === "unread" ? "Marked unread" : "Marked read");
      emitEvent("papers:changed");
    } catch (error) {
      setText("inspector-status-text", "Status update failed");
      sectionError(byId("analysis-content"), `Status update failed: ${errorText(error)}`, handleMarkRead);
    } finally {
      state.markingRead = false;
      if (state.paper) {
        setButtonLoading(button, false);
        renderReadStatus();
      }
    }
  }

  async function handleStatusChange(nextStatus) {
    if (!state.paper || state.markingRead) return { ok: false };
    if (!USER_PAPER_STATUSES.includes(nextStatus)) {
      setText("inspector-status-text", "Invalid status");
      return { ok: false };
    }
    if (state.paper.status === "quarantined") {
      setText("inspector-status-text", "Quarantined paper is protected");
      return { ok: false };
    }
    if (state.paper.status === nextStatus) return { ok: true };
    state.markingRead = true;
    const select = byId("paper-status-select");
    const button = byId("markReadBtn");
    setButtonLoading(select, true);
    setButtonLoading(button, true);
    try {
      const result = await api.updatePaperStatus(state.paper.id, nextStatus);
      if (!result || result.success !== true) throw new Error("Status update did not succeed.");
      state.paper.status = result.status || nextStatus;
      renderReadStatus();
      setText("inspector-status-text", `Status: ${PAPER_STATUS_LABELS[state.paper.status] || state.paper.status}`);
      emitEvent("papers:changed");
      return { ok: true };
    } catch (error) {
      setText("inspector-status-text", "Status update failed");
      sectionError(byId("analysis-content"), `Status update failed: ${errorText(error)}`, () => handleStatusChange(nextStatus));
      return { ok: false };
    } finally {
      state.markingRead = false;
      if (state.paper) {
        setButtonLoading(select, false);
        setButtonLoading(button, false);
        renderReadStatus();
      }
    }
  }

  function markUnsupported() {
    [
      "plan-reading-btn",
      "cite-btn",
      "btnStateCompleted",
      "btnStateRunning",
      "btnStateError",
    ].forEach((id) => disableControl(id, "This action is not supported by the backend."));

    const notes = byId("notes-content");
    if (notes) sectionEmpty(notes, "Personal notes are not supported by the backend.");
    const reading = byId("reading-progress-content");
    if (reading) sectionEmpty(reading, "Section reading progress is not supported by the backend.");
    const planner = byId("planner-content");
    if (planner) sectionEmpty(planner, "Reading planner scheduling is not available from this screen.");
    const bibtex = byId("bibtex-content");
    if (bibtex) sectionEmpty(bibtex, "BibTeX export is not supported by the backend.");
    const bibtexActions = byId("bibtex-actions");
    if (bibtexActions) sectionEmpty(bibtexActions, "Citation export is unavailable.");
    const inspectorDemo = byId("inspector-demo");
    if (inspectorDemo) sectionEmpty(inspectorDemo, "Preview controls are disabled.");
    const connections = byId("connections-content");
    if (connections) sectionEmpty(connections, "Citation graph connections are not exposed by the backend.");

    const notesArea = byId("researchNotesArea");
    if (notesArea) {
      notesArea.disabled = true;
      notesArea.value = "";
      notesArea.placeholder = "Notes are unavailable.";
    }
    document.querySelectorAll("input[type=checkbox]").forEach((box) => {
      box.disabled = true;
    });
  }

  const analyzeButton = byId("analyze-btn");
  if (analyzeButton) analyzeButton.addEventListener("click", handleAnalyze);
  const favoriteButton = byId("favorite-btn");
  if (favoriteButton) favoriteButton.addEventListener("click", handleFavorite);
  const markReadButton = byId("markReadBtn");
  if (markReadButton) markReadButton.addEventListener("click", handleMarkRead);
  const statusSelect = byId("paper-status-select");
  if (statusSelect) statusSelect.addEventListener("change", (event) => handleStatusChange(event && event.target ? event.target.value : statusSelect.value));
  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    loadPaper();
  };
  onEvent("papers:changed", reloadFromEvent);
  markUnsupported();

  window.ScholarFlowPaperDetails = {
    load: loadPaper,
    analyze: handleAnalyze,
    favorite: handleFavorite,
    markRead: handleMarkRead,
    setStatus: handleStatusChange,
    renderPaper,
    state,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadPaper);
  } else {
    loadPaper();
  }
})();

(function () {
  const on = (id, ev, fn) => { const el = document.getElementById(id); if (el) el.addEventListener(ev, fn); };
  on('plan-reading-btn', 'click', () => { const el = document.getElementById('planner-card'); if (el) el.scrollIntoView({ behavior: 'smooth' }); });
  on('cite-btn', 'click', () => { const el = document.getElementById('bibtex-container'); if (el) el.scrollIntoView({ behavior: 'smooth' }); });
  on('save-note-btn', 'click', () => { if (typeof flashSavedNote === 'function') flashSavedNote(); });
  on('btnStateCompleted', 'click', () => { if (typeof switchAnalysisState === 'function') switchAnalysisState('completed'); });
  on('btnStateRunning', 'click', () => { if (typeof switchAnalysisState === 'function') switchAnalysisState('running'); });
  on('btnStateError', 'click', () => { if (typeof switchAnalysisState === 'function') switchAnalysisState('error'); });
  on('copy-bibtex-btn', 'click', (e) => { if (typeof copyBibtexCitation === 'function') copyBibtexCitation(e.currentTarget); });
})();
