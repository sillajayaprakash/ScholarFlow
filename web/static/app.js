/**
 * ScholarFlow Client-Side Integration Script
 * Injected into all 7 Stitch exported HTML screens to bind real backend APIs.
 */

// Helper to format ISO dates
function formatDate(str) {
  if (!str) return 'N/A';
  return str.split('T')[0];
}

// Navigation Router: Fix sidebar navigation links across all pages
document.addEventListener('DOMContentLoaded', () => {
  // Update sidebar links to point to their real HTML files
  const navMap = {
    'dashboard': '/dashboard.html',
    'literature-watch': '/literature_watch.html',
    'research-library': '/research_library.html',
    'reading-planner': '/reading_planner.html',
    'weekly-brief': '/weekly_brief.html',
    'agent-monitor': '/agent_monitor.html',
  };

  const currentPage = window.location.pathname.replace(/^\/+/, '').replace(/\.html$/, '');

  document.querySelectorAll('aside nav a[data-path]').forEach(link => {
    const path = link.getAttribute('data-path');
    if (navMap[path]) {
      link.href = navMap[path];
      // Highlight current page (exact filename match, no substring collisions)
      if (path === currentPage || (path === 'dashboard' && currentPage === '')) {
        link.className = 'flex items-center gap-space-sm px-space-md py-space-sm rounded-lg transition-all bg-primary-container text-on-primary-container font-medium shadow-sm';
      } else {
        link.className = 'flex items-center gap-space-sm px-space-md py-space-sm rounded-lg font-body-md text-body-md text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-all';
      }
    }
  });

  // Global search input handling
  const searchInput = document.querySelector('header input[type="text"]');
  if (searchInput) {
    searchInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const query = searchInput.value.trim();
        if (query) {
          window.location.href = `/research_library.html?search=${encodeURIComponent(query)}`;
        }
      }
    });
  }

  // Page-specific initializers
  const currentPath = window.location.pathname;
  if (currentPath.includes('dashboard') || currentPath === '/') {
    initDashboard();
  } else if (currentPath.includes('literature_watch')) {
    initLiteratureWatch();
  } else if (currentPath.includes('research_library')) {
    initResearchLibrary();
  } else if (currentPath.includes('paper_details')) {
    initPaperDetails();
  } else if (currentPath.includes('reading_planner')) {
    initReadingPlanner();
  } else if (currentPath.includes('weekly_brief')) {
    initWeeklyBrief();
  } else if (currentPath.includes('agent_monitor')) {
    initAgentMonitor();
  }
});

// Toast notification helper
function showToast(message, type = 'info') {
  let toast = document.getElementById('sf-toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'sf-toast';
    toast.className = 'fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-xl font-body-md text-body-md transition-all duration-300';
    document.body.appendChild(toast);
  }
  
  if (type === 'success') {
    toast.className = 'fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-xl font-body-md text-body-md bg-secondary-container text-on-secondary-container border border-secondary';
  } else if (type === 'error') {
    toast.className = 'fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-xl font-body-md text-body-md bg-error-container text-on-error border border-error';
  } else {
    toast.className = 'hidden fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-xl font-body-md text-body-md bg-surface-container-highest text-on-surface border border-outline-variant';
  }
  
  toast.innerText = message;
  toast.className = toast.className.replace(/\bhidden\b/, '');
  setTimeout(() => { toast.className = 'hidden ' + toast.className; }, 4000);
}

// -------------------------------------------------------------
// 1. DASHBOARD INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/dashboard.html (<script id="dashboard-integration">). That script
// uses the shared api.js client and handles all dashboard initialization,
// including stats, papers, agent status, reading plans, and weekly briefs.
// This function is intentionally left as a no-op to prevent duplicate
// fetch handlers and hardcoded topic values.
async function initDashboard() {
  // Intentionally no-op: handled by web/dashboard.html integration script.
}

// -------------------------------------------------------------
// 2. LITERATURE WATCH INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/literature_watch.html (<script id="literature-watch-integration">).
// That script uses the shared api.js client (api.runDiscovery) and handles
// topic validation, discovery, error states, and event emission.
// This function is intentionally left as a no-op to prevent duplicate
// discovery handlers and fragile input selectors.
async function initLiteratureWatch() {
  // Intentionally no-op: handled by web/literature_watch.html integration script.
}

// -------------------------------------------------------------
// 3. RESEARCH LIBRARY INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/research_library.html (<script id="research-library-integration">).
// That script uses the shared api.js client (api.listPapers) and handles
// filtering, sorting, favorites, analysis, and event emission.
// This function is intentionally left as a no-op to prevent duplicate
// fetch handlers.
async function initResearchLibrary() {
  // Intentionally no-op: handled by web/research_library.html integration script.
}

