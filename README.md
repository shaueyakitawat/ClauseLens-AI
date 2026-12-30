# ClauseLens AI

**Intelligent Contract Review & Policy Intelligence**

ClauseLens AI is an enterprise SaaS evaluation prototype for analyzing counterparty-proposed contracts against configurable procurement playbooks. It is built for the Zycus Product Intern (AI PM Track) take-home assignment.

> **Disclaimer:** ClauseLens AI is a simplified evaluation prototype and does not provide legal advice.

## Current Status — Phase 4 Complete (Full-Stack Enterprise Prototype)

All four phases implemented and verified:
- **Backend:** FastAPI, `google-genai==1.75.0` (`gemini-2.5-flash`), native function calling (4 allowlisted tools), document parser (TXT, PDF via lazy PyMuPDF + `pypdf`, DOCX w/ tables), policy reconciliation, independent redline validator, trust & escalation engine, immutable-offset safe redline service, audit trail, deterministic what-if simulator, and DOCX/JSON/Markdown exports.
- **Frontend:** Enterprise React + TypeScript + Tailwind UI:
  - **New Review (`/`)**: drag-and-drop PDF/DOCX/TXT upload, paste text, load sample agreement, active playbook summary, review settings
  - **Live Analysis (`/review/:reviewId`)**: real-time polling, elapsed timer, indeterminate progress bar, live chronological trace events
  - **3-Panel Review Workspace (`/review/:reviewId`)**: searchable/filterable Findings Navigator + collapsible Policy Coverage, serif Document Viewer (Original / Redlines w/ `diffWords` / Revised preview, Unicode-safe offsets), and Finding Inspector (actual vs. required table, "Why this decision?" checks, Accept/Reject/Edit/Escalate/Reset + explicit escalation override)
  - **Agent Activity Drawer & Tab**: real Gemini request/tool/token metrics & expandable safe summaries
  - **Policy Simulator Drawer**: zero-Gemini what-if threshold comparisons
  - **Playbook Page (`/playbook`)**: edit thresholds, enable/disable rules, validate via backend API, session-scoped save
  - **Exports**: downloadable `.docx` (draft + review appendix), `.json`, and `.md`
- **Verification:** `41 passed, 0 failed` backend tests, frontend `typecheck` + `vite build` green, and live end-to-end Vite-proxy review verified (`rev-d4af84cab91e`).

Pending / Known Notes:
- Visual Chrome inspection & screenshots require Chrome remote debugging (`chrome://inspect/#remote-debugging`).

## Technology Stack

- **Frontend:** React 18, Vite 6, TypeScript 5, Tailwind CSS 3, shadcn/ui-compatible components, Lucide React, React Router 6, Axios, Framer Motion
- **Backend:** Python 3, FastAPI, Uvicorn, Pydantic v2, pydantic-settings, python-dotenv, python-multipart, PyMuPDF, python-docx, httpx, pytest
- **Storage:** Lightweight thread-safe in-memory store behind `SessionStore` abstraction
- **Deployment Target:** Single-service FastAPI server serving the compiled React `frontend/dist` build

## Project Structure

```text
ClauseLens-AI/
  backend/
    app/
      api/routes/       # health, samples, playbook, reviews (501), exports (501)
      agents/           # Phase 2+ orchestrator & specialist agent stubs
      tools/            # Phase 2+ callable tool stubs
      services/         # session_store, playbook_service, and Phase 2+ stubs
      models/           # Pydantic v2 domain models and enums
      prompts/          # Phase 2+ prompt templates
      data/             # sample_contract.txt, default_playbook.json
      config.py         # Environment-backed Settings
      main.py           # FastAPI app factory + SPA static serving
    tests/              # pytest foundation tests
    requirements.txt
    .env.example
  frontend/
    src/
      components/       # ui, layout, contract, review, playbook, agent
      pages/            # LandingPage, PlaceholderPage
      services/         # Typed Axios API client
      hooks/            # useBackendStatus
      types/            # TypeScript interfaces mirroring backend models
      utils/            # Tailwind class helper
      styles/           # Design tokens & global CSS
      App.tsx
      main.tsx
    package.json
    .env.example
  docs/
    ARCHITECTURE.md
    DEBUG_LOG.md
    AI_USAGE.md
    TEST_CASES.md
  .gitignore
  README.md
```

## Development Setup

### 1. Environment Configuration

Copy the example environment files (never commit real `.env` files or API keys):

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

Phase 1 runs without setting `LLM_PROVIDER`, `LLM_API_KEY`, or `LLM_MODEL`.

### 2. Backend Setup & Startup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

If `python` resolves to the Microsoft Store stub on Windows, invoke the installed interpreter directly (e.g. `C:\Users\<user>\AppData\Local\Python\bin\python.exe -m venv .venv`).

- Backend API: http://localhost:8000
- Interactive Docs (Swagger UI): http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### 3. Frontend Setup & Startup

```powershell
cd frontend
npm install
npm run dev
```

On Windows PowerShell where script execution policies block `npm.ps1`, use `npm.cmd` instead of `npm`.

- Frontend Dev Server: http://localhost:5173 (proxies `/api` requests to `http://localhost:8000`)

### 4. Running Tests & Production Build

Backend tests:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Frontend typecheck and production build:
```powershell
cd frontend
npm run typecheck
npm run build
```

When `frontend/dist` is built, FastAPI automatically serves the compiled SPA on `/` and non-`/api` routes for single-service deployment.
