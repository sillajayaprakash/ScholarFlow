# UI/UX Design Plan — ScholarFlow

**Design Source & Fidelity:** Google Stitch Approved Design System  
**Approved Screen Count:** 7 Screens  
**Target Environment:** Desktop-First Dark Academic Research SaaS Web Application  
**UI Implementation Engine:** Google Stitch frontend in `web/` (sole intended final UI). Streamlit (`app.py` + `ui/`) is legacy/interim only.

> **UI direction:** The Stitch-based `web/` frontend is the sole intended final UI. Streamlit is retained temporarily as a legacy/interim UI until the Stitch UI is fully functional, tested, and approved for retirement.

---

## 1. Visual Design System & Theme Tokens

### 1.1 Color Palette & Theme Tokens
| Token Name | Hex Code | Role & Usage |
| :--- | :--- | :--- |
| `--bg-main` | `#0B0F17` | Deep dark charcoal/navy app background |
| `--bg-card` | `#131B2A` | Elevated dark card surfaces and side panels |
| `--bg-card-hover` | `#1A2438` | Subtle interaction hover state for cards & list items |
| `--border-subtle` | `#1F293D` | Crisp dividing borders and card outlines |
| `--primary-indigo` | `#6366F1` | Primary action buttons, active navigation indicators, key highlights |
| `--primary-muted` | `#4F46E5` | Muted indigo/purple secondary accents and badge fills |
| `--teal-accent` | `#14B8A6` | Active agent pulse, success metrics, verified state, completion checkmarks |
| `--warning-amber` | `#F59E0B` | In-progress reading tags, skipped duplicate warnings, rate limit alerts |
| `--danger-crimson` | `#EF4444` | STOP / Kill Switch button, prompt injection alerts, failure states |
| `--text-primary` | `#F8FAFC` | High-contrast crisp white typography for titles and metric values |
| `--text-muted` | `#94A3B8` | Compact metadata, author strings, timestamps, sub-headers |
| `--text-dim` | `#64748B` | Disabled indicators, subtle captions, placeholder hints |

### 1.2 Typography & Density Standards
- **Font Stack:** Clean academic sans-serif (`Inter`, `system-ui`, `-apple-system`, `sans-serif`) with monospace (`Fira Code`, `SF Mono`, `monospace`) for ArXiv IDs, timestamps, and execution logs.
- **Density:** High-density SaaS presentation. Low padding (8px–12px on cards), compact line-height (1.35), dense tables, and clear visual hierarchy without excessive whitespace.

---

## 2. Common Layout, Navigation & Shell Architecture

### 2.1 Fixed Left Sidebar Navigation
Streamlit `st.sidebar` persistent container configured with:
- **Brand Header:** 
  - Logo icon (`ScholarFlow` with academic sparkle/graph emblem).
  - Version & Track badge (`Track 3: Autonomous Agent`).
- **Global Agent Status & Kill Switch Card:**
  - Status Indicator: Visual pill badge with teal/crimson state (🟢 `IDLE`, 🔵 `RUNNING`, 🔴 `STOPPED`).
  - Active Workflow readout (e.g., *"Workflow: ArXiv Discovery Batch (3/5)"*).
  - **Prominent Emergency STOP Button (`st.button` with crimson styling):** Immediately triggers in-memory `stop_token.request_stop()`.
- **7-Screen Navigation Menu:**
  - Single-select radio or styled button stack navigating across:
    1. 📊 **Dashboard**
    2. 🔭 **Literature Watch**
    3. 📚 **Research Library**
    4. 📄 **Paper Details**
    5. 📅 **Reading Planner**
    6. 📰 **Weekly Brief**
    7. 🛡️ **Agent Monitor**
- **System Footer:**
  - Database status (`SQLite: Connected`), API key status (`Gemini: Configured`), active memory footprint.

### 2.2 Global Top Header (Main Canvas)
- **Top Metric / Status Strip:** Displays breadcrumb navigation, active workspace title, and persistent quick-run triggers (`Run Discovery Sweep`, `Generate Weekly Digest`).

