# ScholarFlow

ScholarFlow is a local, single-user research assistant that discovers academic pre-prints from arXiv, stores them in a searchable library, generates structured AI analyses with Google Gemini, plans reading tasks, synthesizes weekly research briefs, and exposes agent activity through a safety monitor.

## 1. Project title and short description

**ScholarFlow** — a bounded, observable literature research and study agent for students and researchers.

## 2. Project overview and problem it solves

Keeping up with academic pre-prints is time-consuming. ScholarFlow automates the repetitive parts of literature review:

- searching arXiv for a topic,
- removing duplicate papers,
- saving papers and metadata locally,
- producing structured AI breakdowns of paper abstracts,
- scheduling reading tasks,
- generating a weekly synthesis brief,
- recording every agent action so execution is transparent and interruptible.

The project is designed for local, single-user use. It is not a multi-user service.

## 3. Current project status

ScholarFlow is an **honest prototype**, not a production-ready product.

- The backend, SQLite layer, agent workflows, and safety controller are implemented.
- The reported regression suite contains 117 passing tests across nine test files.
- The intended final UI is the Stitch-designed frontend in `web/`.
- The Stitch web UI is **not fully functional yet**: several screens and actions are static or only partially bound to the backend.
- Streamlit remains as a transitional/interim UI and is not the final product UI.
- There is no authentication, no CI pipeline, no deterministic concurrency-race proof, and no enforced per-step timeout.
- No license has been defined yet.

Do not treat this project as production-ready or as a fully verified end-to-end product.

## 4. Features

- **arXiv literature discovery** — bounded search using topic keywords and arXiv categories.
- **Paper deduplication** — exact arXiv ID matching, normalized title matching, and fuzzy title similarity with an “uncertain” review state.
- **AI paper analysis with Gemini** — structured summary, research problem, methodology, findings, limitations, contributions, and relevance.
- **Research library** — local catalog with search, status filters, favorites, and paper deletion.
- **Reading planner** — scheduled reading tasks with priority, estimated duration, progress, and completion tracking.
- **Weekly research brief** — grounded Markdown digest across recent papers and analyses.
- **Agent monitoring** — status, safety metrics, execution logs, and run history.
- **Safety controller** — bounded steps, paper limits, default-deny tool allowlist, persistent emergency stop, and confirmed recovery.

## 5. Architecture overview

ScholarFlow has five layers:

1. **Frontend (primary):** the Stitch-designed static screens in `web/`, served by `server.py`.
2. **Server/API:** `server.py` serves `web/` and exposes JSON endpoints for stats, papers, reading plans, briefs, agent status, workflows, stop, and recovery.
3. **Agent:** `agent/controller.py` enforces safety limits; `agent/orchestrator.py` runs discovery, analysis, and weekly-brief workflows.
4. **Tools:** `tools/` contains arXiv search, deduplication, sanitization, Gemini analysis, reading planner, and brief generation.
5. **Storage:** SQLite (`scholarflow.db`) with `papers`, `analyses`, `reading_plans`, `weekly_briefs`, and `agent_logs` tables.

Streamlit (`app.py` + `ui/`) is a legacy/interim frontend. It is not the intended final UI.

## 6. Technology stack

- Python (verified with Python 3.14.3 in the existing `.venv`)
- SQLite with WAL mode and foreign-key enforcement
- `server.py` using Python’s standard-library HTTP server
- Streamlit (legacy/interim UI only)
- Google Gemini via `google-genai`
- arXiv Atom API via `requests` and `xmltodict`
- Pydantic models and validation
- `pandas` for the legacy Streamlit monitor table
- `python-dotenv` for environment configuration

## 7. Project structure

```text
ScholarFlow/
├─ app.py                       # Legacy/interim Streamlit entry point
├─ server.py                    # Primary Stitch web server + REST API
├─ requirements.txt
├─ .env.example
├─ .gitignore
├─ .streamlit/config.toml       # Legacy Streamlit theme/server config
├─ agent/                       # Safety controller and orchestrator
├─ db/                          # SQLite connection, schema, init, repository
├─ tools/                       # arXiv, dedup, sanitizer, analysis, planner, brief
├─ ui/                          # Legacy Streamlit views/components
├─ web/                         # Primary Stitch frontend + static/app.js
├─ tests/                       # Backend regression tests
├─ services/                    # Placeholder package
├─ utils/                       # Placeholder package
├─ architecture.md
├─ design.md
├─ prd.md
├─ rules.md
├─ task.md
├─ memory.md
├─ PHASE5_REPORT.md
└─ README.md
```

## 8. Prerequisites

- Python. The existing environment is verified with **Python 3.14.3**. Other Python versions have not been verified and are not claimed as supported.
- A Google Gemini API key for live AI analysis.
- Network access for arXiv and Gemini calls.
- A local SQLite database is created automatically; no separate database server is required.

