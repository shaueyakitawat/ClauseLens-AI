# Test Cases & Verification Results

## Automated Backend Tests

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -q --rootdir=backend
```

**Latest Result:** `59 passed, 0 failed, 2 warnings` (5.60s) — includes:
- Phase 1–3 tests: `42` passed
- Escalation triage tests (`test_escalation_triage.py`): `8` passed
- Coverage reconciliation & recovery reliability tests (`test_coverage_reliability.py`): `9` passed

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