---

## 3. Detailed Specifications for Approved 7 Screens

### 3.1 Screen 1: Dashboard
- **Role:** Central mission control summarizing research throughput, agent activity, and upcoming tasks.
- **Page Layout:**
  - **Row 1: Top Metric Cards (4-column grid via `st.columns(4)`):**
    1. *Total Papers Tracked* (Total SQLite records + weekly delta).
    2. *AI Analyzed Papers* (Count of completed deep analyses).
    3. *Reading Goals On-Track* (Pending vs completed reading items).
    4. *Agent Health & Autonomy* (Runs completed, 0 injection vulnerabilities).
  - **Row 2: Dual Main Panels (2-column layout 60% / 40%):**
    - *Left Panel (Recent Discoveries & Hot Pre-prints):* Dense card list of latest 5 papers discovered by Literature Watch with title, authors, category pills, and one-click "View Details".
    - *Right Panel (Agent Quick-Trigger & Live Health):* Workflow trigger widget (Search Topic input + Run button), mini activity log feed showing last 4 agent operations, and active stop button.
  - **Row 3: Reading Milestones & Weekly Snapshot:**
    - Visual timeline of next 3 due papers and teaser card for the latest Weekly Brief.

### 3.2 Screen 2: Literature Watch (Discovery Hub)
- **Role:** Automated and manual paper discovery engine hooked into the ArXiv API.
- **Page Layout:**
  - **Top Configuration Box (`st.container` with card border):**
    - Query input box: Keywords/Topics (e.g., `"Agentic AI Workflows"`, `"Diffusion Transformers"`).
    - ArXiv primary category multi-select: `cs.AI`, `cs.CL`, `cs.CV`, `stat.ML`, etc.
    - Bounded Batch Slider: Hard bounded from 1 to 10 (default: 5) to enforce bounded autonomy.
    - Action Buttons: `Run Discovery Now` (triggers agent loop) and `Schedule Routine Watch`.
  - **Middle Status Bar:**
    - Shows duplicate avoidance stats: e.g., *"Found 8 results: 5 ingested, 3 skipped as duplicates."*
  - **Main Discovery Feed (`st.data_editor` or styled card list):**
    - Cards displaying newly fetched papers: Title, ArXiv ID, Publication Date, Primary Category, and Abstract excerpt.
    - Batch Action Toolbar: `Analyze All Selected`, `Add All to Library`, `Clear Results`.

### 3.3 Screen 3: Research Library (Catalog & Search)
- **Role:** Filterable, searchable repository of all ingested academic literature.
- **Page Layout:**
  - **Filter & Search Toolbar:**
    - Full-text search bar (filters title, authors, abstract).
    - Status tabs / pills: `All`, `Discovered`, `Reading`, `Analyzed`, `Archived`.
    - Category dropdown & Date Range picker.
  - **Library Grid / Table:**
    - High-density table/cards showing:
      - ArXiv ID (monospace link to PDF).
      - Title & Authors.
      - Research Categories.
      - Status pill: 🔵 `Discovered`, 🟡 `Reading`, 🟢 `Analyzed`.
      - Relevance rating (1–5 stars if analyzed).
      - Action menu: `Open Full Analysis (Screen 4)`, `Add to Planner`, `Delete`.