// -------------------------------------------------------------
// 4. PAPER DETAILS INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/paper_details.html (<script id="paper-details-integration">).
// That script uses the shared api.js client (api.getPaper, api.runAnalysis,
// api.setPaperFavorite, api.updatePaperStatus) and handles analyze, favorite,
// mark read/unread, error states, and event emission.
// This function is intentionally left as a no-op to prevent duplicate
// fetch handlers.
async function initPaperDetails() {
  // Intentionally no-op: handled by web/paper_details.html integration script.
}

// -------------------------------------------------------------
// 5. READING PLANNER INITIALIZATION
// -------------------------------------------------------------
// Legacy stub handler. The full reading planner integration lives in
// web/reading_planner.html (inline <script> block) and uses the shared
// api.js client (api.createReadingPlan, api.updateReadingPlanStatus,
// api.listReadingPlans, api.listPapers). This stub is intentionally left
// as a no-op to avoid interfering with the working integration.
async function initReadingPlanner() {
  // Intentionally no-op: handled by web/reading_planner.html integration script.
}

// -------------------------------------------------------------
// 6. WEEKLY BRIEF INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/weekly_brief.html (<script id="weekly-brief-integration">).
// That script uses the shared api.js client (api.listWeeklyBriefs,
// api.runWeeklyBrief) and handles brief generation, empty states,
// error handling, and event emission.
// This function is intentionally left as a no-op to prevent duplicate
// fetch handlers.
async function initWeeklyBrief() {
  // Intentionally no-op: handled by web/weekly_brief.html integration script.
}

// -------------------------------------------------------------
// 7. AGENT MONITOR & EMERGENCY STOP INITIALIZATION
// -------------------------------------------------------------
// Legacy handler superseded by the per-screen integration script in
// web/agent_monitor.html (<script id="agent-monitor-integration">).
// That script uses the shared api.js client (api.getAgentStatus,
// api.stopAgent, api.resetAgent) and handles status, stop, error, and
// busy behavior. This function is intentionally left as a no-op to
// prevent duplicate fetch handlers.
async function initAgentMonitor() {
  // Intentionally no-op: handled by web/agent_monitor.html integration script.
}

