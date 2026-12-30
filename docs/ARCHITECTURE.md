# ClauseLens AI — Architecture

## Overview

ClauseLens AI is a modular, single-service enterprise contract review application separating deterministic policy validation from Gemini-driven semantic extraction, native tool calling, and legal-risk analysis.

- **Development Mode:** React/Vite dev server (`:5173`) proxying `/api/*` to FastAPI (`:8000`).
- **Deployment Mode:** FastAPI serves the compiled React bundle from `frontend/dist` alongside `/api/*` (unknown `/api/*` routes still return JSON `404`).

## Implemented Phase 2 End-to-End Pipeline

```mermaid
flowchart TD
    In["Contract Input<br/>(Text / TXT / PDF / DOCX)"] --> Parse["document_parser<br/>(PyMuPDF lazy + pypdf fallback,<br/>python-docx w/ tables, offsets)"]
    Parse --> Extract["clause_extractor Agent<br/>(Gemini Structured Output)"]
    Extract --> QuoteVerify1["evidence_validator<br/>(Python quote & offset match)"]
    QuoteVerify1 --> Orch["orchestrator Agent<br/>(Native Gemini Function Calling,<br/>max 4 rounds, strict allowlist)"]
    Orch --> T1["lookup_playbook_rules<br/>(Session-bound active playbook)"]
    Orch --> T2["evaluate_numeric_constraints<br/>(Server-side thresholds only)"]
    Orch --> T3["get_clause_evidence<br/>(Active document only)"]
    Orch --> T4["check_policy_coverage<br/>(Constraint-level tracking)"]
    T1 & T2 & T3 & T4 --> Semantic["semantic_reviewer Agent<br/>(Batched findings & replacement prose)"]
    Semantic --> Redline["redline_generator<br/>(Vague-advice filter & target check)"]
    Redline --> DetCheck["Deterministic Consistency Check<br/>(Flags model vs. tool contradictions)"]
    DetCheck --> Uncert["uncertainty_engine<br/>(Confidence vs. Severity vs. Escalation)"]
    Uncert --> Cov["Independent check_policy_coverage"]
    Cov --> Trace["TraceService + SessionStore<br/>(Real chronological events & tokens)"]
```

## Model-Controlled vs. Backend-Controlled Steps

- **Model-Controlled (`GEMINI_REQUESTED` / structured agents):**
  - Factual extraction of parties, obligations, units, conditions, and ambiguity notes.
  - Deciding which allowlisted internal tools to invoke and with what arguments during the bounded orchestration loop.
  - Semantic legal interpretation of mutual vs. unilateral rights, ownership, secondary data use, jurisdiction neutrality, missing conditions, and drafting concrete replacement prose.
- **Backend-Controlled (`DETERMINISTIC_VALIDATOR` / `ORCHESTRATOR` / `FALLBACK`):**
  - Document parsing, file-size/type enforcement, `OCR_REQUIRED` rejection, and original-text offset segmentation.
  - Source quotation verification (`verify_source_quote`) — LLM-invented offsets are never trusted.
  - Authoritative playbook lookup (bound server-side; disabled rules excluded) and deterministic numeric evaluation (`gte`, `lte`, `eq`, `required`) with no silent unit conversions (`business_days` vs `calendar_days`).
  - Tool allowlist enforcement (unknown tool names blocked and logged).
  - Contradiction detection between Gemini findings and deterministic tool results.
  - Final `confidence_level` (`HIGH` / `MEDIUM` / `LOW` / `UNDETERMINED`) and three separate flags: `finding_reliable`, `suggested_action_permitted`, `human_approval_mandatory`.
  - Policy coverage accounting, deduplication, and summary metric computation.
  - Explicit `FALLBACK` trace marking if Gemini fails to invoke `lookup_playbook_rules`.

## Security & Reliability Guarantees

- `LLM_API_KEY` (with optional `GEMINI_API_KEY` fallback) remains strictly server-side and is redacted from error strings and logs.
- Contract text is wrapped and treated strictly as **untrusted document data** across all prompts.
- Transient provider errors (`RATE_LIMIT`, `TIMEOUT`, `NETWORK_FAILURE`) retry at most 2 times with exponential backoff; invalid credentials and unsupported models fail fast.
- Missing configuration, timeouts, or schema errors return explicit `FAILED` / `PARTIAL` review states — never silent compliance.
- Execution traces record only safe factual summaries, durations, execution sources, and actual API token usage — never private chain-of-thought.

## Current Limitations (Addressed in Phase 3)

- `PATCH /api/reviews/{review_id}/findings/{finding_id}` and `POST /api/reviews/{review_id}/export` remain HTTP `501` placeholders until Phase 3.
- Scanned image-only PDFs return `OCR_REQUIRED` (`HTTP 422`); OCR is out of scope.
- PyMuPDF native DLLs require the Windows Visual C++ Redistributable; when absent, pure-Python `pypdf` is used automatically.
- Session state is in-memory behind `SessionStore` (resets on backend restart).
- Frontend remains the Phase 1 foundation connectivity UI until Phase 3 builds the full redline & trace workspace.