### 3.4 Screen 4: Paper Details (AI Analysis Deep-Dive)
- **Role:** Deep comprehension viewer for an individual paper, displaying structured AI breakdowns and injection-safe metadata.
- **Page Layout:**
  - **Header Card:**
    - Paper title, author roster, publication date, primary/secondary categories.
    - External links (`View ArXiv Abstract`, `Direct PDF Download`).
    - Status management dropdown (`Reading`, `Completed`, `Archived`).
  - **AI Analysis Container (Tabbed breakdown or structured cards):**
    - **Tab 1: Executive Summary:** Clean 1-paragraph synthesis + high-level academic impact score.
    - **Tab 2: Core Methodology:** Problem formulation, architecture, mathematical formulation or dataset used.
    - **Tab 3: Key Findings & Contributions:** Bulleted empirical metrics, benchmark results, and novel claims.
    - **Tab 4: Limitations & Critique:** Explicit model constraints, negative results, computational bottlenecks, potential biases.
    - **Tab 5: Actionable Takeaways:** Practical recommendations for applying or extending this research in code.
  - **Prompt Injection Defense Verification Stamp:**
    - Security badge: *"🛡️ Verified Safe: Abstract enclosed in `<paper_content>` delimiters; 0 malicious prompt overrides detected."*
  - **Personal Reading Notes:**
    - Markdown editor for user study notes, saved directly to SQLite.

### 3.5 Screen 5: Reading Planner
- **Role:** Paced reading management and deadline tracker.
- **Page Layout:**
  - **Pacing Control Header:**
    - User pace target selector: e.g., *"Target: 2 papers per week"*.
    - Pacing progress bar: e.g., *"Week 48: 1 of 2 papers completed (50%)"*.
  - **Kanban / Tri-Column Task Board (`st.columns(3)`):**
    - **Column 1: `To Read`:** Cards with scheduled target dates, estimated reading time (e.g., 25 mins based on abstract/page length), and `Start Reading` button.
    - **Column 2: `In Progress`:** Cards currently being studied with quick-link to Paper Details and personal note preview.
    - **Column 3: `Completed`:** Checked-off papers with completion timestamps.
  - **Schedule Adjustment Widget:**
    - Date picker to reschedule reading tasks or auto-distribute queued papers evenly over the upcoming month.

### 3.6 Screen 6: Weekly Brief
- **Role:** High-level executive research intelligence synthesized across multiple papers analyzed in the preceding 7 days.
- **Page Layout:**
  - **Sidebar / Header Selector:**
    - Archive dropdown of past briefs: e.g., *"Week 47, 2026 (Nov 20 - Nov 27)"*.
    - Action button: `Synthesize New Weekly Brief Now`.
  - **Executive Digest Reader Canvas (Card with Markdown formatting):**
    - **Section 1: Weekly Synthesis Executive Summary:** High-level narrative of research movements.
    - **Section 2: Breakthroughs & Paradigm Shifts:** Grouped analysis of high-scoring papers.
    - **Section 3: Cross-Paper Methodology Matrix:** Comparative summary of models, datasets, and approaches used across tracked papers.
    - **Section 4: Open Problems & Limitations Noted:** Common weaknesses or industry hurdles identified.
    - **Section 5: Recommended Next Reading Queue:** Top 3 prioritized papers for the upcoming week.
  - **Export Toolbar:**
    - `Download Markdown (.md)` and `Copy Digest to Clipboard`.

### 3.7 Screen 7: Agent Monitor (Track 3 Autonomous Agent Hub)
- **Role:** Complete transparency, observability, safety monitoring, and emergency intervention.
- **Page Layout:**
  - **Header Safety Banner:**
    - Big Kill Switch Button: Emergency STOP (Crimson, high visual priority).
    - Status Indicator: `IDLE`, `RUNNING`, `STOPPED`, `ERROR`.
    - Safety Boundary Counters: `Current Iteration: 2 / 5 Max`, `Per-Paper Timeout: 60s`, `ArXiv Rate Limit Delay: 3.0s`.
  - **Workflow Step Visualizer (Live Progress Pipeline):**
    - Step 1: `Query ArXiv` ➡️ Step 2: `Deduplicate & Filter` ➡️ Step 3: `Sanitize Abstract` ➡️ Step 4: `LLM Synthesis` ➡️ Step 5: `Commit to SQLite`.
    - Visual status: Completed steps (Teal), Active step (Pulsing Indigo), Pending (Dim).
  - **Tool Execution Log Stream (`st.dataframe` or virtual log console):**
    - Real-time tabular log: `Timestamp`, `Workflow`, `Step`, `Tool Invoked`, `Level` (`INFO`, `WARN`, `ERROR`), `Details`.
    - Filterable by log level.
  - **Run History & Audit Trail:**
    - History of completed agent cycles with execution latency, token estimates, papers analyzed, and duplicate count.
  - **Prompt Injection Defense & Security Status:**
    - Real-time monitor showing total papers passed through the sanitizer, potential adversarial injection patterns scrubbed, and structural encapsulation verification (`<paper_content>` boundaries).

