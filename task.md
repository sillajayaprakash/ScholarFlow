# Development Roadmap and Checklist — ScholarFlow

**Hackathon Timeline:** Track 3 (Autonomous AI Agents)  
**Execution Strategy:** Step-by-step modular progression. Test each tool independently before wiring into the autonomous orchestrator and UI.

---

## Phase -1: Specification & Design Approval (COMPLETED)
- [x] Create Product Requirements Document ([prd.md](prd.md)).
- [x] Create Technical Architecture Document ([architecture.md](architecture.md)).
- [x] Define Safety & Prompt Injection Rules ([rules.md](rules.md)).
- [x] Complete Google Stitch UI/UX Design & Specification for 7 Screens ([design.md](design.md)).

---

## Phase 0: Project Setup & Environment Baseline (COMPLETED)
- [x] Initialize Python virtual environment (`.venv`).
- [x] Create `requirements.txt` with vetted, lightweight packages.
- [x] Create `.env.example` and set up `.gitignore`.
- [x] Establish directory structure: `agent/`, `tools/`, `db/`, `ui/`, `services/`, `utils/`.

---

## Phase 1: Database & Data Modeling Layer (COMPLETED)
- [x] Design SQLite schema with 5 relational tables: `papers`, `analyses`, `reading_plans`, `weekly_briefs`, `agent_logs`.
- [x] Implement database modules inside `db/`: `connection.py`, `schema.py`, `init_db.py`, `repository.py`.
- [x] Create standalone test suite `tests/test_db.py` (12/12 tests passed).
- [x] Initialize production `scholarflow.db`.

---

## Phase 2: Core Agent Tools & Safety Mechanisms (COMPLETED)
- [x] **ArXiv Client Tool (`tools/arxiv_tool.py`):** Bounded search (1-10 max), 3.0s rate limiter, Pydantic validation, read-only.
- [x] **Deduplication Tool (`tools/dedup_tool.py`):** Exact arXiv ID match, normalized title match, sequence similarity ratio (preserves uncertain matches).
- [x] **Sanitizer & Prompt Injection Defense (`tools/sanitizer_tool.py`):** Adversarial pattern detector, delimiter neutralizer, structural `<paper_content>` encapsulation.
- [x] **LLM Paper Analysis Tool (`tools/analysis_tool.py`):** Gemini 2.5 structured academic breakdown, Pydantic schema validation, mockable client.
- [x] **Reading Planner Tool (`tools/planner_tool.py`):** Date & priority validation, duration estimation from abstract word counts.
- [x] **Weekly Brief Generator Tool (`tools/brief_tool.py`):** Grounded multi-paper synthesis, evidence-based methodology comparison, zero hallucinations.
- [x] **Standalone Tool Test Suite (`tests/test_tools.py`):** All 13 tests passed.

---

## Phase 3: Autonomous Orchestrator & Safety Controller (COMPLETED)
- [x] **Safety Controller (`agent/controller.py`):** Thread-safe `StopToken` cancellation mechanism, bounded limit clamping, single-run lock.
- [x] **Orchestrator Engine (`agent/orchestrator.py`):** Discovery workflow, Analysis workflow, Weekly Brief workflow, SQLite activity logging.
- [x] **Phase 3 Verification Test Suite (`tests/test_agent.py`):** All 11 tests passed.

---

## Phase 4: Original Stitch UI Restoration & Integration (COMPLETED)
- [x] Extract authoritative Stitch export (`stitch_scholarflow_research_dashboard (7).zip`).
- [x] Inspect all 7 screen HTML files, `DESIGN.md`, and layout structures:
  1. `scholarflow_dashboard`
  2. `scholarflow_literature_watch`
  3. `scholarflow_research_library`
  4. `scholarflow_paper_details`
  5. `scholarflow_reading_planner`
  6. `scholarflow_weekly_brief`
  7. `scholarflow_agent_monitor`
- [x] Deploy exact Stitch HTML screens under `web/` with 100% design fidelity (Tailwind CSS, Material Symbols Outlined, Google Fonts Inter & JetBrains Mono, precise token palette).
- [x] Implement lightweight HTTP server (`server.py`) serving the exact Stitch screens and full REST API.
- [x] Connect real actions via `web/static/app.js`:
  - [x] Sidebar navigation router across all 7 screens
  - [x] Live stats on Dashboard (`/api/stats`)
  - [x] "Run Research Scan" on Dashboard triggering `orchestrator.run_discovery_workflow`
  - [x] "Run Discovery Sweep" on Literature Watch triggering bounded arXiv search & deduplication
  - [x] Research Library list and search integration (`/api/papers`)
  - [x] Paper Details with on-demand AI analysis trigger (`/api/workflows/analysis`)
  - [x] Reading Planner integration (`/api/reading-plans`)
  - [x] Weekly Brief synthesis trigger (`/api/workflows/brief`)
  - [x] Agent Monitor telemetry, step visualizer, and live Emergency STOP Kill Switch (`/api/agent/stop`)
- [x] Test and verify all 7 routes serve HTTP 200 OK.
- [x] Verify zero regression across all 3 backend test suites (36/36 passed).

---

## Phase 5: End-to-End Testing & Verification (COMPLETED)
> *Closed PASS based on the Phase 5 reports: 117 reported regression tests passing.*
- [x] End-to-end integration test with user flows.
- [x] Adversarial prompt injection stress test.
- [x] High-volume deduplication stress test.
- [x] Verification of SQLite WAL mode under concurrent operations.

---

## Phase 6: Hackathon Polish & Submission Assets
- [ ] Refine README with clear setup instructions, architecture diagram, and track features.
- [ ] Record a 2–3 minute demo walkthrough highlighting Track 3 autonomous features and the emergency stop button.
- [ ] Clean up temporary files, test databases, and verify fresh clone setup works out-of-the-box.
