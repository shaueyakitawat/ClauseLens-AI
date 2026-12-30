# Debug Log

[Review flow](ARCHITECTURE.md) · [Reproduce the tests](TEST_CASES.md#automated-backend-tests)

## A valid clause ID hid a fabricated quotation

**Reproduction.** A mocked chat response claimed that the customer owned the data. It referenced the real Section 5 identifier but supplied an invented quotation. The sample contract assigns ownership to the vendor. The API returned `GROUNDED` with a null quote.

**Diagnosis.** Quote verification discarded the invented text, but the surviving clause ID still counted as supporting evidence.

**Correction.** [Citation validation](../backend/app/services/contract_chat_service.py) checks the quoted text against the referenced clause and checks the relationship between finding and clause IDs. When every supplied citation fails, the API withholds the answer and returns `INSUFFICIENT_EVIDENCE`. A mixture of valid and invalid citations cannot receive full grounding.

**Verification.** Replaying the mocked failure returned the safe response and an empty citation list. [Regression tests](../backend/tests/test_contract_chat.py) also exercise missing quotes, mismatched references and mixed citation quality. A matching quotation establishes provenance. A reviewer still needs to check the interpretation.

The sections below retain the development history, including results from earlier revisions.

## Phase 1

### 1. Windows PowerShell `python` and `py` Resolved to Inaccessible Store Stubs
- **Problem:** `python --version` and `py --version` failed with `ApplicationFailedException`.
- **Root cause:** WindowsApps alias stubs preceded `C:\Users\zycus\AppData\Local\Python\bin\python.exe` in `PATH`.
- **Fix:** Invoked `C:\Users\zycus\AppData\Local\Python\bin\python.exe` directly to create `backend\.venv`.

### 2. PowerShell Execution Policy Blocked `npm.ps1`
- **Problem:** `npm` failed with `PSSecurityException` (`UnauthorizedAccess`).
- **Root cause:** Execution policy disallows `.ps1` wrapper scripts.
- **Fix:** Used `npm.cmd` for all npm commands.

### 3. Sandboxed Package Installation Blocked Registry DNS Resolution
- **Problem:** Sandboxed `pip install` failed resolving `pypi.org` and sandboxed `npm install` stalled.
- **Root cause:** Standard sandbox disables outbound network access.
- **Fix:** Ran only package installations and live server/API probes outside the sandbox.

### 4. Non-existent `@types/react-dom` Version Range in `frontend/package.json`
- **Problem:** `npm.cmd --prefix frontend install` failed with `ETARGET` for `@types/react-dom@^18.3.15`.
- **Fix:** Updated `@types/react` and `@types/react-dom` to `^18.3.0`.

## Phase 2

### 5. `GET /api/health` Reported `ai_provider_configured: false` After `.env` Was Added
- **Root cause:** Phase 1 uvicorn daemon cached pre-`.env` settings via `@lru_cache`.
- **Fix:** Added `GEMINI_API_KEY` fallback resolution and `ai_provider_verified` tracking, then restarted uvicorn.

### 6. PyMuPDF `_extra` DLL Failed to Load on Windows Without VC++ Redistributable
- **Root cause:** `C:\Windows\System32` lacked `vcruntime140.dll` / `msvcp140.dll` required by PyMuPDF's native `.pyd` binaries.
- **Fix:** Installed pure-Python `pypdf==6.21.4` and lazily imported `fitz` with automatic `pypdf` fallback in `document_parser.py`.

### 7. Gemini Passed Clause ID (`C001`) as `constraint_id` in First Live Tool Call
- **Root cause:** `constraint_id` lacked format guidance in the tool schema, and `orchestrator.py` only filtered `NO_RULE` (not `NO_CONSTRAINT`) from `evaluated_constraints_map`.
- **Fix:** Clarified parameter schema descriptions in `orchestrator.py`, filtered `NO_CONSTRAINT`, and returned `available_constraint_ids` from `rule_evaluator.py`. Verified by regression test `test_phase2_regression_invalid_constraint_id_not_counted_as_evaluated`.

## Phase 3

### 8. `PydanticSerializationError: Unable to serialize unknown type: <class 'type'>` on `GET /api/reviews/{id}`
- **Problem:** First Phase 3 live poll crashed with HTTP `500` when FastAPI serialized `ReviewResult`.
- **Expected behaviour:** Empty/processing `ReviewResult` serializes cleanly to JSON.
- **Observed behaviour:** `counts_by_confidence` in `ReviewSummary` held `<class 'dict'>` instead of `{}`.
- **Investigation:** Inspected `ReviewResult.model_fields` via `TypeAdapter.dump_json()` and printed `ReviewSummary().__dict__`.
- **Root cause:** Typo in `backend/app/models/review.py`: `Field(default=dict)` instead of `Field(default_factory=dict)` for `counts_by_confidence`.
- **Fix:** Changed `default=dict` to `default_factory=dict`.
- **Regression test:** Added `test_empty_review_result_serializes_to_json` in `backend/tests/test_phase3.py` (39/39 passed).

### 9. Transient Gemini HTTP 503 on `semantic_review` (`rev-4d685e5e1bce`) & Draft Flag Gap
- **Problem:** Live Phase 3 run `rev-4d685e5e1bce` completed extraction (`16/16` quotes verified) and tool calling (`PASS: 1, FAIL: 3`), then hit a transient Gemini `HTTP 503` on `semantic_review`. It correctly returned `status=FAILED` with zero fabricated findings, but `preview.is_draft` and DOCX draft banner returned `false`.
- **Root cause:** `_is_draft` / `build_review_preview` checked `unresolved_deviations` and `incomplete_checks` but did not check `review.status != COMPLETED` or `unresolved_rules > 0`.
- **Fix:** Updated draft checks in both `redline_service.py` and `export_service.py` to treat any non-`COMPLETED` review or `unresolved_rules > 0` as a draft.
- **Regression test:** Re-ran live Phase 3 review (`rev-9c61603d4346`) — completed cleanly (`preview_is_draft=true`, `docx_has_draft=true`).

### 10. `numeric_outcome` Left `None` When `numeric_evaluation` Attached After Reconciliation
- **Problem:** On `rev-9c61603d4346`, `F001`/`F002`/`F003`/`F007` had populated `numeric_evaluation` (`PASS`/`FAIL`), while `numeric_outcome` remained `None`.
- **Root cause:** `reconcile_policy_outcomes` ran in Step 5 before `review_service.py` matched and attached `numeric_evaluation` in Step 6.
- **Fix:** Populated `finding.numeric_outcome` in Step 6 whenever `num_eval` is attached and `numeric_outcome` is unset.

## Phase 4

### 11. Explicit Gemini `PASS` Skipped Party-Scope Ambiguity Validation
- **Problem:** In `reconciliation_service.py`, `_infer_party_scope_note` ran only when Gemini omitted a finding, so an explicit `COMPLIANT`/`PASS` on a liability cap without policy-specified party scope bypassed ambiguity checking.
- **Fix:** Applied `_infer_party_scope_note` to explicit `COMPLIANT` findings in `reconciliation_service.py`, updated `review_service.py` to propagate `party_scope_validation` into `unresolved_parties`, and separated `explicit_playbook_escalation` vs. `safety_escalation` vs. `optional_human_review` inside `uncertainty_engine.py`.
- **Regression test:** Added `test_explicit_gemini_pass_with_single_party_scope_surfaces_ambiguity` and `test_escalation_sources_distinguished_explicit_vs_safety` (41/41 passing) and verified live in `rev-d4af84cab91e` (`F008` `R001`: `num=PASS`, `sem=AMBIGUOUS`, `status=HUMAN_REVIEW`, `pb=True, saf=True`).

### 12. Unused Phase 1 Placeholder Pages Failed TypeScript Check After Design Token Update
- **Problem:** `tsc --noEmit` reported badge variant errors inside unused `LandingPage.tsx`.
- **Fix:** Removed obsolete `LandingPage.tsx` and `PlaceholderPage.tsx`; re-ran `typecheck` and `vite build` cleanly (`exit 0`, 1682 modules).

### 13. Browser Subagent Could Not Attach to Chrome Remote Debugging
- **Observed behaviour:** `mcp_chrome_devtools_list_pages` returned `ENOENT` for `C:\Users\zycus\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`.
- **Resolution:** Installed Playwright + Chromium locally in `backend\.venv` and completed full headless browser verification with screenshots under `docs/screenshots/`.

## Post-Phase 4 Urgent Browser Fix

### 14. Review Workspace Stuck on "Loading review session..." & Network Churn
- **Problem:** Opening `/review/:reviewId` showed `"Loading review session..."` repeatedly with network churn and `"Offline"` header indicator even though direct `http://127.0.0.1:8000` and proxied `http://127.0.0.1:5173/api/health` both returned `200 OK`.
- **Investigation:** Inspected `App.tsx`, `useBackendStatus.ts`, `ReviewWorkspacePage.tsx`, and `vite.config.ts`.
- **Root cause:**
  1. `App.tsx` passed an inline arrow `onRefreshHealth={() => void refresh()}` to `ReviewWorkspacePage`. Calling it inside `refreshAllData` updated `useBackendStatus` state, re-rendered `App`, created a new function identity, invalidated `useCallback`, re-triggered `useEffect`, and called `setLoading(true)` in an infinite loop.
  2. `useBackendStatus.ts` ran `Promise.all([fetchHealth(), fetchDefaultPlaybook()])`, marking a healthy backend `"Offline"` if `/playbook/default` failed.
  3. `ReviewWorkspacePage.tsx` coupled essential `fetchReview` with non-essential `/trace` and `/preview` calls.
  4. `vite.config.ts` proxied to `http://localhost:8000` rather than explicit IPv4 `http://127.0.0.1:8000`.
- **Fix:**
  - Exposed stable `refreshHealth` from `useBackendStatus.ts` and separated health from playbook fetches.
  - Stored `onRefreshHealth` in a ref inside `ReviewWorkspacePage.tsx`, guarded health sync to once per terminal review status, isolated `/trace` and `/preview` as non-blocking, handled `AbortController` cancellations silently, and added distinct offline/expired/timeout/AI-failure states.
  - Changed Vite proxy target to `http://127.0.0.1:8000`.
  - Added built-in `sqlite3` persistence (`SQLiteSessionStore` in `backend/.data/clauselens.db`, gitignored) so completed reviews survive backend restarts.
  - Added root `start.bat` launcher avoiding duplicate servers.
- **Regression test:** Verified via Playwright Chromium: `POLL_STABILITY: before=1 after_3s=1`, `RELOAD_OK`, `EXPIRED_STATE_OK; HEADER_STILL_ONLINE: True`, zero page errors, zero unexpected API errors.

### 15. Harsh Black Borders in Vite Dev Mode
- **Problem:** Screenshots showed harsh black borders instead of `#E5E7EB`.
- **Investigation:** Compared live `http://127.0.0.1:5173/src/styles/globals.css` against compiled `frontend/dist/assets/*.css`.
- **Root cause:** The Vite dev server started in Phase 1 cached the old Tailwind rule `* { border-color: hsl(var(--border)); }` after Phase 4 removed `--border` from `:root`. Invalid `hsl(var(--border))` caused browsers to fall back to `currentColor` (`#111827`/black).
- **Fix:** Replaced `@apply border-border;` with explicit `border-color: #e5e7eb;` in `frontend/src/styles/globals.css` and restarted the Vite dev server cleanly.
- **Regression test:** Playwright computed styles confirmed `bodyBg: rgb(247, 248, 250)`, `headerBg: rgb(255, 255, 255)`, `headerBorderBottomColor: rgb(229, 231, 235)`, and `Inter` font family.

## Reliability Correction — Policy Coverage & Targeted Recovery

### 16. `R001` Omitted on `rev-339952ac529e` (6/7 Coverage)
- **Problem:** Successive live runs fluctuated between `7/7` and `6/7` coverage; on `rev-339952ac529e`, `R001` (Limitation of Liability) disappeared from findings.
- **Investigation:** Inspected `triage_live_review.json` trace events #5, #8, #9, and #11.
- **Root cause:** `clause_extractor` accurately extracted `C003/O007` (`3 months`, `liability_cap_fees_period`) and `evaluate_numeric_constraints` returned `PASS` (`3 <= 12`). However, Gemini placed `'R001'` inside `not_applicable_rule_ids` during `semantic_review` (event #8), and `reconciliation_service.py` / `policy_coverage.py` blindly trusted that claim without checking existing evaluations or extracted obligations.
- **Fix:**
  1. Added `sanitize_not_applicable_rules` to reject any `NOT_APPLICABLE` claim when matching evaluations, extracted obligations, or contract sections exist.
  2. Added generic `find_candidate_evidence_for_rule` matching obligations/clauses and companion exclusion obligations (no hardcoded IDs, names, or values).
  3. Added Step D deterministic recovery inside `reconcile_policy_outcomes`, Step E single bounded `recover_omitted_policies` Gemini call in `review_service.py`, and Step F transparent `FindingStatus.INCOMPLETE` records (never fabricated compliance!).
  4. Added defensive list copying (`raw_findings = list(raw_findings)`) before extending with recovered findings (caught by our own regression test).
  5. Updated `policy_coverage.py`, `FindingsNavigator.tsx`, and `ReviewWorkspacePage.tsx` with explicit dispositions (`Evaluated`, `Not applicable`, `Missing info`, `Incomplete`, `Needs review`) and warning banner for any incomplete rule.
  6. Added explicit instruction in `SEMANTIC_REVIEW_SYSTEM_PROMPT` clarifying that a passing numeric clause is `COMPLIANT`, never `not_applicable`.
- **Regression tests:** Added 9 tests in `backend/tests/test_coverage_reliability.py` (`59 passed, 0 failed`). Verified live in `rev-e797349a375e`: `not_applicable_rule_ids: []`, final coverage `7/7`, `0` incomplete.

## Semantic Obligation Mapping & Tool-Argument Validation

### 17. Auto-Renewal Notice Evaluated Against Initial Contract Duration (`rev-e797349a375e`)
- **Problem:** In live review `rev-e797349a375e`, Gemini passed the `12 months` initial-term obligation to `evaluate_numeric_constraints` for `R003_C1` (non-renewal notice, `>= 30 days`) instead of the actual `10 days` non-renewal notice obligation. The backend blocked the incompatible unit comparison but surfaced a permanent `SAFETY_CHECK` mandatory escalation.
- **Root cause:**
  1. `ExtractedObligation.obligation_type` was unconstrained free text (`"general"`), so extraction/orchestration lacked canonical semantic distinction between durations and notice periods.
  2. `RuleConstraint` carried no semantic applicability metadata (`applicable_obligation_types` / `disallowed_obligation_types`), so `rule_evaluator.py` validated unit compatibility only (insufficient when two distinct obligations share `days`).
  3. `evaluate_numeric_constraints` had no semantic pre-check or deterministic single-candidate recovery, so `review_service.py` propagated `INCOMPATIBLE_UNIT` directly into permanent mandatory escalation.
  4. Extracted numbers were not independently verified against verbatim `source_quote` text for word/digit conflicts or day-qualifier mismatches.
- **Fix:**
  1. Added `backend/app/tools/obligation_types.py` with 17 canonical `ObligationType` values, alias normalization (`normalize_obligation_type`), English word-number parsing (`thirty (30) days`, `twelve (12) months`, `Net 30`, `within 45 days of receipt`), word-vs-digit conflict detection, and `verify_numeric_value_in_quote`.
  2. Extended `RuleConstraint` in `backend/app/models/playbook.py` and annotated `backend/app/data/default_playbook.json` with configuration-driven `semantic_role`, `applicable_obligation_types`, and `disallowed_obligation_types` while preserving original rule wording verbatim.
  3. Added `check_obligation_compatibility`, `find_compatible_obligations`, sibling conflict detection across distinct clauses, `OBLIGATION_MISMATCH` rejection, and safe single-verified-candidate deterministic recovery in `backend/app/tools/rule_evaluator.py`.
  4. Updated `orchestrator.py` to record `obligation_mapping_recovery` / `obligation_mapping_rejected` audit trace events, and updated `reconciliation_service.py` and `review_service.py` to prefer recovered evaluations and avoid permanent escalation when deterministic recovery succeeded.
  5. Updated `prompts/extraction.py`, `prompts/review.py`, and `playbook_lookup.py` to expose canonical obligation types and constraint applicability metadata.
  6. Updated `redline_validator.py` to pass `check_semantic_compatibility=False` on its synthetic replacement probe obligation.
- **Verification:**
  - `71 passed, 0 failed` (`backend/tests/test_obligation_mapping.py` adds 12 tests covering Cases A–J, word/digit conflicts, and day-qualifier mismatches); frontend `typecheck` and `vite build` passed (`1682` modules).
  - Single fresh live run `rev-d9b7040fbcd6` (`75.79 s`): `clause_extraction` extracted `14/14` verified obligations with exact canonical types (`O001` `INITIAL_CONTRACT_TERM=12 months`, `O002` `RENEWAL_TERM_DURATION=12 months`, `O003` `NON_RENEWAL_NOTICE_PERIOD=10 days`, `O004` `TERMINATION_FOR_CONVENIENCE_NOTICE=7 days`, `O005` `PAYMENT_DUE_PERIOD=15 days`, `O007` `LIABILITY_CAP_FEE_PERIOD=3 months`). Gemini's round-1 tool call mapped every rule cleanly (`R001→O007`, `R002→O004`, `R003→O003`, `R006→O005`) with `corrected_count=0`, `rejected_mapping_count=0`, and `{'PASS': 1, 'FAIL': 3, 'MISSING_VALUE': 1}`. The subsequent Gemini orchestration synthesis turn returned a transient `HTTP 503` after 2 retries, so `rev-d9b7040fbcd6` ended `STATUS=FAILED` with zero fabricated findings.
  - Minor remaining observation: trace event `[3] gemini_tool_orchestration` stayed in `RUNNING` status when `execute_tool_calling_session` raised `LLMServiceError` because `complete_event` lacked an exception handler around that session call.

## Resilience, Trace Cleanup & Graceful Degradation

### 18. HTTP 503 Discarded Verified Intermediate Results & Left Trace Event `RUNNING` (`rev-d9b7040fbcd6`)
- **Problem:** In `rev-d9b7040fbcd6`, `clause_extraction` (`14/14` verified obligations) and round-1 `evaluate_numeric_constraints` (`PASS: 1, FAIL: 3, MISSING_VALUE: 1`) succeeded, then Gemini returned a transient `HTTP 503` on the post-tool synthesis call after 2 retries. The entire review became `FAILED` (discarding verified deterministic results), and trace event `[3] gemini_tool_orchestration` stayed `RUNNING`.
- **Root cause:**
  1. `orchestrator.py` called `trace.complete_event(session_evt, ...)` only on the happy path (no `try/except/finally`).
  2. `review_service.py` had no `artifacts_out` sink for progressive tool results and returned `FAILED` whenever `review.findings` was empty, even when verified extraction and deterministic tool outputs already existed.
  3. `llm_service.py` classified HTTP `500`/`502`/`503`/`504` under `NETWORK_FAILURE` instead of distinct `SERVICE_UNAVAILABLE`.
- **Fix:**
  1. Added `LLMErrorCode.SERVICE_UNAVAILABLE` (retryable) in `backend/app/services/llm_service.py` to distinguish HTTP 5xx outages from DNS/network errors, rate limits (`429`), timeouts, invalid credentials (`401`/`403`), and invalid structured output.
  2. Added `TraceService.finalize_open_events(...)` in `backend/app/services/trace_service.py` to move any remaining `RUNNING`/`PENDING` events to a terminal state with duration and safe error details while keeping completed events untouched.
  3. Wrapped `execute_tool_calling_session` in `backend/app/agents/orchestrator.py` with `try/except (LLMServiceError, asyncio.CancelledError, Exception)/finally` and added `artifacts_out` so verified intermediate tool outputs survive mid-session failures.
  4. Implemented `_build_deterministic_fallback_findings` in `backend/app/services/review_service.py`: preserves verified deterministic findings tagged `DETERMINISTIC_FALLBACK` (enforcing mandatory escalation rules, zero fabricated replacements, zero auto-applied edits), marks unavailable semantic checks `INCOMPLETE` (`DETERMINISTIC_FALLBACK_INCOMPLETE`), sets `failed_stage` on `ReviewResult`, returns `PARTIAL` when meaningful verified deterministic findings exist (else `FAILED`), and calls `trace.finalize_open_events` in `except`/`finally`.
  5. Updated `frontend/src/pages/ReviewWorkspacePage.tsx` and `frontend/src/types/api.ts` with a clear amber partial-review banner showing completed checks, verified findings, incomplete policies, failed stage, safe error line, and a bounded user-initiated **Retry as new review** button (preserving the previous partial review).
- **Verification:**
  - `76 passed, 0 failed` (5 new offline simulated-failure tests in `backend/tests/test_resilience.py`); frontend `typecheck` and `vite build` passed (`1682` modules, `3.94s`).
  - Single fresh live run **`rev-2c12d3ae213d`** (`57.25 s`, `gemini-2.5-flash`, `6` API requests, `4` tool executions, `47,125` tokens): **`STATUS=COMPLETED`**, `COVERAGE=7/7`, `STUCK_RUNNING_EVENTS=[]`, `AUTO_SUGGEST=2` (`R002_C1`, `R003_C1`), `MANDATORY_ESCALATION=1` (`R006_C1` only), `REQUEST_CLARIFICATION=1` (`R007_C1`), `HUMAN_REVIEW=5` (`R001_C1` PASS w/ scope review, `R003_C2`, `R004_C1`, `R005_C1`, advisory `F009`).

## Context-Aware Redline Validation, Readiness Assessment & Cross-Clause Consistency

### 19. Blind First-Changed-Number Selection in Redline Validator & Verb Form Gap in Classifier
- **Problem:** `redline_validator.py` previously selected the first changed number matching the constraint's unit and called `evaluate_single_constraint(..., check_semantic_compatibility=False)`. When a target span contained multiple obligations sharing the same unit (e.g., termination `7 days` + payment `15 days`), raising payment to `30 days` could falsely pass termination validation. Also, `_classify_from_text` in `obligation_types.py` checked `"termination"` but not the verb `"terminate"`, causing `"Either party may terminate for convenience upon 7 days' notice"` to normalize as `UNKNOWN`.
- **Fix:**
  1. Extended `backend/app/tools/redline_validator.py` with `_local_obligation_context`, `_extract_contextual_quantities`, and `_select_obligation_quantity`, keeping `check_semantic_compatibility=True`, checking word/digit conflicts in replacements, and verifying every unrelated obligation (including same-unit obligations) is preserved unchanged. Ambiguous/multi-obligation contexts route to `REQUIRES_REVIEW`; failing target obligations return `INVALID`.
  2. Updated `_classify_from_text` in `backend/app/tools/obligation_types.py` to match both `"termination"` and `"terminate"` for convenience/cause notices.
  3. Built frontend deterministic `readinessAssessment.ts` + `ContractReadinessPanel.tsx` and `crossClauseConsistency.ts` + `CrossClauseConsistencyPanel.tsx` (renamed from `.tsx` collision with `.ts` on Windows) reusing existing `ReviewResult.extraction` with zero new backend endpoints or Gemini calls.
- **Verification:** `82 passed, 0 failed` (6 new tests in `test_context_redline_validation.py`), both frontend `.test.mjs` suites passed, `typecheck` + `vite build` passed (`1692` modules), and Playwright verified `rev-2c12d3ae213d` with `0` extra API calls and `0` console errors.

## Independent Groq Semantic Fallback & Unit Normalization

### 20. Groq Fallback Integration Bugs Caught Live (`_redact_secrets`, HTTP 413 TPM, `json_validate_failed`)
- **Problem:** Three real issues surfaced during controlled live integration testing against Groq `openai/gpt-oss-120b`:
  1. `_classify_http_status` in `groq_service.py` called `_redact_secrets` instead of `_redact_groq_secrets` (`NameError`).
  2. Sending the pretty-printed semantic prompt (`indent=2`, full Pydantic dumps) hit Groq's on-demand `8,000` TPM cap (`HTTP 413`, requested `8,337` tokens).
  3. Reasoning model `openai/gpt-oss-120b` returned `HTTP 400 json_validate_failed` with empty `failed_generation` under default reasoning/completion settings.
- **Also fixed:** `fee_reference_period` category label previously leaked into `unit` on liability cap evaluations (`3 fee_reference_period` instead of `3 months`), and `rule_evaluator.py` passed `obligation.unit` rather than `effective_unit` to `verify_numeric_value_in_quote`.
- **Fix:**
  1. Fixed `_redact_groq_secrets` typo and added `reasoning_effort: "low"`, `max_completion_tokens: 4096`, and `json_validate_failed` handling in the single `json_object` compatibility fallback (always enforcing full local Pydantic validation).
  2. Added `_build_compact_semantic_prompt` in `semantic_reviewer.py` (used exclusively for Groq fallback — minimal contract context, `separators=(",",":")`), cutting token usage to **`3,707` prompt / `6,558` total tokens**.
  3. Added `normalize_measurement_unit` in `obligation_types.py`, wired into `clause_extractor.py` and `rule_evaluator.py` (using `effective_unit` for quote verification).
  4. Added optional synthesis-failure tolerance in `orchestrator.py` so completed native Gemini tool calls survive optional post-tool synthesis outages.
- **Live Verification (`SIMULATED` Gemini 503 → REAL Groq `openai/gpt-oss-120b`):** Completed in **`4.13 s`**, `STATUS=COMPLETED`, `COVERAGE=7/7`, `0` errors, `6,558` total tokens, `8` findings all tagged `GROQ_SEMANTIC_FALLBACK`. Independent safeguards rejected an imprecise Groq quote and invalid replacement on `R003_C1` (`ev_ver=False`, `rep=INVALID`, `MANDATORY_ESCALATION` safety check) while preserving `R006_C1` playbook escalation and `R001_C1` `3 months <= 12 -> PASS`.

## Independent Repository Audit Fixes

### 21. Policy Coverage Regression After Human Decisions (`refresh_review_metrics`)
- **Problem:** Calling `refresh_review_metrics()` after an unrelated reviewer action (`ACCEPT`, `REJECT`, `EDIT`, `RESET`) invoked `check_policy_coverage(playbook, findings=review.findings)` without preserving prior `not_applicable_rule_ids` or `evaluated_constraints_map`, turning validated `NOT_APPLICABLE` rules (e.g., auto-renewal absent) into `UNEVALUATED`.
- **Fix:** Updated `refresh_review_metrics()` in `backend/app/services/review_service.py` to preserve prior `NOT_APPLICABLE` rules and evaluated constraints (while excluding genuinely `INCOMPLETE` findings so incomplete evaluations are never promoted).

### 22. Rejected Overlapping Edits Remained Active Conflicts (`build_proposed_edits`)
- **Problem:** `build_proposed_edits()` checked pairwise overlaps across all edits including `HumanDecision.REJECTED`, leaving an active overlapping conflict after one of two conflicting amendments was rejected.
- **Fix:** Skipped `HumanDecision.REJECTED` edits during active conflict detection in `backend/app/services/redline_service.py` while keeping rejected edits in `proposed_edits`/audit history and keeping underlying policy deviations unresolved. `ACCEPTED` vs `PENDING` conflicts remain active, two `ACCEPTED` overlaps remain blocked, and `RESET` restores conflict detection.

### 23. Escalation Override Notes Enforced on Backend (`apply_human_decision`)
- **Fix:** Required non-empty `reviewer_notes` on `ACCEPT` with `confirm_escalation_override=true` for mandatory-escalation findings in `backend/app/services/redline_service.py` (HTTP `409`, `ESCALATION_OVERRIDE_NOTES_REQUIRED`). Updated existing override fixtures in `test_phase3.py` and added 3 regression tests in `backend/tests/test_audit_fixes.py` (`95 passed, 0 failed`).
