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

ScholarFlow is a **local, single-user prototype**. It is not a production-ready or multi-user product.

Verified current state:

- Backend, SQLite layer, agent workflows, safety controller, and all seven Stitch screens are implemented and wired to real JSON endpoints.
- Authentication, Host/Origin validation, rate limiting, security headers, and an enforced Content-Security-Policy are implemented.
- A CI workflow runs the Python and JavaScript suites on `master`.
- The Stitch web UI in `web/` is the primary and intended UI. Some controls are intentionally disabled because the backend does not expose those features yet (topic management, filtering, pagination, BibTeX export, profile/settings).
- Streamlit (`app.py` + `ui/`) remains a legacy/interim UI and is not the final product UI.
- Browser runtime verification of the latest UI changes is **not yet complete**; the Chrome-specific click-delivery issue is unresolved.
- ScholarFlow is licensed under the MIT License (see `LICENSE`).

Do not treat this project as production-ready or as a fully verified end-to-end product.

## 4. Features

- **arXiv literature discovery** — bounded search using topic keywords and arXiv categories.
- **Paper deduplication** — exact arXiv ID matching, normalized title matching, and fuzzy title similarity with an “uncertain” review state.
- **AI paper analysis with Gemini** — structured summary, research problem, methodology, findings, limitations, contributions, and relevance. Requires `GEMINI_API_KEY`.
- **Research library** — local catalog with search, status filters, favorites, and paper deletion.
- **Reading planner** — scheduled reading tasks with priority, estimated duration, progress, notes, and completion tracking.
- **Weekly research brief** — grounded Markdown digest across recent papers and analyses.
- **Agent monitoring** — status, safety metrics, execution logs, and run history.
- **Safety controller** — bounded steps, paper limits, default-deny tool allowlist, persistent emergency stop, and confirmed recovery.
- **Database backup and restore** — WAL-safe online backups, verification, and atomic restore to a new file (`db/backup.py`).

Intentionally unsupported in the current build (controls are visibly disabled in the UI):

- Topic management / monitored-topic configuration.
- Library and dashboard filtering, view switching, and pagination.
- BibTeX export and per-paper notes.
- Profile, settings, and documentation pages.
- Notifications and “add item” header actions.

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
- Tailwind CSS (local build via Node; compiled `web/static/tailwind.css` is committed)
- Streamlit (legacy/interim UI only)
- Google Gemini via `google-genai`
- arXiv Atom API via `requests` and `xmltodict`
- Pydantic models and validation
- `pandas` for the legacy Streamlit monitor table
- `python-dotenv` for environment configuration
- Node.js (only needed to rebuild CSS: `npm run build:css`)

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
├─ db/                          # SQLite connection, schema, init, repository, backup
├─ tools/                       # arXiv, dedup, sanitizer, analysis, planner, brief
├─ ui/                          # Legacy Streamlit views/components
├─ web/                         # Primary Stitch frontend (7 pages)
│  └─ static/                   # api.js, app.js, per-page JS, Tailwind build
├─ tests/                       # Python (25 modules) and JavaScript (12) tests
├─ services/                    # Placeholder package
├─ utils/                       # Placeholder package
├─ package.json                 # Tailwind CSS build script
├─ tailwind.build.config.js     # Tailwind build configuration
├─ .github/workflows/test.yml   # CI: Python + JavaScript suites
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
- A Google Gemini API key for live AI analysis. Without it, discovery, briefs, library, and planner still work; AI analysis is disabled.
- Network access for arXiv and Gemini calls.
- A local SQLite database is created automatically; no separate database server is required.
- Node.js is optional and only required to rebuild the Tailwind stylesheet (`npm run build:css`).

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
- `GEMINI_TIMEOUT_MS` — optional Gemini timeout in milliseconds; defaults to `60000`.
- `DATABASE_PATH` — optional SQLite path; defaults to `scholarflow.db` in the project root.
- `SCHOLARFLOW_STATE_PATH` — optional path for the persistent emergency-stop state file. If unset, the app uses `scholarflow_state/stop.flag` under the project root.
- `SCHOLARFLOW_AUTH_MODE` — `development` (default when unset) or `required`. Any other value refuses startup.
- `SCHOLARFLOW_API_KEY` — shared secret required when `SCHOLARFLOW_AUTH_MODE=required`; sent as `Authorization: Bearer <key>`.
- `SCHOLARFLOW_HOST` — bind address; defaults to `127.0.0.1`. Non-loopback binding is refused in development mode.
- `SCHOLARFLOW_PORT` — port; defaults to `8080`. A positional argument (`python server.py 9000`) also works.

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

