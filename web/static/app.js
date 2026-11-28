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

  document.querySelectorAll('aside nav a[data-path]').forEach(link => {
    const path = link.getAttribute('data-path');
    if (navMap[path]) {
      link.href = navMap[path];
      // Highlight current page
      if (window.location.pathname.includes(path) || (path === 'dashboard' && window.location.pathname === '/')) {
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
    toast.className = 'fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-xl font-body-md text-body-md bg-surface-container-highest text-on-surface border border-outline-variant';
  }
  
  toast.innerText = message;
  toast.style.display = 'block';
  setTimeout(() => { toast.style.display = 'none'; }, 4000);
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
