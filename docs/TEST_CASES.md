# Test Cases & Verification Results

These are development observations, not a CI run on every commit. Review IDs refer to the development SQLite database. For a fresh clone, follow the [setup instructions](../README.md#run-locally). The offline tests do not need a provider key.

## Reproducing the frontend checks

From `frontend/` after `npm ci` run the following commands.

```bash
node src/components/intelligence/intelligenceMetrics.test.mjs
node src/components/intelligence/readinessAndConsistency.test.mjs
npm run typecheck
npm run build
```

## Sample review checks

Use the supplied agreement with the original playbook. Check the evidence and decision for each obligation rather than relying on fixed finding IDs or ordering.

| Change to test | Expected observation |
| --- | --- |
| Set termination notice to 30 days while leaving renewal notice at 10 days | Termination meets the inclusive boundary. Renewal still falls short. |
| Keep Net 15 in the contract and simulate a threshold of 15 days | The simulated comparison passes. The saved review retains its original payment escalation. |
| Change a payment value while leaving an insufficient termination notice unchanged | The termination amendment must not be verified as a correction. |
| Remove the numeric notice period and use ambiguous wording | No invented number or automatic approval. |
| Compare the vendor liability cap with the written maximum | Keep the arithmetic separate from unresolved party scope. |

## Automated Backend Tests

Run from `backend/` with the virtual environment activated after [installing dependencies](../README.md#run-locally). No provider keys are needed.

```bash
python -m pytest -q
```

For a focused check of the notice-period mix-up, escalation policy and citation validation, run this subset. It passed all 29 tests on revision `61b5681`.

```bash
python -m pytest -q tests/test_obligation_mapping.py tests/test_escalation_triage.py tests/test_contract_chat.py
```

**104 passed, 0 failed** on [revision 61b5681](https://github.com/shaueyakitawat/ClauseLens-AI/commit/61b5681e52986e7e1346a03d3c2c27739f12ce74). The independent run used Python 3.12. Python 3.11 syntax was checked separately. Warning counts vary by dependency version.

- Phase 1–3 tests: `42` passed
- Escalation triage tests (`test_escalation_triage.py`): `8` passed
- Coverage reconciliation & recovery reliability tests (`test_coverage_reliability.py`): `9` passed
- Semantic obligation mapping, tool validation & quote verification tests (`test_obligation_mapping.py`, Cases A–J + word/digit & qualifier checks): `12` passed
- Offline resilience, trace cleanup, error normalization & graceful degradation tests (`test_resilience.py`): `5` passed
- Context-aware redline validation tests (`test_context_redline_validation.py`): `6` passed
- Groq semantic fallback, synthesis tolerance & unit normalization tests (`test_groq_fallback.py`, covering cases 1–14): `10` test functions passed
- Audit regression fixes (`test_audit_fixes.py`: coverage preservation across decisions, rejected overlap cleanup, escalation override notes): `3` passed
- [Chat tests](../backend/tests/test_contract_chat.py) cover nine cases including provider failure, review immutability, fabricated quotations, mismatched sources and mixed citation quality.

## Controlled Live Groq Fallback Integration Test (Gemini 503 SIMULATED)

- **Groq connectivity (`GET /models`):** Connected, `openai/gpt-oss-120b` available (`11` models listed).
- **Result:** `STATUS=COMPLETED` in **`4.13 s`**, `COVERAGE=7/7`, `0` incomplete, `0` errors.
- **Tokens:** `3,707` input + `2,851` output = **`6,558` total tokens** (`1` Groq API request).
- **Validation proof:** Independent validators caught Groq's unverified quote & invalid replacement on `R003_C1` (`ev_ver=False`, `rep=INVALID`, safety `MANDATORY_ESCALATION`), verified `R002_C1` (`AUTO_SUGGEST`) and `R006_C1` (`MANDATORY_ESCALATION`, `PLAYBOOK_POLICY`), and normalized `R001_C1` to `3 months <= 12 -> PASS`.

## Readiness & Cross-Clause Consistency Verification (`rev-2c12d3ae213d`)

- **Frontend unit tests (`node` + `esbuild`):** `intelligenceMetrics.test.mjs` and `readinessAndConsistency.test.mjs` both passed (covers cases 4–13: mandatory escalation, accepted-but-unverified, partial analysis, rejected suggestion, verified resolution, conflicting notice periods, identical-unit unrelated obligations, distinct triggers, distinct parties, opposing `DATA_OWNERSHIP`, and unverified evidence).
- **Frontend build:** `tsc --noEmit` and `tsc -b && vite build` passed (`exit 0`, `1692` modules, `9.86s`).
- **Playwright Chromium (0 extra API/Gemini calls):** `READINESS_AND_CONSISTENCY_VISIBLE=True`, `EXPAND_REMAINING_BLOCKERS=True`, `READINESS_NAV_TO_F005=True`, `H_OVERFLOW[1366x768]=False`, `H_OVERFLOW[1440x900]=False`, `CONSOLE_ERRORS=[]`, `PAGE_ERRORS=[]`.
- **Additional screenshots:** `12_readiness_and_consistency.png`, `13_cross_clause_consistency.png`.

## Recorded Live Gemini Verification (`rev-2c12d3ae213d`)

- **Status:** `COMPLETED` (`57.25 s`, `gemini-2.5-flash`, `6` API requests, `4` tool executions, `47,125` tokens, `0` errors, `0` stuck `RUNNING` events)
- **Coverage:** `7/7` evaluated (`0` partial, `0` unevaluated, `0` incomplete)
- **Summary:** `9` findings — `AUTO_SUGGEST=2` (`R002_C1`, `R003_C1`), `MANDATORY_ESCALATION=1` (`R006_C1` only), `REQUEST_CLARIFICATION=1` (`R007_C1`), `HUMAN_REVIEW=5` (`R001_C1` numeric `PASS` w/ scope review, `R003_C2`, `R004_C1`, `R005_C1`, advisory `F009`)
- **Numeric comparisons:** `R001_C1→O007` (`3 months <= 12 months` `PASS`), `R002_C1→O004` (`7 days >= 30 days` `FAIL`), `R003_C1→O003` (`10 days >= 30 days` `FAIL`), `R006_C1→O005` (`15 days >= 30 days` `FAIL`)

## Prior Failed Live Run (`rev-d9b7040fbcd6`)

- **Extraction:** `14/14` obligations extracted with `14/14` verbatim verified quotes and `0` numeric conflicts (`O001` `INITIAL_CONTRACT_TERM=12 months`, `O002` `RENEWAL_TERM_DURATION=12 months`, `O003` `NON_RENEWAL_NOTICE_PERIOD=10 days`, `O004` `TERMINATION_FOR_CONVENIENCE_NOTICE=7 days`, `O005` `PAYMENT_DUE_PERIOD=15 days`, `O006` `LATE_PAYMENT_INTEREST=2 percent`, `O007` `LIABILITY_CAP_FEE_PERIOD=3 months`).
- **Round-1 Tool Call (`evaluate_numeric_constraints`):** `R001→O007` (`PASS`), `R002→O004` (`FAIL`), `R003→O003` (`R003_C1`: `FAIL`, `R003_C2`: `MISSING_VALUE`), `R006→O005` (`FAIL`) — `corrected_count=0`, `rejected_mapping_count=0`.
- **Final status:** `FAILED` (`75.79 s`) due to a transient Gemini `HTTP 503` (`NETWORK_FAILURE`) after 2 retries on the post-tool synthesis request; zero fabricated findings produced. (Not retried to avoid extra API calls.)

## Frontend Build Verification

- `npm.cmd --prefix frontend run typecheck` → PASSED (`exit 0`)
- `npm.cmd --prefix frontend run build` → PASSED (`exit 0`, `1682` modules, `dist/` built in `5.04s`)

## Real Browser E2E Verification (Playwright Chromium v1260)

Tested against live Vite (`http://127.0.0.1:5173`) + FastAPI w/ SQLite (`http://127.0.0.1:8000`) using persisted live review `rev-d4af84cab91e` (zero extra Gemini calls):

| Check | Result |
|---|---|
| Computed CSS (`bodyBg`, `headerBg`, `headerBorderBottomColor`, `bodyFont`) | PASSED (`rgb(247,248,250)`, `rgb(255,255,255)`, `rgb(229,231,235)`, `Inter`) |
| Homepage + Load sample agreement (`1366x768`) | PASSED (`H_OVERFLOW: False`) |
| Playbook page (`R001`–`R007`) | PASSED |
| Review Workspace load & poll stability | PASSED (`POLL_STABILITY: before=1 after_3s=1`, no loop) |
| Workspace horizontal overflow (`1366x768` & `1440x900`) | PASSED (`False` on both) |
| Redlines word-level diff view | PASSED |
| Revised document preview tab | PASSED |
| Agent Activity drawer (`gemini-2.5-flash`, `30 s`, `5` req, `4` tool calls, `39,736` tok) | PASSED |
| Policy Simulator (`R006_C1` `30 → 15` days) | PASSED (`FAIL → PASS`) |
| DOCX export download | PASSED (`vendor_services_agreement_rev-d4af84cab91e.docx`, `37,935` bytes) |
| Page reload persistence (SQLite) | PASSED (`RELOAD_OK`) |
| Invalid review ID (`rev-expired-check-999`) | PASSED (expired message shown, header stayed online) |
| Console / Page / Unexpected API errors | `0` page errors, `0` unexpected API errors (only intentional 404 probe) |

## Captured Screenshots (`docs/screenshots/`)

- `01_new_review.png`
- `02_playbook.png`
- `03_review_workspace.png`
- `04_redlines_view.png`
- `05_revised_preview.png`
- `06_agent_activity.png`
- `07_policy_simulator.png`
- `08_expired_state.png`
- `09_mandatory_escalation_payment.png`
- `10_contract_intelligence.png`
- `11_contract_risk_map.png`

## Contract Intelligence Workspace Verification (`rev-2c12d3ae213d`)

- **Pure TS unit tests (`intelligenceMetrics.ts` via Node + esbuild):** `ALL_INTELLIGENCE_METRICS_TESTS_PASSED=true` (zero denominators → `N/A`, accepted ≠ resolved, missing/unlocated section grouping, filters, newly introduced terms, unverified replacements, unresolved questions, deterministic top-3 priorities).
- **Frontend typecheck & build:** `tsc --noEmit` and `tsc -b && vite build` passed (`exit 0`, `1688` modules, `4.26s`).
- **Backend pytest:** `76 passed, 0 failed` (`6.19s`).
- **Playwright Chromium verification (zero extra Gemini calls):**
  - `API_CALLS_ON_INTELLIGENCE_TAB`: `0` (reuses existing `ReviewWorkspacePage` state).
  - `SCORECARD_METRICS_MATCH`: `True` (`7/7` `100%`, `8/8` `100%`, `4/7` `57%`, `7` unresolved; `"0 amendments accepted. 0 independently verified resolutions. 9 decisions remain pending."`).
  - `GRAPH_NODES=20` (`6` sections, `9` findings, `5` decisions), `GRAPH_PATHS=18`.
  - Horizontal overflow: `False` at `1366x768`, `1440x900`, and `1920x1080`.
  - Filters: `Critical & high` (`8` paths), `Advisory` (`2` paths), `Accepted` (empty state), `Reset view` (`18` paths).
  - Clicking `F002` navigated back to `Review` and selected `Insufficient Notice Period for Termination for Convenience`.
  - Console errors: `0`; Page errors: `0`; Unexpected POST requests: `0`.