// -------------------------------------------------------------
// 8. FRONTEND AUTHENTICATION CONTROLLER
// -------------------------------------------------------------
(function () {
  "use strict";

  var AUTH_STORAGE_KEY = "scholarflow.apiKey";
  var memoryToken = null;
  var storageAvailable = true;
  var unauthorizedBound = false;
  var modalOpen = false;

  function getApi() {
    return (typeof window !== "undefined" && window.ScholarFlowAPI) || null;
  }

  function readStoredToken() {
    try {
      if (typeof sessionStorage === "undefined") {
        storageAvailable = false;
        return memoryToken;
      }
      return sessionStorage.getItem(AUTH_STORAGE_KEY) || memoryToken;
    } catch (e) {
      storageAvailable = false;
      return memoryToken;
    }
  }

  function writeStoredToken(token) {
    memoryToken = token;
    try {
      if (typeof sessionStorage === "undefined") {
        storageAvailable = false;
        return;
      }
      sessionStorage.setItem(AUTH_STORAGE_KEY, token);
    } catch (e) {
      storageAvailable = false;
    }
  }

  function removeStoredToken() {
    memoryToken = null;
    try {
      if (typeof sessionStorage === "undefined") return;
      sessionStorage.removeItem(AUTH_STORAGE_KEY);
    } catch (e) {
      storageAvailable = false;
    }
  }

  function ensureModal() {
    if (typeof document === "undefined" || !document.body) return null;
    var existing = document.getElementById("sf-auth-modal");
    if (existing) return existing;

    var overlay = document.createElement("div");
    overlay.id = "sf-auth-modal";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-labelledby", "sf-auth-title");
    overlay.className = "fixed inset-0 z-50 flex items-center justify-center bg-black/60";

    var panel = document.createElement("div");
    panel.className = "bg-surface-container rounded-xl p-space-lg shadow-xl flex flex-col gap-space-md w-80 max-w-full";

    var title = document.createElement("h2");
    title.id = "sf-auth-title";
    title.className = "font-headline-sm text-headline-sm text-on-surface font-semibold";
    title.textContent = "ScholarFlow API Key";
    panel.appendChild(title);

    var hint = document.createElement("p");
    hint.className = "font-body-sm text-body-sm text-on-surface-variant";
    hint.textContent = "Enter your API key to continue.";
    panel.appendChild(hint);

    var input = document.createElement("input");
    input.id = "sf-auth-input";
    input.type = "password";
    input.setAttribute("aria-label", "API key");
    input.className = "bg-surface-container-lowest text-on-surface text-body-sm font-body-sm p-2 rounded-lg focus:outline-none focus:bg-surface-container";
    panel.appendChild(input);

    var error = document.createElement("p");
    error.id = "sf-auth-error";
    error.setAttribute("role", "alert");
    error.className = "font-body-sm text-body-sm text-error";
    error.hidden = true;
    panel.appendChild(error);

    var button = document.createElement("button");
    button.id = "sf-auth-submit";
    button.type = "button";
    button.className = "px-space-md py-2 rounded-lg bg-primary-container text-on-primary-container font-body-sm text-body-sm font-medium";
    button.textContent = "Continue";
    panel.appendChild(button);

    overlay.appendChild(panel);
    document.body.appendChild(overlay);

    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        submitLogin(input.value);
      }
    });
    button.addEventListener("click", function () {
      submitLogin(input.value);
    });

    return overlay;
  }

  function showError(message) {
    if (typeof document === "undefined") return;
    var error = document.getElementById("sf-auth-error");
    if (!error) return;
    error.textContent = message;
    error.hidden = !message;
  }

  function setSubmitting(state) {
    if (typeof document === "undefined") return;
    var button = document.getElementById("sf-auth-submit");
    if (!button) return;
    button.disabled = !!state;
    button.textContent = state ? "Validating..." : "Continue";
  }

  async function submitLogin(rawToken) {
    var api = getApi();
    ensureModal();
    var token = typeof rawToken === "string" ? rawToken.trim() : "";
    if (!token) {
      showError("Enter an API key.");
      return;
    }
    if (!api || typeof api.validateToken !== "function") {
      showError("Authentication is unavailable.");
      return;
    }
    showError("");
    setSubmitting(true);
    var ok = false;
    try {
      ok = await api.validateToken(token);
    } catch (e) {
      ok = false;
    }
    setSubmitting(false);
    if (ok) {
      writeStoredToken(token);
      api.setAuthToken(token);
      if (typeof window !== "undefined" && window.location) window.location.reload();
    } else {
      showError("Invalid API key.");
    }
  }

  function showLoginModal() {
    if (modalOpen) return;
    var overlay = ensureModal();
    if (!overlay) return;
    modalOpen = true;
    var input = typeof document !== "undefined" ? document.getElementById("sf-auth-input") : null;
    if (input && typeof input.focus === "function") input.focus();
  }

  function handleUnauthorized() {
    var api = getApi();
    removeStoredToken();
    if (api && typeof api.clearAuthToken === "function") api.clearAuthToken();
    showLoginModal();
  }

  function logout() {
    var api = getApi();
    removeStoredToken();
    if (api && typeof api.clearAuthToken === "function") api.clearAuthToken();
    if (typeof window !== "undefined" && window.location) window.location.reload();
  }

  function injectLogoutControl() {
    if (typeof document === "undefined" || !document.body) return;
    if (document.getElementById("sf-logout-btn")) return;
    var header = document.querySelector("header");
    if (!header || typeof header.appendChild !== "function") return;
    var btn = document.createElement("button");
    btn.id = "sf-logout-btn";
    btn.type = "button";
    btn.className = "font-label-sm text-label-sm text-outline hover:text-on-surface px-space-xs py-0.5 rounded bg-surface-container";
    btn.textContent = "Lock";
    btn.addEventListener("click", logout);
    header.appendChild(btn);
  }

  function initAuth() {
    var api = getApi();
    var token = readStoredToken();
    if (token && api && typeof api.setAuthToken === "function") {
      api.setAuthToken(token);
    }
    if (api && api.events && typeof api.events.on === "function" && !unauthorizedBound) {
      unauthorizedBound = true;
      api.events.on("auth:unauthorized", handleUnauthorized);
    }
    injectLogoutControl();
    if (!storageAvailable && typeof showToast === "function") {
      showToast("Session storage unavailable; authentication will not persist.", "info");
    }
  }

  if (typeof window !== "undefined") {
    window.ScholarFlowAuth = {
      init: initAuth,
      login: submitLogin,
      logout: logout,
      handleUnauthorized: handleUnauthorized,
      showLoginModal: showLoginModal,
      isStorageAvailable: function () { return storageAvailable; },
    };
  }

  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("DOMContentLoaded", initAuth);
  }
})();
