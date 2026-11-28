# Product Requirements Document (PRD) — ScholarFlow

**Project Name:** ScholarFlow  
**Hackathon Track:** Agentware Hackathon — Track 3 (Autonomous AI Agents)  
**Target User:** Students, academic researchers, and lifelong learners looking to automate literature tracking and comprehension.  
**Core Purpose:** An autonomous, safe, and bounded AI research assistant that proactively tracks arXiv papers, maintains an organized library, generates structured reading analyses, drafts weekly synthesis briefs, and schedules personalized reading milestones—all while giving the user full oversight via an Agent Monitor and kill switch.

---

## 1. Objectives & Value Proposition
- **Automate Scholarly Ingestion:** Eliminate tedious manual searches across academic repositories (e.g., arXiv).
- **Deep Academic Comprehension:** Provide standardized, objective breakdowns of complex papers (methods, findings, limitations).
- **Actionable Study Schedules:** Break down research backlogs into daily/weekly manageable reading plans.
- **Safety First (Bounded Autonomy):** Ensure autonomous background processes operate within strictly capped limits, log actions transparently, sanitize untrusted academic text, and remain immediately interruptible.

---

## 2. Target Features & Scope

### 2.1 Feature 1: Literature Watch
- Periodic or on-demand automated discovery of recent papers using query topics, keywords, and arXiv primary categories (e.g., `cs.AI`, `cs.CL`, `stat.ML`).
- Bounded batch fetching: Limits fetches to a maximum quota (e.g., top 5–10 papers per cycle) to prevent rate limits or processing explosions.
- Automated duplicate detection via ArXiv ID and canonical title hashing.

### 2.2 Feature 2: Research Library
- Centralized index of saved, reviewed, and queued papers.
- Tagging, categorical filtering (e.g., topic, status: `Discovered`, `Reading`, `Analyzed`, `Archived`), and full-text keyword search across titles and abstracts.
- Paper metadata storage: Title, Authors, Abstract, Year, Category, ArXiv URL, PDF URL, Date Added.

### 2.3 Feature 3: AI Paper Analysis
- Structured LLM-powered extraction containing:
  1. Executive Summary (1-paragraph plain-English overview)
  2. Core Methodology & Problem Formulation
  3. Key Findings & Contributions
  4. Limitations & Critical Discussion
  5. Actionable Takeaways & Relevance Rating (1–5)
- **Prompt Injection Defense:** Strict separation of untrusted paper content from system control prompts; sanitization of delimiters.

### 2.4 Feature 4: Reading Planner
- Generation of paced reading goals based on user availability (e.g., "Read 2 papers per week").
- Milestone tracking: Due dates, estimated reading time, reading status checklist, and progress indicators.

### 2.5 Feature 5: Weekly Research Brief
- Autonomous synthesis of newly discovered and analyzed papers over the past 7 days.
- Generates a digest highlighting trending research topics, breakthrough papers, methodology comparisons, and recommended next readings.

### 2.6 Feature 6: Autonomous Agent Engine & Workflows
- Autonomous workflow cycles:
  1. *Discovery Workflow:* Query arXiv -> Deduplicate -> Ingest to Library.
  2. *Analysis Workflow:* Select unanalyzed papers -> Sanitize input -> Generate structured summary -> Update Library.
  3. *Weekly Brief Workflow:* Aggregate weekly additions -> Synthesize trends -> Publish brief.
- Pre-execution validation checks (verify API health, check disk/db state).

### 2.7 Feature 7: Agent Monitor & Safety Controls
- Real-time or polled visual execution log (current task, tool invoked, timestamp, status).
- **Bounded Constraints:** Max tool calls per workflow, timeout caps (e.g., 60 seconds per paper analysis), rate limiting.
- **Emergency Stop Button (Kill Switch):** Immediately cancels ongoing tasks, halts background loops, and safely updates the agent state to `Stopped`.

---

## 3. Success Metrics & Hackathon Criteria
1. **End-to-End Reliability:** Autonomous workflows complete without unhandled exceptions or infinite loops.
2. **Safety & Oversight Compliance:** User can halt operations instantly with the STOP button; no malicious prompt injections alter agent goals.
3. **Usability & Clarity:** Clean UI where a beginner researcher can configure a search topic, watch the agent execute, and review high-quality paper summaries within 2 minutes.

---

## 4. Assumptions & Out-of-Scope (Hackathon MVP)
- **In-Scope:** ArXiv API integration via standard HTTP/Atom feeds, structured LLM prompt chains, SQLite persistent storage, modern browser frontend (e.g., Streamlit or lightweight Web UI), explicit manual/autonomous trigger toggles.
- **Out-of-Scope:** Full multi-hundred-page book OCR, paid paywalled journal integrations (IEEE/Elsevier full-text behind logins), complex multi-user permission systems. All operations run in a local single-user or lightweight client-server model.
