# Persistent Project Notes — ScholarFlow

**Current Project State:** Phase 5 closed PASS (117 reported tests); Phase 6.1 documentation/repository cleanup in progress  
**Hackathon Target:** Agentware Hackathon — Track 3 (Autonomous AI Agents)  
**UI/UX Source of Truth:** Google Stitch Export (`stitch_scholarflow_research_dashboard (7).zip`)  
**Next Immediate Task:** Phase 6.1 documentation/repository cleanup; then Phase 6.2 Stitch UI completion

---

## 1. Locked Tech Stack & Architecture
- **Backend Core:** Python 3.14 (Virtual Environment `.venv`)
- **Database / State:** SQLite (`scholarflow.db` with WAL mode and PRAGMA foreign_keys = ON)
- **Autonomous Engine:** ScholarOrchestrator + SafetyController with thread-safe StopToken
- **LLM Reasoning & Synthesis:** Gemini API (`google-genai` SDK, `gemini-2.5-flash`)
- **Academic Paper Feed:** ArXiv Public Atom/REST API
- **Frontend / UI:** 100% Original Stitch UI (Tailwind CSS, Inter & JetBrains Mono, Material Symbols) served via `server.py` and dynamic integration via `web/static/app.js`

---

## 2. Restored Stitch Screens & Functional Bindings

| Screen | Source HTML | Backend Integration & Actions |
| :--- | :--- | :--- |
| **1. Dashboard** | `web/dashboard.html` | Real library metrics (`/api/stats`), "Run Research Scan" triggers bounded arXiv discovery, active heartbeat telemetry, search shortcut. |
| **2. Literature Watch** | `web/literature_watch.html` | Topic input & category filters, "Run Discovery Sweep" triggers bounded discovery, deduplication against SQLite, direct PDF access. |
| **3. Research Library** | `web/research_library.html` | Real-time paper search, category badges, star/unstar toggle, click-through to Paper Details. |
| **4. Paper Details** | `web/paper_details.html` | Abstract viewer, security `<paper_content>` verification badge, on-demand Gemini AI analysis breakdown, personal study notes. |
| **5. Reading Planner** | `web/reading_planner.html` | Study cadence progress bar, reading schedule tasks, priority badges, completion advancement. |
| **6. Weekly Brief** | `web/weekly_brief.html` | "Synthesize Brief" button, archive selector, formatted Markdown reader, cross-paper comparison matrix. |
| **7. Agent Monitor** | `web/agent_monitor.html` | Real-time agent status, active pipeline step visualizer, safety limit metrics, real `agent_logs` telemetry, and **STOP AGENT** Emergency Kill Switch calling `controller.emergency_stop()`. |

---

## 3. Test Verification Matrix
Phase 5 closure reports **117 passing tests** across nine suites. These are reported results from `PHASE5_REPORT.md`; they were not independently rerun during this documentation cleanup.

- `tests/test_agent.py`: 11
- `tests/test_phase5_a.py`: 3
- `tests/test_phase5_b.py`: 1
- `tests/test_phase5_c.py`: 15
- `tests/test_phase5_d.py`: 25
- `tests/test_phase5_e.py`: 17
- `tests/test_phase5_f.py`: 20
- `tests/test_db.py`: 12
- `tests/test_tools.py`: 13
- **Total:** **117/117 reported passing.**
- **Source:** `PHASE5_REPORT.md`.

Earlier baseline (historical): 36/36 backend tests passing and all 7 Stitch routes serving HTTP 200.

---

## 4. Current Blockers & Next Immediate Step
- **Current State:** Phase 5 closed PASS; 117 tests reported passing. The Stitch `web/` frontend is the sole intended final UI; Streamlit remains legacy/interim.
- **Next Task:** Phase 6.1 documentation and repository cleanup, then Phase 6.2 Stitch UI completion.
