# ClauseLens AI

**Contract redlining agent · Zycus AI PM Track B**

ClauseLens compares a vendor agreement with a procurement playbook. Select a finding to inspect the exact contract language, the applicable rule and the proposed edit. A reviewer decides which changes enter the draft.

[Run locally](#run-locally) · [Run the tests](#run-the-tests) · [Architecture](docs/ARCHITECTURE.md) · [Debugging log](docs/DEBUG_LOG.md) · [AI tool use](docs/AI_USAGE.md)

**Start with Section 1.** The same paragraph contains a 12-month term, a 10-day non-renewal window and a 7-day termination notice. A correct termination edit changes only the 7-day notice. The separate renewal edit must preserve the contract term.

[Check the sample outcomes](#sample-review-guide) · [Reproduce the mapping checks without an API key](docs/TEST_CASES.md#automated-backend-tests) · [See how an incorrect tool argument was caught](docs/DEBUG_LOG.md#semantic-obligation-mapping--tool-argument-validation)

![ClauseLens review workspace with contract evidence, suggested changes and reviewer actions](docs/screenshots/03_review_workspace.png)

## Try the sample

1. Choose **Load sample agreement**, inspect the seven enabled rules and select **Run AI review**. A fresh review requires a Gemini key.
2. Open **Agent Activity** to inspect model requests, tool arguments and results where recorded, and independent checks. The order and number of tool calls can vary.
3. Select the termination finding. Compare the highlighted seven-day notice with the 30-day minimum. Inspect the proposed redline before accepting it. Open **Revised document** to inspect the change.
4. Compare that with payment. Net 15 is a clear deviation, yet the playbook explicitly requires escalation. In **Policy Simulator**, change the payment threshold to 15 days and inspect the numerical result. The simulation leaves the original review unchanged.
5. Open **Intelligence** and select a finding in the relationship map to return to its evidence. Export a DOCX draft with accepted changes and a review appendix.
6. Select **Ask ClauseLens** in the review workspace header for evidence-grounded conversational Q&A with validated source citations and contextual follow-ups (single bounded request per question, non-mutating).

Use the [sample contract](backend/app/data/sample_contract.txt) and [default playbook](backend/app/data/default_playbook.json) or supply your own text, TXT, text-based PDF or DOCX. Review IDs from development runs are local to their database.

## Sample review guide

Use the original playbook for this walkthrough. These are review targets. Generated wording, finding order and the availability of verified edits can vary.

| Section | What to inspect | Reviewer action |
| --- | --- | --- |
| 1 · Term and renewal | Two distinct notice periods fall below 30 days. The agreement is silent on penalty-free cancellation. | Check the two edits separately. Ask for explicit cancellation terms without assuming a penalty exists. |
| 2 · Payment | Payment is due within 15 days of receipt. | Escalate under R006 even when a Net 30 draft is available. Preserve the separate interest provision. |
| 3 · Liability | The cap covers only the vendor. The next sentence excludes consequential damages. | Check the party scope and exclusion separately from the numerical comparison below. |
| 4 · Indemnification | The customer indemnifies the vendor, which expressly disclaims reciprocal duties. | Check that a proposed mutual clause also removes the contradictory disclaimer. |
| 5 · Data | The vendor claims ownership and a right to reuse data for product improvement. | Inspect both rights. Changing the owner alone may leave broad reuse rights intact. |
| 6 · Governing law | Law and exclusive venue follow the vendor's headquarters. | Request an approved alternative before drafting a specific venue. |

**Example of a narrowly scoped edit** for Section 1, shown for comparison with a live run.

> Either party may terminate for convenience upon ~~7~~ **30** days' written notice.

## How review decisions work

The application combines Gemini tool calling with Python checks. Evidence verification checks that a quotation occurs in the source. It cannot establish that a model interpreted that quotation correctly.

| Situation | Reviewer experience |
| --- | --- |
| A clearly identified notice period breaches an explicit threshold | Offer a localized change when evidence, scope and replacement checks pass. Acceptance remains a human action. |
| Payment is shorter than Net 30 | Escalate even if the proposed wording passes validation. Confidence and permission to act are separate. |
| A liability cap applies only to the vendor | Retain the literal arithmetic and flag unclear party scope. The playbook says **at most** 12 months, so three months passes that comparison. The reference notes describe a minimum. Confirm intent before rewriting the cap. |
| A provision requires a neutral venue but no approved venue is supplied | Request clarification. Avoid inventing a jurisdiction. |
| A required check could not run | Expose incomplete coverage. Preserve usable verified work when available. |

**Coverage measures evaluation, not approval.** A completed review can still contain unresolved blockers. The Intelligence view separates accepted edits from independently verified resolutions.

![Contract readiness and verification metrics](docs/screenshots/12_readiness_and_consistency.png)

## Run locally

Use Python 3.11+ and Node.js 22.12+ with npm. The commands below start in the repository root. The backend reads `backend/.env`. The frontend uses the same-origin `/api` proxy.

### 1. Install and configure the backend

**Windows PowerShell**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

**macOS or Linux**

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

For a live review, set these values in `backend/.env`. Use a Gemini model available to your account that supports structured output and function calling. The example names the model used in development.

```dotenv
LLM_PROVIDER=gemini
LLM_API_KEY=replace_with_your_own_key
LLM_MODEL=gemini-2.5-flash
SEMANTIC_FALLBACK_ENABLED=false
```

Optional Groq recovery requires an authorized secondary provider. Set `SEMANTIC_FALLBACK_ENABLED=true`, `GROQ_API_KEY` and `GROQ_MODEL=openai/gpt-oss-120b` in the same file. Restart the backend after configuration changes. Keep credentials server-side. Groq can recover a failed semantic step after extraction and tool execution. It cannot replace Gemini for initial extraction.

Start FastAPI from `backend/` using the command for your platform.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the frontend

In a second terminal at the repository root, run the following. On Windows use `npm.cmd` if PowerShell blocks `npm.ps1`.

```bash
cd frontend
npm ci
npm run dev
```

Open [ClauseLens](http://127.0.0.1:5173), [API documentation](http://127.0.0.1:8000/docs) or [health status](http://127.0.0.1:8000/api/health). A configured key is distinct from a successful provider call.

For a single service, run `npm run build` in `frontend/` before starting FastAPI. FastAPI serves the compiled application at [port 8000](http://127.0.0.1:8000/).

## Run the tests

After installing dependencies, these checks run without live provider keys. From `backend/`, run `.\.venv\Scripts\python.exe -m pytest -q` on Windows or `.venv/bin/python -m pytest -q` on macOS/Linux.

From `frontend/` run both standalone suites and the build checks.

```bash
node src/components/intelligence/intelligenceMetrics.test.mjs
node src/components/intelligence/readinessAndConsistency.test.mjs
npm run typecheck
npm run build
```

The [development test record](docs/TEST_CASES.md) reports **104 passing backend tests** and documents browser checks. A live Gemini sample run covered seven rules. A separate fallback test simulated a Gemini 503 locally and used real Groq inference against existing extraction results. These are individual observations, not an accuracy benchmark.

## Inspect the implementation

| Question | Starting point |
| --- | --- |
| How does Gemini request and use tools? | [Orchestrator](backend/app/agents/orchestrator.py) and [model service](backend/app/services/llm_service.py) |
| What stops a duration being mistaken for a notice period? | [Rule evaluator](backend/app/tools/rule_evaluator.py) and [mapping tests](backend/tests/test_obligation_mapping.py) |
| What happens when a model skips a policy? | [Reconciliation](backend/app/services/reconciliation_service.py) and [coverage tests](backend/tests/test_coverage_reliability.py) |
| How are edits validated and applied? | [Redline validator](backend/app/tools/redline_validator.py), [decision service](backend/app/services/redline_service.py) and [regression tests](backend/tests/test_context_redline_validation.py) |
| When does the system defer to a person? | [Uncertainty engine](backend/app/tools/uncertainty_engine.py) and [triage tests](backend/tests/test_escalation_triage.py) |
| How are provider failures handled? | [Review service](backend/app/services/review_service.py), [resilience tests](backend/tests/test_resilience.py) and [Groq tests](backend/tests/test_groq_fallback.py) |
| What keeps rejected edits out of active conflicts? | [Decision regression tests](backend/tests/test_audit_fixes.py) |
| Can a real clause ID hide an invented quote? | [Citation validation](backend/app/services/contract_chat_service.py) and [chat tests](backend/tests/test_contract_chat.py) |

## Prototype boundaries

- Use synthetic or authorized contracts only. Live inference sends contract content to Gemini and may send relevant context to Groq when enabled.
- SQLite retains reviews locally in `backend/.data/clauselens.db` by default. The default retention setting is seven days. Use persistent storage if sessions must survive host replacement.
- Reviewer identity is unauthenticated. An override records a decision, not proof of organizational authorization. Use an access-controlled demo environment.
- Image-only PDFs need OCR. DOCX exports reconstruct accepted edits and include a separate review appendix. They do not preserve native Word Track Changes.
- This evaluation prototype assists human review. It does not provide legal advice.

## Live Demo

- **Web App (Frontend):** [https://clause-lens-ai-iwoo.vercel.app](https://clause-lens-ai-iwoo.vercel.app)
- **API Docs (Backend):** [https://clause-lens-ai-inky.vercel.app/docs](https://clause-lens-ai-inky.vercel.app/docs)