## 9. Installation instructions

Use a placeholder repository URL; replace it with the actual remote when available.

```bash
git clone <repository-url>
cd ScholarFlow
```

Create and activate a virtual environment.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

## 10. Environment configuration

Copy the example file and edit it:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Supported variables:

- `GEMINI_API_KEY` — required for live Gemini analysis. Without a valid key, analysis is disabled.
- `GEMINI_MODEL` — optional Gemini model name; defaults to `gemini-2.5-flash` in code.
- `DATABASE_PATH` — optional SQLite path; defaults to `scholarflow.db` in the project root.
- `SCHOLARFLOW_STATE_PATH` — optional path for the persistent emergency-stop state file. If unset, the app uses `scholarflow_state/stop.flag` under the project root.

Do not commit `.env`. It is ignored by `.gitignore`.

## 11. Running the application

### Primary UI: Stitch web frontend

Run the web server from the project root:

```bash
python server.py
```

Then open:

```text
http://localhost:8080
```

`server.py` defaults to port `8080`. It serves the screens in `web/` and the JSON API used by `web/static/app.js`.

The Stitch web UI is the intended final UI, but it is currently incomplete. Some screens and actions are static or only partially wired.

### Legacy/interim UI: Streamlit

Streamlit is transitional and must not be presented as the final product UI:

```bash
streamlit run app.py
```

Streamlit will remain available only until the Stitch UI is fully functional, tested, and approved for retirement.

## 12. Testing commands

The tests are standalone `unittest` files. Run them from the project root with the virtual environment active.

```bash
python tests/test_agent.py
python tests/test_phase5_a.py
python tests/test_phase5_b.py
python tests/test_phase5_c.py
python tests/test_phase5_d.py
python tests/test_phase5_e.py
python tests/test_phase5_f.py
python tests/test_db.py
python tests/test_tools.py
```

The reported Phase 5 regression total is 117 tests across these nine files. Tests use temporary databases and temporary stop-state paths; they do not use the production database.

## 13. Safety controls and limitations

Implemented controls:

- **Bounded workflows:** discovery, analysis, and brief workflows have step limits and bounded paper batches.
- **Paper limits:** default batch 5, absolute batch ceiling 10, session cumulative cap 50.
- **Tool allowlist:** default-deny; only approved tool names may execute.
- **Emergency stop and recovery:** a persistent stop file blocks new runs; recovery requires explicit confirmation.
- **Audit logging:** agent actions are recorded in `agent_logs`.

Current limitations:

- The sanitizer is heuristic and can produce false positives or miss novel injection patterns.
- Cancellation is cooperative: it is checked before and after tool steps, not by forcibly killing a running call.
- Per-step timeout enforcement is incomplete. A timeout constant exists, but it is not consistently enforced around every external call.
- There is no authentication or authorization on the web server or API.
- The web server binds to `0.0.0.0` by default; use localhost or a firewall for local demos.
- The web UI is not fully functional and contains static demo content on some screens.

## 14. UI roadmap

- The **Stitch frontend in `web/` is the sole intended UI**.
- Current web gaps include incomplete library rendering, incomplete planner actions, incomplete paper-details population, and static demo metrics.
- **Streamlit is transitional** and will be retired only after the Stitch UI is fully functional, tested, and approved.
- No UI migration or Streamlit removal is part of this README task.

## 15. Phase 6 roadmap (short summary)

1. Documentation and repository cleanup.
2. Complete and verify the Stitch UI as the single UI.
3. Reliability hardening: timeouts, retries, non-blocking execution, safe concurrency.
4. Data-integrity constraints and status consistency.
5. Security hardening: HTML escaping, CORS/exposure, optional auth.
6. Test and CI expansion, including API/UI smoke tests.
7. Demo readiness and clean-clone verification.

## 16. Troubleshooting

- **“GEMINI_API_KEY is missing or unconfigured”** — create `.env` from `.env.example` and set a valid key.
- **Analysis button disabled** — the app intentionally disables live analysis without a configured key.
- **`Address already in use` on port 8080** — stop the existing process or run `python server.py <port>` with a different port.
- **Database locked** — avoid running the Streamlit app and web server against the same SQLite file simultaneously; use one UI at a time.
- **Streamlit theme looks wrong** — ensure `.streamlit/config.toml` is present; it is tracked and not ignored.
- **Web screens show static demo values** — the Stitch UI is still incomplete; use the API or Streamlit for real data until migration is finished.
- **Emergency stop remains active after restart** — recovery is deliberate. Use the confirmed recovery action in the UI/API; it is not cleared automatically.

## 17. License

No license has been defined yet. Do not assume reuse or redistribution rights until a license is added.