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
async function initDashboard() {
  try {
    const res = await fetch('/api/stats');
    const data = await res.json();
    
    // Update metric cards if elements exist
    const papersDiscoveredEl = document.querySelector('section.grid > div:nth-child(1) span.font-headline-lg');
    if (papersDiscoveredEl) papersDiscoveredEl.innerText = data.total_papers || 0;

    const libraryCountEl = document.querySelector('section.grid > div:nth-child(2) span.font-headline-lg');
    if (libraryCountEl) libraryCountEl.innerText = data.total_papers || 0;

    const synthesisCountEl = document.querySelector('section.grid > div:nth-child(3) span.font-headline-lg');
    if (synthesisCountEl) synthesisCountEl.innerText = data.analyzed_papers || 0;

    const briefsCountEl = document.querySelector('section.grid > div:nth-child(4) span.font-headline-lg');
    if (briefsCountEl) briefsCountEl.innerText = data.total_briefs || 0;

    // Bind "Run Research Scan" button
    const runScanBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Run Research Scan'));
    if (runScanBtn) {
      runScanBtn.addEventListener('click', async () => {
        showToast('Initiating autonomous research scan...', 'info');
        runScanBtn.disabled = true;
        try {
          const runRes = await fetch('/api/workflows/discovery', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ topic: 'Agentic AI and Reasoning', max_papers: 5 })
          });
          const runData = await runRes.json();
          if (runData.status === 'COMPLETED') {
            showToast(`Scan complete! Saved ${runData.papers_saved} new papers.`, 'success');
            setTimeout(() => window.location.reload(), 1500);
          } else {
            showToast(`Scan ended with status: ${runData.status}`, 'error');
          }
        } catch (err) {
          showToast(`Error running scan: ${err.message}`, 'error');
        } finally {
          runScanBtn.disabled = false;
        }
      });
    }
  } catch (e) {
    console.error('Failed to load dashboard stats:', e);
  }
}

// -------------------------------------------------------------
// 2. LITERATURE WATCH INITIALIZATION
// -------------------------------------------------------------
async function initLiteratureWatch() {
  const runBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Run Discovery') || b.innerText.includes('Sweep') || b.innerText.includes('Scan'));
  if (runBtn) {
    runBtn.addEventListener('click', async () => {
      const topicInput = document.querySelector('input[placeholder*="query" i], input[placeholder*="topic" i]') || { value: 'Autonomous AI Agents' };
      const topic = topicInput.value || 'Autonomous AI Agents';
      showToast(`Running discovery sweep for: "${topic}"...`, 'info');
      runBtn.disabled = true;
      try {
        const res = await fetch('/api/workflows/discovery', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ topic: topic, max_papers: 5 })
        });
        const data = await res.json();
        if (data.status === 'COMPLETED') {
          showToast(`Discovery complete! Saved ${data.papers_saved} papers (${data.duplicates_skipped} duplicates skipped).`, 'success');
          setTimeout(() => window.location.reload(), 1500);
        } else {
          showToast(`Discovery halted or failed: ${data.status}`, 'error');
        }
      } catch (err) {
        showToast(`Request failed: ${err.message}`, 'error');
      } finally {
        runBtn.disabled = false;
      }
    });
  }
}

// -------------------------------------------------------------
// 3. RESEARCH LIBRARY INITIALIZATION
// -------------------------------------------------------------
async function initResearchLibrary() {
  const urlParams = new URLSearchParams(window.location.search);
  const searchParam = urlParams.get('search') || '';
  
  try {
    const res = await fetch(`/api/papers?search=${encodeURIComponent(searchParam)}`);
    const papers = await res.json();
    console.log(`Loaded ${papers.length} library papers`);
    // Event delegation for star buttons and paper clicks
    document.querySelectorAll('[data-paper-id]').forEach(el => {
      const pId = el.getAttribute('data-paper-id');
      el.addEventListener('click', () => {
        window.location.href = `/paper_details.html?id=${pId}`;
      });
    });
  } catch (e) {
    console.error(e);
  }
}

