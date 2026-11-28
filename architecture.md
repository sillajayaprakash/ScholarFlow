# Technical Architecture — ScholarFlow

**Architecture Paradigm:** Modular Local Agent System with Bounded Loop Controller & Persistent State  
**Target Environment:** Local Python environment with Streamlit Web Frontend.  
**Strict Tech Stack:** Python + Streamlit + SQLite + Gemini API + arXiv

---

## 1. System High-Level Block Diagram

```mermaid
flowchart TD
    User([User / Desktop Browser]) <--> UI[Streamlit UI Shell - 7 Approved Screens]
    UI <--> Controller[Agent Orchestrator & Safety Controller]
    
    subgraph Storage [Persistent Storage Layer]
        DB[(SQLite DB: scholarflow.db)]
        Logs[(agent_logs Table)]
    end

    subgraph CoreEngine [ScholarFlow Agent Engine]
        Controller --> Guardrails[Safety Guardrails & Kill Switch]
        Guardrails --> Scheduler[Workflow Engine / Bounded Task Loop]
        Scheduler --> ToolBox[Agent ToolBox]
    end

    subgraph ToolBox [Agent Tools]
        T1[ArXiv Client Tool]
        T2[Paper Ingestion & Deduplication Tool]
        T3[LLM Analysis & Sanitizer Tool]
        T4[Weekly Brief Generator Tool]
        T5[Reading Schedule Planner Tool]
    end

    ToolBox <--> DB
    ToolBox --> Logs
    T1 <--> ArXivAPI[ArXiv Public REST / Atom API]
    T3 <--> LLM[Gemini API / google-genai]
    T4 <--> LLM
```

---

## 2. Core Components

### 2.1 Frontend & Agent Monitor (7 Approved Screens)
- **Technology:** Streamlit (Python-first desktop SaaS dashboard, dark theme, wide canvas layout).
- **Navigation Shell:** Fixed left sidebar containing global agent status indicator (🟢 `IDLE`, 🔵 `RUNNING`, 🔴 `STOPPED`), emergency STOP button, and router for the 7 approved screens:
  1. *Dashboard:* High-level metrics, hot pre-prints, quick agent launcher, and milestone progress.
  2. *Literature Watch:* Topic query builder, arXiv category selector, bounded batch slider (1–10), and discovery feed.
  3. *Research Library:* Filterable catalog by category and status (`Discovered`, `Reading`, `Analyzed`), full-text search.
  4. *Paper Details:* AI analysis deep-dive (Summary, Method, Findings, Limitations, Actionable takeaways), prompt injection safe badge, study notes.
  5. *Reading Planner:* 3-column Kanban-style board (`To Read`, `In Progress`, `Completed`), target reading cadence calculator.
  6. *Weekly Brief:* Synthesized multi-paper intelligence archive, cross-paper comparison matrix, markdown exporter.
  7. *Agent Monitor:* Dedicated Track 3 command center with pipeline visualizer, live tool execution logs, run history, and kill switch.

### 2.2 Agent Orchestrator & Safety Controller
- Manages agent state transitions (`INIT` -> `IDLE` <-> `RUNNING` -> `STOPPED`).
- Implements an atomic **Cancellation Token / Stop Flag** checked before and after each atomic tool invocation.
- Enforces execution quotas:
  - Max loop iterations: e.g., 5 papers per run (bounded ceiling: 10).
  - Max tool execution time: e.g., 30s timeout per web request, 60s per LLM call.
  - Rate-limit delays: 3.0s polite delay between arXiv calls.
  - Retry cap: Maximum 2 retries with exponential backoff on network failures.

### 2.3 Agent Tools (ToolBox Layer)
1. **`ArxivSearchTool`**: Fetches recent papers given query keywords and categories; parses Atom XML response.
2. **`DeduplicationTool`**: Compares ArXiv IDs and normalized title hashes against SQLite records. Discards duplicates automatically.
3. **`PaperSanitizerTool`**: Strips potential prompt injection sequences (e.g., `<system>`, `Ignore all prior instructions`, fake XML tags) before passing abstracts to LLM prompts, wrapping payload strictly in `<paper_content>` boundaries.
4. **`PaperAnalysisTool`**: Invokes Gemini LLM with strict system prompts to produce structured breakdowns (Summary, Method, Findings, Limitations, Takeaways).
5. **`PlannerTool`**: Takes active library papers and computes realistic reading schedules based on page/abstract length and user reading pace.
6. **`BriefGeneratorTool`**: Collects the week's analyzed papers and prompts Gemini LLM for a high-level multi-paper synthesis digest.

### 2.4 Data Persistence Layer (SQLite)
A local, single-file relational database (`scholarflow.db`) ensuring simplicity and zero heavy infrastructure setup.

**Key Tables:**
- `papers`: `id`, `arxiv_id` (UNIQUE), `title`, `authors`, `abstract`, `published_date`, `category`, `pdf_url`, `status` (`discovered`, `reading`, `analyzed`, `archived`), `created_at`
- `analyses`: `id`, `paper_id` (FK), `summary`, `methodology`, `findings`, `limitations`, `relevance_score`, `created_at`
- `reading_plans`: `id`, `paper_id` (FK), `target_date`, `status` (`pending`, `in_progress`, `completed`), `notes`
- `weekly_briefs`: `id`, `title`, `content_markdown`, `start_date`, `end_date`, `created_at`
- `agent_logs`: `id`, `workflow_name`, `step_name`, `tool_used`, `status` (`info`, `warning`, `error`, `cancelled`), `details`, `timestamp`

---

## 3. Workflow Execution Cycle

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Streamlit Agent Monitor / Sidebar
    participant Orch as Agent Orchestrator
    participant Guard as Safety & Deduplication
    participant Ext as ArXiv API & Gemini LLM
    participant DB as SQLite DB

    User->>UI: Click "Run Discovery Sweep" or "Analyze"
    UI->>Orch: start_workflow(topic="Agentic AI", max_papers=5)
    Orch->>UI: Set State = RUNNING
    
    loop For each paper batch (bounded max = 5)
        Orch->>Guard: Check Stop Flag
        Guard-->>Orch: Flag Clear (Proceed)
        Orch->>Ext: Fetch papers via ArXiv API
        Ext-->>Orch: Raw papers list
        Orch->>Guard: Deduplicate(arxiv_id, title)
        Guard->>DB: Check existing IDs
        DB-->>Guard: Return fresh items only
        Guard-->>Orch: 2 new unique papers
        
        Orch->>Guard: Sanitize input (strip prompt injection & wrap <paper_content>)
        Guard-->>Orch: Safe payload
        Orch->>Ext: Request Gemini Analysis
        Ext-->>Orch: Structured Analysis JSON
        Orch->>DB: Insert paper & analysis
        Orch->>DB: Log tool activity to agent_logs
        Orch->>UI: Stream log update to Agent Monitor
    end
    
    Orch->>UI: Set State = IDLE (Completed)
```

---

## 4. Error Handling & Resilience
- **ArXiv Rate Limiting:** Enforce a polite 3-second delay between queries to adhere to arXiv's usage policies.
- **Malformed LLM Output:** Schema validation on LLM output; fallback to safe extraction or mark as `Analysis Failed` without crashing the agent.
- **Graceful Shutdown:** If user clicks STOP, the running thread completes the immediate write or aborts safely, leaving database transactions committed cleanly.