`server.py` defaults to `127.0.0.1:8080`. It serves the screens in `web/` and the JSON API used by `web/static/*.js`.

The Stitch web UI is the primary and intended UI. Controls backed by missing API features are visibly disabled rather than silently failing.

Authentication is disabled by default (`development` mode, loopback only). To require an API key, set `SCHOLARFLOW_AUTH_MODE=required` and `SCHOLARFLOW_API_KEY`; the UI stores the key in `sessionStorage` and prompts when a `401` is received.

### Legacy/interim UI: Streamlit

Streamlit is transitional and must not be presented as the final product UI:

```bash
streamlit run app.py
```

Streamlit will remain available only until the Stitch UI is fully functional, tested, and approved for retirement.

## 12. Testing commands

Tests are standalone `unittest` files (Python) and `node:test` files (JavaScript). Run them from the project root with the virtual environment active.

```bash
python -m unittest discover -s tests
node --test tests/test_*.js
```

CI (`.github/workflows/test.yml`) runs both commands on `master` with Python 3.12 and Node 24.

Latest verified results (2026-11-30):

- JavaScript: **250 passed, 0 failed**.
- Python: **324 passed, 0 failures, 7 errors** out of 331 tests run.
- The 7 errors are all in `tests.test_reading_plan_status` and are caused by test-isolation/import-time `DATABASE_PATH` contamination when the full suite runs in one process; that module passes 20/20 when run alone. They are not product-code failures.
- `tests.test_phase5_a` is intentionally excluded from the full run because it deletes and recreates the project-root `test_scholarflow.db`.
- A completely clean full-suite pass is **not** claimed.
- Focused migration suite: `tests/test_migrations.py` — 89 tests, all passing (isolated temporary databases only).

Tests use temporary databases and temporary stop-state paths; they do not use the production database.

## 13. Safety controls and limitations

Implemented controls:

