# AI Usage Log

This document records actual development work performed with the AI coding assistant across Phases 1–3 of ClauseLens AI.

## Phase 1 — Foundation, Architecture, Data Models & Scaffolding
- Scaffolded modular `backend/`, `frontend/`, and `docs/` layout, sample contract, default 7-rule playbook, Pydantic v2 models, playbook validation, foundation APIs, temporary React connectivity UI, 15 pytest tests, and docs.

## Phase 2 — Gemini-Powered Contract Intelligence Engine
- Diagnosed `backend/.env`, installed `google-genai==1.75.0` and pure-Python `pypdf==6.21.4` fallback, built `GeminiService`, version-controlled prompts, `document_parser`, allowlisted callable tools (`lookup_playbook_rules`, `evaluate_numeric_constraints`, `get_clause_evidence`, `check_policy_coverage`), `clause_extractor`, `orchestrator` (native function calling), `semantic_reviewer`, `trace_service`, and `review_service`.
- Caught and fixed the `constraint_id` schema ambiguity and `NO_CONSTRAINT` coverage filter. Expanded tests to 29 passing.

## Phase 3 — Trust Engine, Redline Validation, Human Decisions, Reconciliation & Export
- Extended `finding.py` and `review.py` backward-compatibly to separate compliance, confidence, severity, recommended action, mandatory escalation, replacement validation, human decision, and coverage vs. business resolution.
- Implemented `reconciliation_service.py` (party-aware, never blindly turns deterministic `PASS` into semantic compliance), `redline_validator.py` (target disambiguation, revised numeric re-check, unrelated number/party preservation, placeholder & commercial-term checks), enhanced `uncertainty_engine.py`, `redline_service.py` (immutable-offset descending reconstruction, overlap conflict detection, idempotent acceptance, stale-hash & mandatory-escalation HTTP `409`, audit trail), `simulator_service.py` (zero-Gemini what-if simulator), and `export_service.py` (`python-docx` draft + review appendix, JSON, Markdown).
- Wired `PATCH /api/reviews/{review_id}/findings/{finding_id}`, `GET /api/reviews/{review_id}/preview`, `POST /api/reviews/{review_id}/simulate`, and `POST /api/reviews/{review_id}/export`.
- Caught and fixed `Field(default=dict)` typo on `ReviewSummary.counts_by_confidence`, draft-flag gap on failed/unresolved reviews, and `numeric_outcome` sync after numeric attachment.
- Added offline Phase 3 regression tests (`39 passed, 0 failed`) and ran live Gemini verification (`rev-9c61603d4346`).

## Phase 4 — Enterprise Frontend, Targeted Trust Fixes & End-to-End Verification
- Applied Issue A/B backend fixes: party-scope validation on explicit Gemini `PASS` findings (`reconciliation_service.py` + `review_service.py`) and explicit vs. safety escalation tags (`uncertainty_engine.py`). Expanded pytest suite to `41 passed, 0 failed`.
- Installed `diff` and `@types/diff` for safe word-level redline diffs (`WordDiff.tsx`).
- Built complete enterprise React UI using Inter + Source Serif 4 + `#F7F8FA`/`#4F46E5` design tokens: `AppShell`, `NewReviewPage`, `PlaybookPage`, `ProcessingView`, `FindingsNavigator`, `DocumentViewer` (Unicode code-point → UTF-16 offset conversion), `FindingInspector` (with explicit escalation override panel & "Why this decision?"), `AgentActivityPanel`, `PolicySimulatorDrawer`, `ExportMenu`, and `ReviewWorkspacePage`.
- Verified `tsc --noEmit`, `vite build`, and live end-to-end Vite-proxy flow (`rev-d4af84cab91e`). Attempted Chrome browser verification; reported honestly that remote debugging was unavailable.
