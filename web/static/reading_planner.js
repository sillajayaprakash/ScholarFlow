(function () {
  "use strict";

  window.initReadingPlanner = function () {};

  const api = window.ScholarFlowAPI;
  const SELF = "reading_planner";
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
    plans: [],
    loading: false,
    loadError: null,
    creating: false,
    createError: null,
    createSuccess: null,
    requestId: 0,
    papers: [],
    papersLoaded: false,
    updatingPlanId: null,
  };

  const PRIORITY_LABELS = { high: "High Priority", medium: "Medium Priority", low: "Low Priority" };
  const STATUS_LABELS = { pending: "Not Started", in_progress: "Reading (In Progress)", completed: "Completed" };

  function make(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
  }

  function setText(el, value) {
    if (!el) return;
    el.textContent = value === undefined || value === null || value === "" ? "—" : String(value);
    el.setAttribute("data-ready", "true");
  }

  function reset(el) {
    if (!el) return;
    el.textContent = "";
    el.setAttribute("data-ready", "true");
  }

  function isPositiveInt(value) {
    return typeof value === "number" && Number.isInteger(value) && value >= 1;
  }

  function parseDate(value) {
    if (typeof value !== "string" || value.length < 8) return null;
    const match = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const dt = new Date(Date.UTC(year, month - 1, day));
    if (dt.getUTCFullYear() !== year || dt.getUTCMonth() !== month - 1 || dt.getUTCDate() !== day) {
      return null;
    }
    return { year, month, day, iso: `${match[1]}-${match[2]}-${match[3]}` };
  }

  function todayIso() {
    const now = new Date();
    const y = now.getUTCFullYear();
    const m = String(now.getUTCMonth() + 1).padStart(2, "0");
    const d = String(now.getUTCDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function daysBetween(fromIso, toIso) {
    const a = parseDate(fromIso);
    const b = parseDate(toIso);
    if (!a || !b) return null;
    const da = Date.UTC(a.year, a.month - 1, a.day);
    const db = Date.UTC(b.year, b.month - 1, b.day);
    return Math.round((db - da) / 86400000);
  }

  function deriveStats(plans) {
    const total = plans.length;
    let completed = 0;
    let active = 0;
    let overdue = 0;
    let minutesTotal = 0;
    const today = todayIso();
    for (const plan of plans) {
      const status = plan.plan_status;
      if (status === "completed") completed += 1;
      else active += 1;
      const sched = parseDate(plan.scheduled_date);
      if (status !== "completed" && sched) {
        const diff = daysBetween(plan.scheduled_date, today);
        if (diff !== null && diff < 0) overdue += 1;
      }
      if (typeof plan.estimated_minutes === "number") minutesTotal += plan.estimated_minutes;
    }
    const completionPct = total > 0 ? Math.round((completed / total) * 100) : 0;
    return { total, completed, active, overdue, minutesTotal, completionPct };
  }

  function setGlobalStatus(message, kind) {
    const el = byId("planner-global-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "font-label-sm text-label-sm px-space-md py-1.5 rounded-lg " +
      (kind === "error" ? "bg-error/15 text-error" : kind === "success" ? "bg-secondary/15 text-secondary" : "bg-surface-container text-on-surface-variant");
    el.hidden = !message;
  }

  function renderStats() {
    const stats = deriveStats(state.plans);
    setText(byId("planner-stat-queue"), `${stats.total} Tasks`);
    setText(byId("planner-stat-queue-note"), state.loadError ? "Unavailable" : "Loaded from backend");
    setText(byId("planner-stat-completed"), `${stats.completed} Done`);
    setText(byId("planner-stat-completed-note"), `${stats.completionPct}% completion`);
    setText(byId("planner-stat-active"), `${stats.active} Active`);
    setText(byId("planner-stat-active-note"), `${stats.minutesTotal} min scheduled`);
    setText(byId("planner-stat-overdue"), `${stats.overdue} Late`);
    setText(byId("planner-stat-overdue-note"), stats.overdue > 0 ? "Requires attention" : "On track");
  }

  function renderEmpty(stack) {
    const empty = make("div", "bg-surface-container-low rounded-xl p-space-md shadow-sm flex flex-col items-center justify-center text-center gap-space-xs py-10");
    empty.appendChild(make("span", "material-symbols-outlined text-[32px] text-outline", "event_note"));
    empty.appendChild(make("p", "font-body-md text-body-md text-on-surface-variant", "No reading tasks scheduled yet. Use Add Reading Task to schedule a paper."));
    stack.appendChild(empty);
  }

  function buildTaskCard(plan) {
    const card = make("div", "bg-surface-container-low rounded-xl p-space-md shadow-sm relative group hover:bg-surface-container transition-all");
    const body = make("div", "flex items-start gap-space-md");
    const content = make("div", "flex-1 min-w-0");

    const top = make("div", "flex flex-wrap items-center justify-between gap-space-xs mb-1");
    const badges = make("div", "flex flex-wrap items-center gap-space-xs");
    const priority = PRIORITY_LABELS[plan.priority] || (plan.priority ? String(plan.priority) : "Priority unavailable");
    badges.appendChild(make("span", "px-2 py-0.5 rounded font-label-sm text-label-sm bg-surface-container text-on-surface-variant font-medium", priority));
    const status = STATUS_LABELS[plan.plan_status] || (plan.plan_status ? String(plan.plan_status) : "Status unavailable");
    badges.appendChild(make("span", "px-2 py-0.5 rounded font-label-sm text-label-sm bg-surface-container-highest text-outline", status));
    top.appendChild(badges);

    const sched = parseDate(plan.scheduled_date);
    const dateWrap = make("div", "flex items-center gap-space-xs font-label-sm text-label-sm text-outline");
    dateWrap.appendChild(make("span", "material-symbols-outlined text-[15px]", "calendar_today"));
    dateWrap.appendChild(make("span", "", sched ? plan.scheduled_date : "Date unavailable"));
    top.appendChild(dateWrap);
    content.appendChild(top);

    const title = make("h2", "font-headline-sm text-headline-sm text-on-surface font-semibold hover:text-primary transition-colors line-clamp-1 mb-1", plan.title || "Untitled paper");
    if (isPositiveInt(plan.paper_id)) {
      title.className += " cursor-pointer";
      title.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(plan.paper_id)}`;
      });
    } else {
      title.className += " cursor-default";
    }
    content.appendChild(title);

    const authors = make("p", "font-body-sm text-body-sm text-on-surface-variant mb-space-sm flex items-center gap-1.5");
    authors.appendChild(make("span", "material-symbols-outlined text-[15px] text-outline", "group"));
    authors.appendChild(make("span", "", plan.authors || "Authors unavailable"));
    content.appendChild(authors);

    const bottom = make("div", "flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm pt-2");
    const progressWrap = make("div", "flex items-center gap-space-sm flex-1 max-w-sm");
    const bar = make("div", "h-1.5 w-full bg-surface-container-highest rounded-full overflow-hidden");
    const fill = make("div", "h-full bg-secondary rounded-full");
    const pct = typeof plan.progress_percent === "number" && plan.progress_percent >= 0 && plan.progress_percent <= 100 ? plan.progress_percent : 0;
    fill.style.width = `${pct}%`;
    bar.appendChild(fill);
    progressWrap.appendChild(bar);
    const pctLabel = typeof plan.progress_percent === "number" ? `${pct}% complete` : "Progress unavailable";
    progressWrap.appendChild(make("span", "font-label-sm text-label-sm text-on-surface-variant flex-shrink-0", pctLabel));
    bottom.appendChild(progressWrap);

    const actions = make("div", "flex items-center gap-space-sm self-end sm:self-auto");
    const mins = typeof plan.estimated_minutes === "number" ? `${plan.estimated_minutes} min est.` : "Estimate unavailable";
    actions.appendChild(make("span", "font-label-sm text-label-sm text-outline", mins));

    let statusSelect = null;
    if (isPositiveInt(plan.plan_id)) {
      statusSelect = make("select", "bg-surface-container text-on-surface font-label-sm text-label-sm p-1.5 rounded-lg focus:outline-none focus:bg-surface-container-high");
      statusSelect.id = `planner-status-${plan.plan_id}`;
      statusSelect.setAttribute("data-plan-id", String(plan.plan_id));
      for (const [value, label] of [["pending", "Not Started"], ["in_progress", "In Progress"], ["completed", "Completed"]]) {
        const opt = make("option", "", label);
        opt.value = value;
        statusSelect.appendChild(opt);
      }
      statusSelect.value = STATUS_LABELS[plan.plan_status] ? plan.plan_status : "pending";
      if (state.updatingPlanId === plan.plan_id) statusSelect.disabled = true;
      statusSelect.addEventListener("change", (event) => {
        const next = event && event.target ? event.target.value : statusSelect.value;
        updatePlanStatus(plan.plan_id, next);
      });
      actions.appendChild(statusSelect);
    }

    if (isPositiveInt(plan.paper_id)) {
      const openBtn = make("button", "px-3 py-1 rounded-lg bg-surface-container text-on-surface font-label-sm text-label-sm hover:bg-surface-container-high flex items-center gap-1", "Open Paper");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => {
        window.location.href = `/paper_details.html?id=${encodeURIComponent(plan.paper_id)}`;
      });
      actions.appendChild(openBtn);
    }
    bottom.appendChild(actions);
    content.appendChild(bottom);

    if (isPositiveInt(plan.plan_id)) {
      const editor = make("div", "flex flex-col sm:flex-row sm:items-center gap-space-sm pt-2 mt-2 border-t border-outline-variant/30");

      const progressWrap = make("div", "flex items-center gap-2 flex-shrink-0");
      progressWrap.appendChild(make("label", "font-label-sm text-label-sm text-outline", "Progress"));
      const progressInput = make("input", "w-16 bg-surface-container-lowest text-on-surface font-label-sm text-label-sm p-1.5 rounded-lg focus:outline-none focus:bg-surface-container");
      progressInput.id = `planner-progress-${plan.plan_id}`;
      progressInput.type = "number";
      progressInput.min = "0";
      progressInput.max = "100";
      progressInput.step = "1";
      progressInput.placeholder = "0-100";
      progressInput.value = typeof plan.progress_percent === "number" ? String(plan.progress_percent) : "";
      if (state.updatingPlanId === plan.plan_id) progressInput.disabled = true;
      progressWrap.appendChild(progressInput);
      editor.appendChild(progressWrap);

      const notesWrap = make("div", "flex items-center gap-2 flex-1 min-w-0");
      notesWrap.appendChild(make("label", "font-label-sm text-label-sm text-outline", "Notes"));
      const notesInput = make("input", "w-full bg-surface-container-lowest text-on-surface font-body-sm text-body-sm p-1.5 rounded-lg focus:outline-none focus:bg-surface-container");
      notesInput.id = `planner-notes-${plan.plan_id}`;
      notesInput.type = "text";
      notesInput.placeholder = "Optional notes";
      notesInput.value = typeof plan.notes === "string" ? plan.notes : "";
      if (state.updatingPlanId === plan.plan_id) notesInput.disabled = true;
      notesWrap.appendChild(notesInput);
      editor.appendChild(notesWrap);

      const saveBtn = make("button", "px-3 py-1.5 rounded-lg bg-surface-container text-primary font-label-sm text-label-sm font-medium hover:bg-surface-container-high flex-shrink-0", "Save");
      saveBtn.type = "button";
      if (state.updatingPlanId === plan.plan_id) saveBtn.disabled = true;
      saveBtn.addEventListener("click", () => {
        const rawProgress = String(progressInput.value == null ? "" : progressInput.value).trim();
        const progressValue = rawProgress === "" ? undefined : rawProgress;
        const existingNotes = typeof plan.notes === "string" ? plan.notes : "";
        const currentNotes = String(notesInput.value == null ? "" : notesInput.value);
        const notesValue = currentNotes === existingNotes ? undefined : currentNotes;
        const currentStatus = statusSelect && statusSelect.value
          ? statusSelect.value
          : (STATUS_LABELS[plan.plan_status] ? plan.plan_status : "pending");
        return updatePlanStatus(plan.plan_id, currentStatus, progressValue, notesValue);
      });
      editor.appendChild(saveBtn);
      content.appendChild(editor);
    }

    body.appendChild(content);
    card.appendChild(body);
    return card;
  }

  function renderTasks() {
    const stack = byId("planner-task-stack");
    if (!stack) return;
    reset(stack);
    if (state.loadError) {
      const box = make("div", "bg-surface-container-low rounded-xl p-space-md shadow-sm flex flex-col items-center gap-space-sm py-8");
      box.appendChild(make("p", "font-body-sm text-body-sm text-error", `Unable to load reading plans: ${state.loadError.message}`));
      const retry = make("button", "px-space-md py-1.5 rounded-lg bg-surface-container-high text-primary font-label-sm text-label-sm font-medium", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => loadPlans());
      box.appendChild(retry);
      stack.appendChild(box);
      return;
    }
    if (state.loading && state.plans.length === 0) {
      stack.appendChild(make("div", "bg-surface-container-low rounded-xl p-space-md shadow-sm py-8 text-center font-body-sm text-body-sm text-on-surface-variant", "Loading reading plans..."));
      return;
    }
    if (state.plans.length === 0) {
      renderEmpty(stack);
      return;
    }
    for (const plan of state.plans) stack.appendChild(buildTaskCard(plan));
  }

  function renderOnboarding() {
    const el = byId("planner-onboarding");
    if (!el) return;
    reset(el);
    const left = make("div", "flex items-center gap-space-md");
    const icon = make("div", "w-10 h-10 rounded-xl bg-primary/10 text-primary flex items-center justify-center flex-shrink-0");
    icon.appendChild(make("span", "material-symbols-outlined text-[24px]", "bookmark_add"));
    left.appendChild(icon);
    const text = make("div");
    text.appendChild(make("h4", "font-headline-sm text-[15px] font-semibold text-on-surface", "Queue literature from your library"));
    text.appendChild(make("p", "font-body-sm text-body-sm text-on-surface-variant", "Reading tasks are derived from real reading plans loaded from the backend."));
    left.appendChild(text);
    el.appendChild(left);
    const explore = make("button", "px-space-md py-1.5 rounded-lg bg-surface-container-high text-primary hover:bg-surface-variant font-label-sm text-label-sm font-medium transition-colors flex items-center gap-1.5 flex-shrink-0", "Explore Research Library");
    explore.type = "button";
    explore.addEventListener("click", () => {
      window.location.href = "/research_library.html";
    });
    el.appendChild(explore);
  }

  function renderInspector() {
    const el = byId("planner-inspector");
    if (!el) return;
    reset(el);
    el.appendChild(make("div", "flex items-center gap-space-xs font-label-sm text-label-sm text-outline uppercase tracking-wider"));
    el.lastChild.appendChild(make("span", "material-symbols-outlined text-[16px] text-secondary", "feed"));
    el.lastChild.appendChild(make("span", "", "Task Inspector"));
    const body = make("div", "bg-surface-container-lowest p-space-sm rounded-lg");
    body.appendChild(make("p", "font-body-sm text-[12px] text-on-surface-variant", "Select a task to view its paper metadata. Detailed annotation and scheduling controls are not exposed by the current API."));
    el.appendChild(body);
  }

  function renderOrchestrator() {
    const el = byId("planner-orchestrator");
    if (!el) return;
    reset(el);
    const header = make("div", "flex items-center justify-between mb-space-md");
    const left = make("div", "flex items-center gap-space-xs");
    left.appendChild(make("span", "material-symbols-outlined text-[18px] text-secondary", "psychology"));
    left.appendChild(make("span", "font-headline-sm text-[16px] font-semibold text-on-surface", "Scheduling Overview"));
    header.appendChild(left);
    const stats = deriveStats(state.plans);
    const badge = make("span", "font-label-sm text-label-sm text-secondary bg-secondary/10 px-2 py-0.5 rounded", `${stats.total} task(s)`);
    header.appendChild(badge);
    el.appendChild(header);

    const grid = make("div", "grid grid-cols-2 gap-space-xs mb-space-md");
    const cell1 = make("div", "bg-surface-container-lowest p-2 rounded-lg");
    cell1.appendChild(make("span", "font-label-sm text-[10px] text-outline uppercase tracking-wider block", "Total Scheduled"));
    cell1.appendChild(make("span", "font-label-sm text-label-sm text-on-surface font-semibold", `${stats.minutesTotal} min`));
    grid.appendChild(cell1);
    const cell2 = make("div", "bg-surface-container-lowest p-2 rounded-lg");
    cell2.appendChild(make("span", "font-label-sm text-[10px] text-outline uppercase tracking-wider block", "Completion"));
    cell2.appendChild(make("span", "font-label-sm text-label-sm text-secondary font-semibold", `${stats.completionPct}%`));
    grid.appendChild(cell2);
    el.appendChild(grid);

    const note = make("div", "bg-surface-container-lowest p-space-sm rounded-lg mb-space-md");
    note.appendChild(make("p", "font-body-sm text-[12px] leading-relaxed text-on-surface-variant", "Automated weekly planning, calendar sync, reminders, and streaks are not exposed by the current API."));
    el.appendChild(note);

    const regen = make("button", "w-full py-2 px-space-md rounded-xl bg-surface-container text-on-surface-variant font-body-sm text-body-sm font-medium flex items-center justify-center gap-2", "Automated planning unavailable");
    regen.type = "button";
    regen.disabled = true;
    el.appendChild(regen);
  }

  function renderCreateFeedback() {
    const el = byId("planner-create-feedback");
    if (!el) return;
    reset(el);
    if (state.createError) {
      const box = make("div", "bg-error/15 text-error rounded-lg p-space-sm font-body-sm text-body-sm", `Unable to create reading task: ${state.createError.message}`);
      el.appendChild(box);
    } else if (state.createSuccess) {
      const box = make("div", "bg-secondary/15 text-secondary rounded-lg p-space-sm font-body-sm text-body-sm", state.createSuccess);
      el.appendChild(box);
    }
    el.hidden = !(state.createError || state.createSuccess);
  }

  function markUnsupported() {
    const toolbar = byId("planner-toolbar");
    if (toolbar) {
      const buttons = toolbar.querySelectorAll ? toolbar.querySelectorAll("button") : [];
      for (const btn of buttons) {
        btn.disabled = true;
        btn.title = "Not supported by the current API";
      }
      const inputs = toolbar.querySelectorAll ? toolbar.querySelectorAll("input") : [];
      for (const input of inputs) {
        input.disabled = true;
        input.placeholder = "Filtering unavailable";
      }
    }
    const weekly = byId("planner-weekly-strip");
    if (weekly) {
      reset(weekly);
      const note = make("p", "font-label-sm text-label-sm text-outline", "Weekly calendar view is unavailable; tasks are shown in a list derived from real reading plans.");
      weekly.appendChild(note);
    }
  }

  function validateCreateInput(input) {
    if (!input || typeof input !== "object") return { ok: false, message: "A paper must be selected." };
    const paperId = input.paper_id;
    if (!isPositiveInt(paperId)) return { ok: false, message: "A valid paper_id (positive integer) is required." };
    const date = input.scheduled_date;
    if (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date) || !parseDate(date)) {
      return { ok: false, message: "scheduled_date must be a valid YYYY-MM-DD date." };
    }
    const priority = input.priority === undefined ? "medium" : input.priority;
    if (!["low", "medium", "high"].includes(priority)) {
      return { ok: false, message: "priority must be one of low, medium, high." };
    }
    const estimated = input.estimated_minutes === undefined ? 30 : input.estimated_minutes;
    if (!Number.isInteger(estimated) || estimated < 1 || estimated > 240) {
      return { ok: false, message: "estimated_minutes must be an integer between 1 and 240." };
    }
    const notes = input.notes === undefined ? null : input.notes;
    if (notes !== null && (typeof notes !== "string" || notes.length > 5000)) {
      return { ok: false, message: "notes must be a string of at most 5000 characters." };
    }
    return { ok: true, payload: { paper_id: paperId, scheduled_date: date, priority, estimated_minutes: estimated, notes } };
  }

  async function createPlan(input) {
    if (state.creating) return { ok: false, duplicate: true };
    const validation = validateCreateInput(input);
    if (!validation.ok) {
      state.createError = { message: validation.message };
      state.createSuccess = null;
      renderCreateFeedback();
      return { ok: false };
    }
    state.creating = true;
    state.createError = null;
    state.createSuccess = null;
    renderCreateFeedback();
    try {
      const result = await api.createReadingPlan(validation.payload);
      state.createSuccess = `Reading task created (plan ${result && result.plan_id !== undefined ? result.plan_id : "?"}).`;
      state.createError = null;
      renderCreateFeedback();
      emitEvent("plans:changed");
      await loadPlans();
      return { ok: true, result };
    } catch (error) {
      state.createError = { message: error && error.message ? error.message : "Request failed." };
      state.createSuccess = null;
      renderCreateFeedback();
      return { ok: false };
    } finally {
      state.creating = false;
    }
  }

  async function updatePlanStatus(planId, status, progressPercent = undefined, notes = undefined) {
    if (state.updatingPlanId !== null) return { ok: false, duplicate: true };
    if (!isPositiveInt(planId)) return { ok: false };
    if (!["pending", "in_progress", "completed"].includes(status)) {
      state.createError = { message: "status must be one of pending, in_progress, completed." };
      state.createSuccess = null;
      renderCreateFeedback();
      return { ok: false };
    }
    let normalizedProgress;
    if (progressPercent !== undefined) {
      let pct = progressPercent;
      if (typeof pct === "string") {
        const trimmed = pct.trim();
        if (!/^\d+$/.test(trimmed)) {
          state.createError = { message: "progress must be an integer between 0 and 100." };
          state.createSuccess = null;
          renderCreateFeedback();
          return { ok: false };
        }
        pct = Number(trimmed);
      }
      if (typeof pct !== "number" || !Number.isInteger(pct) || pct < 0 || pct > 100) {
        state.createError = { message: "progress must be an integer between 0 and 100." };
        state.createSuccess = null;
        renderCreateFeedback();
        return { ok: false };
      }
      normalizedProgress = pct;
    }
    if (notes !== undefined && (typeof notes !== "string" || notes.length > 5000)) {
      state.createError = { message: "notes must be a string of at most 5000 characters." };
      state.createSuccess = null;
      renderCreateFeedback();
      return { ok: false };
    }
    state.updatingPlanId = planId;
    state.createError = null;
    state.createSuccess = null;
    renderCreateFeedback();
    renderTasks();
    try {
      const updateOptions = {};
      if (normalizedProgress !== undefined) updateOptions.progress_percent = normalizedProgress;
      if (notes !== undefined) updateOptions.notes = notes;
      await api.updateReadingPlanStatus(planId, status, updateOptions);
      emitEvent("plans:changed");
      await loadPlans();
      return { ok: true };
    } catch (error) {
      state.createError = { message: error && error.message ? error.message : "Request failed." };
      state.createSuccess = null;
      renderCreateFeedback();
      renderTasks();
      return { ok: false };
    } finally {
      state.updatingPlanId = null;
    }
  }

  async function loadPlans() {
    const requestId = ++state.requestId;
    state.loading = true;
    state.loadError = null;
    renderTasks();
    renderStats();
    if (!api) {
      state.loading = false;
      state.loadError = { message: "API client unavailable." };
      renderTasks();
      renderStats();
      return;
    }
    try {
      const plans = await api.listReadingPlans();
      if (requestId !== state.requestId) return;
      state.plans = Array.isArray(plans) ? plans : [];
      state.loading = false;
      renderTasks();
      renderStats();
      renderOrchestrator();
      renderInspector();
      renderOnboarding();
    } catch (error) {
      if (requestId !== state.requestId) return;
      state.loading = false;
      state.plans = [];
      state.loadError = { message: error && error.message ? error.message : "Request failed." };
      renderTasks();
      renderStats();
      renderOrchestrator();
    }
  }

  function ensureCreateForm() {
    if (byId("planner-create-form")) return byId("planner-create-form");
    const actions = byId("planner-actions");
    if (!actions || !actions.parentNode) return null;
    const form = make("form", "bg-surface-container-low rounded-xl p-space-md shadow-sm flex flex-col gap-space-sm mt-space-sm");
    form.id = "planner-create-form";
    form.hidden = true;

    const header = make("div", "flex items-center justify-between");
    header.appendChild(make("h3", "font-headline-sm text-[15px] font-semibold text-on-surface", "Schedule a Reading Task"));
    form.appendChild(header);

    const grid = make("div", "grid grid-cols-1 md:grid-cols-2 gap-space-sm");

    const paperField = make("div", "flex flex-col gap-space-xs md:col-span-2");
    paperField.appendChild(make("label", "font-label-sm text-label-sm text-outline uppercase tracking-wider", "Paper"));
    const paperSelect = make("select", "w-full bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container");
    paperSelect.id = "planner-paper-select";
    paperField.appendChild(paperSelect);
    grid.appendChild(paperField);

    const dateField = make("div", "flex flex-col gap-space-xs");
    dateField.appendChild(make("label", "font-label-sm text-label-sm text-outline uppercase tracking-wider", "Scheduled Date"));
    const dateInput = make("input", "w-full bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container");
    dateInput.id = "planner-schedule-date";
    dateInput.type = "date";
    dateField.appendChild(dateInput);
    grid.appendChild(dateField);

    const priorityField = make("div", "flex flex-col gap-space-xs");
    priorityField.appendChild(make("label", "font-label-sm text-label-sm text-outline uppercase tracking-wider", "Priority"));
    const prioritySelect = make("select", "w-full bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container");
    prioritySelect.id = "planner-priority";
    for (const [value, label] of [["low", "Low"], ["medium", "Medium"], ["high", "High"]]) {
      const opt = make("option", "", label);
      opt.value = value;
      prioritySelect.appendChild(opt);
    }
    prioritySelect.value = "medium";
    priorityField.appendChild(prioritySelect);
    grid.appendChild(priorityField);

    const minutesField = make("div", "flex flex-col gap-space-xs");
    minutesField.appendChild(make("label", "font-label-sm text-label-sm text-outline uppercase tracking-wider", "Estimated Minutes"));
    const minutesInput = make("input", "w-full bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container");
    minutesInput.id = "planner-estimated-minutes";
    minutesInput.type = "number";
    minutesInput.min = "1";
    minutesInput.max = "240";
    minutesInput.value = "30";
    minutesField.appendChild(minutesInput);
    grid.appendChild(minutesField);

    const notesField = make("div", "flex flex-col gap-space-xs md:col-span-2");
    notesField.appendChild(make("label", "font-label-sm text-label-sm text-outline uppercase tracking-wider", "Notes"));
    const notesInput = make("textarea", "w-full bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container");
    notesInput.id = "planner-notes";
    notesInput.rows = 2;
    notesField.appendChild(notesInput);
    grid.appendChild(notesField);

    form.appendChild(grid);

    const actionsRow = make("div", "flex items-center justify-end gap-space-sm");
    const cancelBtn = make("button", "px-space-md py-1.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm font-medium", "Cancel");
    cancelBtn.type = "button";
    cancelBtn.id = "planner-create-cancel";
    cancelBtn.addEventListener("click", () => closeCreateForm());
    actionsRow.appendChild(cancelBtn);
    const submitBtn = make("button", "px-space-md py-1.5 rounded-lg bg-primary-container text-on-primary-container font-label-sm text-label-sm font-medium", "Save Reading Task");
    submitBtn.type = "submit";
    submitBtn.id = "planner-create-submit";
    actionsRow.appendChild(submitBtn);
    form.appendChild(actionsRow);

    form.addEventListener("submit", (event) => {
      if (event && typeof event.preventDefault === "function") event.preventDefault();
      handleCreateSubmit();
    });

    actions.parentNode.insertBefore(form, actions.nextSibling);
    return form;
  }

  function openCreateForm() {
    const form = ensureCreateForm();
    if (!form) return;
    form.hidden = false;
    loadPaperOptions();
  }

  function closeCreateForm() {
    const form = byId("planner-create-form");
    if (form) form.hidden = true;
  }

  function renderPaperOptions(papers) {
    const select = byId("planner-paper-select");
    if (!select) return;
    reset(select);
    const list = Array.isArray(papers) ? papers : [];
    if (list.length === 0) {
      const opt = make("option", "", "No papers available in the library");
      opt.value = "";
      select.appendChild(opt);
      return;
    }
    for (const paper of list) {
      if (!paper || !isPositiveInt(paper.id)) continue;
      const opt = make("option", "", paper.title ? String(paper.title) : `Paper ${paper.id}`);
      opt.value = String(paper.id);
      select.appendChild(opt);
    }
  }

  async function loadPaperOptions() {
    if (!api || typeof api.listPapers !== "function") return;
    if (state.papersLoaded) return;
    try {
      const papers = await api.listPapers({});
      state.papers = Array.isArray(papers) ? papers : [];
      state.papersLoaded = true;
      renderPaperOptions(state.papers);
    } catch (error) {
      state.createError = { message: error && error.message ? error.message : "Unable to load papers." };
      state.createSuccess = null;
      renderCreateFeedback();
    }
  }

  function readCreateForm() {
    const select = byId("planner-paper-select");
    const dateInput = byId("planner-schedule-date");
    const prioritySelect = byId("planner-priority");
    const minutesInput = byId("planner-estimated-minutes");
    const notesInput = byId("planner-notes");
    const paperId = select && select.value ? parseInt(select.value, 10) : undefined;
    const minutesRaw = minutesInput && typeof minutesInput.value === "string" && minutesInput.value !== ""
      ? parseInt(minutesInput.value, 10)
      : undefined;
    return {
      paper_id: Number.isNaN(paperId) ? undefined : paperId,
      scheduled_date: dateInput ? dateInput.value : undefined,
      priority: prioritySelect && prioritySelect.value ? prioritySelect.value : undefined,
      estimated_minutes: Number.isNaN(minutesRaw) ? undefined : minutesRaw,
      notes: notesInput && notesInput.value ? notesInput.value : undefined,
    };
  }

  async function handleCreateSubmit() {
    if (state.creating) return;
    const submitBtn = byId("planner-create-submit");
    if (submitBtn) submitBtn.disabled = true;
    try {
      const result = await createPlan(readCreateForm());
      if (result && result.ok) {
        closeCreateForm();
        const form = byId("planner-create-form");
        if (form) form.reset ? form.reset() : null;
      }
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  function setupStaticControls() {
    const aiBtn = byId("planner-ai-plan-btn");
    if (aiBtn) {
      aiBtn.disabled = true;
      aiBtn.title = "Automated weekly planning is not supported by the current API";
    }
    const addBtn = byId("planner-add-task-btn");
    if (addBtn) {
      addBtn.addEventListener("click", () => openCreateForm());
    }
    ensureCreateForm();
    markUnsupported();
  }

  function init() {
    if (!byId("planner-task-stack")) return;
    if (!byId("planner-global-status")) {
      const header = byId("planner-actions");
      if (header && header.parentNode) {
        const status = make("div", "", "");
        status.id = "planner-global-status";
        status.hidden = true;
        header.parentNode.insertBefore(status, header.nextSibling);
      }
    }
    if (!byId("planner-create-feedback")) {
      const actions = byId("planner-actions");
      if (actions && actions.parentNode) {
        const fb = make("div", "", "");
        fb.id = "planner-create-feedback";
        fb.hidden = true;
        actions.parentNode.insertBefore(fb, actions.nextSibling);
      }
    }

    const addBtn = byId("planner-add-task-btn");
    if (addBtn) {
      addBtn.addEventListener("click", () => openCreateForm());
    }

    setupStaticControls();
    renderOrchestrator();
    renderInspector();
    renderOnboarding();
    renderStats();
    loadPlans();
  }

  window.ScholarFlowReadingPlanner = {
    init,
    setupStaticControls,
    loadPlans,
    createPlan,
    renderTasks,
    renderStats,
    deriveStats,
    validateCreateInput,
    openCreateForm,
    closeCreateForm,
    loadPaperOptions,
    renderPaperOptions,
    handleCreateSubmit,
    readCreateForm,
    ensureCreateForm,
    updatePlanStatus,
    state,
  };

  const reloadFromEvent = (detail) => {
    if (detail && detail.source === SELF) return;
    loadPlans();
  };
  onEvent("plans:changed", reloadFromEvent);
  onEvent("papers:changed", reloadFromEvent);

  setupStaticControls();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