- **Bounded workflows:** discovery, analysis, and brief workflows have step limits and bounded paper batches.
- **Paper limits:** default batch 5, absolute batch ceiling 10, session cumulative cap 50.
- **Tool allowlist:** default-deny; only approved tool names may execute.
- **Emergency stop and recovery:** a persistent stop file blocks new runs; recovery requires explicit confirmation.
- **Audit logging:** agent actions are recorded in `agent_logs`; HTTP requests emit structured JSON logs with request IDs.
- **Authentication:** optional Bearer-token auth for `/api/*` (`required` mode), constant-time key comparison.
- **Host/Origin validation:** non-loopback Host or cross-origin POST requests are rejected (421/403).
- **Rate limiting:** workflow endpoints are limited to 5 requests per 60 seconds per client IP.
- **Security headers and enforced CSP:** `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and a strict `Content-Security-Policy` (no `unsafe-inline`/`unsafe-eval`).
- **Bounded concurrency:** a bounded thread pool with a 32-handler ceiling and request draining.

Current limitations:

- The sanitizer is heuristic and can produce false positives or miss novel injection patterns.
- Cancellation is cooperative: it is checked before and after tool steps, not by forcibly killing a running call.
- Per-step timeout enforcement is incomplete. A Gemini timeout exists, but not every external call is wrapped.
- The web server binds to `127.0.0.1` by default. Non-loopback binding is refused in development mode; use a firewall or `required` auth for any shared exposure.
- Browser runtime verification of the latest UI changes is incomplete; the Chrome click-delivery issue is unresolved.
- A migration framework exists (`db/migrations.py`, `db/init_db.py`) with baseline version 1 and an **empty** migration registry; there is no released schema migration yet, and no down-migrations.
- The web UI intentionally disables features with no backend support (see Features).

## 14. UI roadmap

- The **Stitch frontend in `web/` is the sole intended UI**.
- Remaining web gaps are the intentionally unsupported controls (topic management, filtering/pagination, BibTeX export, notes, profile/settings, notifications) and the unverified browser runtime.
- **Streamlit is transitional** and will be retired only after the Stitch UI is fully verified and approved.
- No UI migration or Streamlit removal is part of this README task.

## 15. Phase 6 status (short summary)

1. Documentation and repository cleanup — done.
2. Stitch UI as the single UI — implemented; browser runtime verification outstanding.
3. Reliability hardening (timeouts, bounded concurrency, request framing) — implemented.
4. Data-integrity constraints and status consistency — partially implemented; migration framework in place with an empty registry.
5. Security hardening (escaping, Host/Origin, optional auth, CSP) — implemented.
6. Test and CI expansion — implemented; full-suite isolation defect remains.
7. Demo readiness and clean-clone verification — not yet established.

## 16. Troubleshooting

- **“GEMINI_API_KEY is missing or unconfigured”** — create `.env` from `.env.example` and set a valid key.
- **Analysis button disabled** — the app intentionally disables live analysis without a configured key.
- **`Address already in use` on port 8080** — stop the existing process or run `python server.py <port>` with a different port.
- **Database locked** — avoid running the Streamlit app and web server against the same SQLite file simultaneously; use one UI at a time.
- **Streamlit theme looks wrong** — ensure `.streamlit/config.toml` is present; it is tracked and not ignored.
- **Web screens show disabled controls** — controls such as topic management, filtering, pagination, and BibTeX export are intentionally disabled because the backend does not expose those features yet; they are not bugs.
- **Browser prompts for an API key** — `SCHOLARFLOW_AUTH_MODE=required` is set; the UI reads the key from `sessionStorage` and sends it as a Bearer token.
- **Requests rejected with 403/421** — a non-loopback `Host` or a cross-origin `POST` was sent; run on `127.0.0.1` or configure auth/origin appropriately.
- **Emergency stop remains active after restart** — recovery is deliberate. Use the confirmed recovery action in the UI/API; it is not cleared automatically.

## 17. Database Backup & Recovery

Backups use SQLite's online backup API (WAL-safe, consistent snapshots). Backups are written to `backups/` by default with timestamped names like `scholarflow-20261129T181900.db`. No automatic retention or deletion is performed; remove old backups manually.

Create a backup (Python):

```python
from db import backup
path = backup.backup_database()            # -> backups/scholarflow-<timestamp>.db
print(backup.verify_backup(path))          # (ok, errors)
```

Restore safely (creates a NEW database file; never overwrites an existing one):

```python
from db import backup
backup.restore_backup("backups/scholarflow-20261129T181900.db",
                      target_path="scholarflow.restored.db")