// -------------------------------------------------------------
// 4. PAPER DETAILS INITIALIZATION
// -------------------------------------------------------------
async function initPaperDetails() {
  const urlParams = new URLSearchParams(window.location.search);
  const paperId = urlParams.get('id');
  if (!paperId) return;

  try {
    const res = await fetch(`/api/papers/${paperId}`);
    const paper = await res.json();
    if (!paper) return;

    // Bind Analyze Button if present
    const analyzeBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Analyze') || b.innerText.includes('Synthesize'));
    if (analyzeBtn) {
      analyzeBtn.addEventListener('click', async () => {
        showToast('Running Gemini deep paper analysis...', 'info');
        analyzeBtn.disabled = true;
        try {
          const aRes = await fetch('/api/workflows/analysis', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ paper_id: parseInt(paperId) })
          });
          const aData = await aRes.json();
          if (aData.analyses_completed > 0) {
            showToast('Analysis completed successfully!', 'success');
            setTimeout(() => window.location.reload(), 1500);
          } else {
            showToast(`Analysis failed: ${aData.errors?.join(', ') || 'Unknown error'}`, 'error');
          }
        } catch (err) {
          showToast(`Analysis error: ${err.message}`, 'error');
        } finally {
          analyzeBtn.disabled = false;
        }
      });
    }
  } catch (e) {
    console.error(e);
  }
}

// -------------------------------------------------------------
// 5. READING PLANNER INITIALIZATION
// -------------------------------------------------------------
async function initReadingPlanner() {
  // Bind task creation
  const addBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Add Task') || b.innerText.includes('Schedule'));
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      showToast('Opening reading planner schedule...', 'info');
    });
  }
}

// -------------------------------------------------------------
// 6. WEEKLY BRIEF INITIALIZATION
// -------------------------------------------------------------
async function initWeeklyBrief() {
  const genBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Synthesize') || b.innerText.includes('Generate Brief') || b.innerText.includes('Draft'));
  if (genBtn) {
    genBtn.addEventListener('click', async () => {
      showToast('Synthesizing weekly research intelligence digest...', 'info');
      genBtn.disabled = true;
      try {
        const res = await fetch('/api/workflows/brief', { method: 'POST' });
        const data = await res.json();
        showToast('Weekly research brief generated!', 'success');
        setTimeout(() => window.location.reload(), 1500);
      } catch (err) {
        showToast(`Failed to generate brief: ${err.message}`, 'error');
      } finally {
        genBtn.disabled = false;
      }
    });
  }
}

// -------------------------------------------------------------
// 7. AGENT MONITOR & EMERGENCY STOP INITIALIZATION
// -------------------------------------------------------------
async function initAgentMonitor() {
  const stopBtn = document.getElementById('stop-agent-btn') || Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('STOP AGENT'));
  const stopModal = document.getElementById('stop-modal-box');
  
  if (stopBtn) {
    stopBtn.addEventListener('click', async () => {
      if (stopModal) {
        stopModal.scrollIntoView({ behavior: 'smooth' });
        stopModal.classList.add('ring-2', 'ring-error');
      }
      
      const confirmed = confirm('EMERGENCY ACTION: Immediately halt all running agent workflows?');
      if (confirmed) {
        try {
          const res = await fetch('/api/agent/stop', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reason: 'Emergency STOP triggered from Agent Monitor UI' })
          });
          const data = await res.json();
          showToast('EMERGENCY STOP TRIGGERED: Agent workflows halted immediately.', 'error');
          setTimeout(() => window.location.reload(), 1500);
        } catch (err) {
          showToast(`Error stopping agent: ${err.message}`, 'error');
        }
      }
    });
  }

  // Refresh Telemetry periodically
  try {
    const res = await fetch('/api/agent/status');
    const data = await res.json();
    console.log('Agent status:', data);
  } catch (e) {
    console.error(e);
  }
}
