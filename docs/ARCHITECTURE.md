# ClauseLens architecture

[Setup and sample walkthrough](../README.md) · [Test record](TEST_CASES.md) · [Debugging log](DEBUG_LOG.md)

The unit of work is one review of a document against an active playbook snapshot. React submits the review and polls for its status and trace. FastAPI runs the pipeline and persists review state in SQLite. Vite proxies requests in development. In a single-service build, FastAPI serves `frontend/dist` alongside the API.

## Review flow

```mermaid
flowchart TD
    A[Text, PDF or DOCX] --> B[Parse document and preserve source spans]
    B --> C[Gemini extracts obligations]
    C --> D[Gemini requests tools]
    D --> E[Python validates arguments and executes tools]
    E -->|Tool results within round limit| D
    E --> F[Semantic review with verified context]
    F -->|Success| G[Reconcile rules and check evidence]
    F -->|Eligible error and fallback enabled| H[Groq semantic review]
    H -->|Valid structured result| G
    G --> I[Validate redlines and route decisions]
    I --> J[Reviewer inspects changes]
    J --> K[Preview and export accepted edits]
```

The diagram shows the successful path and optional secondary provider. The [review service](../backend/app/services/review_service.py) also handles interrupted reviews. The sections below explain what survives each failure.

## Who controls each decision?

Gemini extracts facts and requests tools. The [orchestrator](../backend/app/agents/orchestrator.py) permits up to four tool rounds and restricts dispatch to the registered functions. The backend supplies the active review data. A model request alone is not evidence that a check succeeded.

| Callable tool | Purpose |
| --- | --- |
| `lookup_playbook_rules` | Retrieve enabled policies and constraints from the active playbook. |
| `get_clause_evidence` | Look up supporting contract passages for the review. |
| `evaluate_numeric_constraints` | Compare compatible obligations with policy thresholds and units. |
| `check_policy_coverage` | Identify rules and constraints that still require attention. |

The backend also runs independent checks. [Reconciliation](../backend/app/services/reconciliation_service.py) checks model claims of non-applicability against available evidence and tool results. An omitted policy can trigger a targeted recovery pass. Unresolved evaluation gaps stay visible.

### Example of a tool argument error

A term of 12 months, a renewal notice of 10 days and a termination notice of 7 days occur together in the sample. A unit check alone cannot distinguish the two notice periods. The evaluator checks the obligation type and source evidence. When a mapping is rejected, automatic recovery requires a single verified compatible alternative. See the [mapping tests](../backend/tests/test_obligation_mapping.py).

## Redlines and reviewer decisions

The [validator](../backend/app/tools/redline_validator.py) checks the source target and the obligation being changed. Changing a payment period in a sentence with a termination notice must not satisfy the termination rule. The [regression tests](../backend/tests/test_context_redline_validation.py) exercise these cases.

The [uncertainty engine](../backend/app/tools/uncertainty_engine.py) separates evidence confidence, issue severity and decision authority. A verified payment amendment can still require escalation. An unclear liability scope can require human judgment even when its arithmetic passes.

The [decision service](../backend/app/services/redline_service.py) applies accepted, non-overlapping edits against immutable source offsets. A stale document hash or overlapping accepted spans can block the operation. Reviewer acceptance and independent post-edit resolution are separate fields. Reviewer identity and external approval authority are not authenticated in this prototype.

## Failure boundaries

| Failure | Behaviour |
| --- | --- |
| Initial extraction fails before meaningful evidence exists | Report failure. Groq does not substitute for initial extraction. |
| Optional synthesis fails after tools completed | Preserve available artifacts and continue when sufficient. |
| Eligible transient semantic error | If configured, pass the necessary context to [Groq](../backend/app/services/groq_service.py). Apply structured validation and the same downstream checks. |
| Semantic review remains unavailable | Preserve meaningful verified checks as a partial result. Unavailable interpretation remains incomplete. If nothing useful survives, mark the review failed. |
| A model supplies a quotation that cannot be verified | Withhold automatic suggestion and surface the evidence problem. |

A retry from the partial-review screen creates a new review. The failed stage and trace distinguish a provider failure from a policy deviation. For model attribution during fallback, inspect the provider events in the trace, since aggregate metadata can retain the primary model name.

## Ask ClauseLens

The [review drawer](../frontend/src/components/review/AskClauseLensDrawer.tsx) sends a question to `POST /api/reviews/{review_id}/chat`. The [chat service](../backend/app/services/contract_chat_service.py) builds a bounded context from the saved review and recent exchanges. It uses Gemini independently of the review pipeline. Asking a question leaves the document and reviewer decisions unchanged.

The server checks citations against that review. Truncated context, incomplete analysis or rejected references limit the grounding status. The [citation failure reproduction](DEBUG_LOG.md#a-valid-clause-id-hid-a-fabricated-quotation) explains the difference between verifying a source and verifying an interpretation. Groq recovery applies to the review's semantic step only.

## Client and storage

The [Intelligence view](../frontend/src/components/intelligence/ContractIntelligence.tsx) derives its scorecard, relationships, amendment impact, readiness and bounded consistency checks from review and preview data. Switching tabs needs no new inference. The checks cover comparable extracted obligations and cannot prove the absence of all contradictions.

[SQLite storage](../backend/app/services/sqlite_store.py) preserves review state across local process restarts. It does not turn an in-process task into a durable job queue. A deployment with ephemeral storage can lose reviews on host replacement. See [settings](../backend/app/config.py) for storage, provider and retention configuration.