```

- `restore_backup` verifies the backup, restores into a temporary DB, verifies it, then atomically creates the target file.
- It refuses to overwrite an existing target and never modifies or deletes existing `-wal`/`-shm` files.
- Same-process concurrent restores to the same target are serialized; cross-process safety is not guaranteed.
- To recover the live ScholarFlow database: stop ScholarFlow, create a verified restore to a new file, then replace the live database manually only after verification.
- Limitations: local backups only; no retention cleanup; no automatic active-database replacement.

## 18. Database lifecycle and migrations

Initialization is explicit: importing `db/*` or `server.py` never creates or modifies a database. `server.py` calls `initialize_database_lifecycle()` at the start of `run_server()`; the Streamlit entry point calls it in the script body. Failures abort startup with a clear error.

Lifecycle dispatch (`db/init_db.py`):

| Classification (`db/migrations.py`) | Startup action |
|---|---|
| `fresh` (version 0, no tables) | create baseline schema + set version 1 in one transaction, then apply pending migrations |
| `legacy` (version 0, all 5 tables compatible, no FK violations) | verified online backup, then adopt version 1 |
| `partial_legacy`, `partial_legacy_unsafe`, `legacy_invalid_data` | refused (no repair) |
| `current_valid` / older supported version | run pending migrations sequentially |
| `incompatible`, `unrelated`, `corrupt`, `future` | refused |

Rules:

- Baseline version is **1** and is an adoption marker, not a registry entry. `APP_SCHEMA_VERSION` is currently **2**.
- Released migration **version 2 (`add_autonomous_settings`)** creates the `autonomous_settings` singleton table (`id = 1`, `enabled` default `0`, `topic` default `''`, `frequency_seconds` default `3600`, `status` default `'OFF'`) and inserts the disabled singleton row with `INSERT OR IGNORE`. It does not alter, delete, or rewrite existing user tables or rows. The operation is safe to re-run at the current version: the runner returns without creating another backup or duplicating the singleton row.
- Version changes are forward-only single steps (`0→1`, `N→N+1`) via `set_version`; same-version, downgrade, and skip attempts are rejected.
- Each migration runs in `BEGIN IMMEDIATE` together with its version update and pre-commit validation (`user_version` matches and schema is complete); any failure rolls back that step and aborts startup.
- Before adoption or migration of a database, a backup is reserved with exclusive creation (`backups/scholarflow-premigrate-<UTC>-<pid>[-n].db`), created via `Connection.backup`, and verified (integrity, foreign keys, schema classification, paper count). Backup failure aborts; the live database is never auto-restored, overwritten, or deleted.
- Post-commit verification failure is reported for manual recovery; no automatic restore is attempted.

### Adding a future migration (developer guide)

1. Add one entry to `MIGRATIONS` in `db/migrations.py` as `(version, name, callable)` where `callable(connection)` performs the change. Versions start at **2**, must be unique, strictly ascending, and contiguous through `APP_SCHEMA_VERSION`; bump `APP_SCHEMA_VERSION` to match.
2. The callable must be deterministic and must not commit, roll back, or manage transactions — the runner owns the transaction and calls `set_version` for you.
3. Validate the resulting state inside the operation (the runner also checks `user_version` and `schema_is_complete` before commit).
4. Test with temporary databases only (`tempfile.TemporaryDirectory`), covering success, idempotency, failure rollback, version-assignment failure, and post-migration validation failure. Never test against the project or production database.
5. Never skip versions, lower or reset `user_version`, or add a migration that cannot be rolled back by the runner.

Illustrative only (not registered):

```python
def add_example_column(connection):
    connection.execute("ALTER TABLE papers ADD COLUMN example TEXT;")

MIGRATIONS = ((2, "add_example_column", add_example_column),)
```

## 19. Hackathon demo guide

**What ScholarFlow does:** it brings literature discovery, a searchable research library, reading planning, weekly briefs, and an opt-in autonomous discovery agent into one local, single-user workflow.

**Autonomous research and safety design:** autonomous mode is **OFF by default**. The user explicitly enables it, configures a topic and interval, and can pause, resume, or disable it. Enabling does not run discovery immediately. Each autonomous run is bounded (default target 3 papers, hard cap 5), records its outcome, persists its schedule, and automatically pauses after 3 consecutive failures. An emergency stop takes priority and cannot be bypassed from the UI.

**Launch for a local demo (verified instructions):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python server.py
```

Open `http://localhost:8080`. The Stitch web UI in `web/` is the primary UI. Use a disposable `DATABASE_PATH` and `SCHOLARFLOW_STATE_PATH` for a clean demo; do not point the demo at real user data.

**Recommended demo flow:**

1. Dashboard → Literature Watch → Research Library → Reading Planner → Weekly Brief.
2. Show a manual discovery scan with a synthetic or local topic.
3. In Literature Watch, show the Autonomous Research panel: OFF → configure topic/interval → Save → Enable (SCHEDULED, no immediate run) → Pause → Resume → Disable.
4. Trigger Emergency Stop and show `STOPPED`; confirm Enable and Resume are blocked. Reload Literature Watch if the panel does not refresh on its own.
5. Close with the local-first, bounded, opt-in autonomy story.

**Demo caveat:** live Gemini and arXiv availability were **not validated** during rehearsal. Do not claim live AI analysis or live external discovery was proven. If those services are unavailable, use local/synthetic data and describe the workflow rather than presenting fabricated live results.

## 20. License

ScholarFlow is licensed under the **MIT License**. See the [`LICENSE`](LICENSE) file for the full text.