---

## 4. Streamlit Implementation Feasibility & Simplification Strategy (Legacy/Interim — Historical)

Streamlit is ideal for rapid hackathon execution. However, native Streamlit re-renders pages on input. To guarantee high performance, desktop SaaS feel, and stability:

| Stitch Design Element | Native Streamlit Capability | Feasible Approach vs Pragmatic Simplification |
| :--- | :--- | :--- |
| **Fixed Left Sidebar** | Fully Native (`st.sidebar`) | **Direct Implementation:** Use `st.sidebar` for navigation, agent state badge, and emergency STOP button. |
| **Dark Theme & Palette** | Configurable (`.streamlit/config.toml` + injected CSS) | **Direct Implementation:** Set base dark background (`#0B0F17`), card surface (`#131B2A`), and border styling via custom CSS injection (`st.markdown("<style>...", unsafe_allow_html=True)`). |
| **Multi-page Architecture** | Native (`st.navigation` or radio state controller) | **Direct Implementation:** Use session state router (`st.session_state.active_screen`) for instant switching without reloads. |
| **Kanban Drag-and-Drop (Planner)** | Not native to Streamlit without heavy JS components | **Pragmatic Simplification:** Implement as a clean 3-column responsive card layout (`st.columns(3)`) with instant "Move to In Progress" / "Mark Complete" action buttons rather than brittle custom JavaScript drag-and-drop. |
| **Interactive Modal Slide-overs** | `st.dialog` (available in modern Streamlit) | **Direct Implementation:** Use native `st.dialog` for Paper Details modal or dedicated full-page view via `st.session_state.selected_paper_id`. |
| **Real-time Pipeline Step Visualizer** | Custom complex SVG / Canvas | **Pragmatic Simplification:** Render using clean markdown badge chains or dynamic HTML flexbox row with teal active pills. |
| **Streaming Logs** | Native (`st.dataframe` or `st.empty` log container) | **Direct Implementation:** Auto-refreshing log container showing the latest 50 entries from `agent_logs` SQLite table. |

---

## 5. Reusable UI Components Architecture

1. **`AgentHeaderComponent` (`ui/components/header.py`):**
   - Displays persistent state, kill switch, and active background action.
2. **`MetricCardComponent` (`ui/components/metric_card.py`):**
   - Standardized card rendering metric title, value, delta, and icon badge.
3. **`PaperCardComponent` (`ui/components/paper_card.py`):**
   - Dense card displaying title, authors, year, category pill, status badge, and action trigger.
4. **`SafetyShieldComponent` (`ui/components/safety_badge.py`):**
   - Visual verification badge confirming prompt injection checks passed and structural boundaries enforced.
5. **`LogConsoleComponent` (`ui/components/log_console.py`):**
   - Formatted monospace stream displaying timestamps, tools, and execution results.

---

## 6. Interaction Requirements & Responsive Behavior
- **Desktop-First Optimization:** Optimized for 1280px–1920px width desktop displays with a fixed 280px left sidebar and wide content canvas (`layout="wide"`).
- **Asynchronous Agent Feedback:** When an autonomous workflow is launched, the UI must immediately reflect `RUNNING`, update the progress visualizer, and keep the STOP button active.
- **Idempotent Actions:** Reruns and filter changes in the UI must never duplicate database records or re-trigger external API calls unexpectedly.
- **Graceful Error States:** If the arXiv query yields no matches or an LLM call fails, the UI renders inline contextual recovery cards without blank screens or unhandled stack traces.
