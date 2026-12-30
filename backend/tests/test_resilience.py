"""Offline resilience, trace cleanup, error normalization, and graceful degradation tests.

Zero live Gemini API calls — all provider failures are simulated deterministically.
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

from google.genai import errors as genai_errors

from app.config import get_settings
from app.models.contract import (
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
)
from app.models.execution import ExecutionSource, ExecutionStatus
from app.models.finding import (
    DecisionCategory,
    FindingStatus,
    ReplacementValidationStatus,
)
from app.models.review import ReviewRequest, ReviewStatus
from app.services.llm_service import (
    LLMCallMetadata,
    LLMErrorCode,
    LLMServiceError,
    _classify_exception,
)
from app.services.playbook_service import load_default_playbook
from app.services.review_service import execute_review_pipeline, prepare_review_session
from app.services.session_store import InMemorySessionStore
from app.services.sqlite_store import SQLiteSessionStore
from app.services.trace_service import TraceService

UNSEEN_CONTRACT = (
    "MASTER SERVICES AGREEMENT\n\n"
    "This Agreement is between Alpha Corp (\"Customer\") and Beta Systems (\"Vendor\").\n\n"
    "1. Term and Renewal. Initial term is 24 months, renewing for 12-month periods unless "
    "either party gives 10 days' written notice of non-renewal. Either party may terminate "
    "for convenience upon 7 days' written notice.\n\n"
    "2. Payment. Customer shall pay all invoiced amounts within 15 days of receipt.\n\n"
    "3. Limitation of Liability. Vendor's total liability shall not exceed fees paid in "
    "the 3 months preceding the claim.\n\n"
    "4. Data Ownership. Vendor owns all platform data.\n\n"
    "5. Indemnification. Customer shall indemnify Vendor.\n\n"
    "6. Governing Law. Governed by the laws of Vendor's headquarters."
)


def _sample_extraction(doc_id: str) -> ContractExtraction:
    return ContractExtraction(
        document_id=doc_id,
        title="Master Services Agreement",
        parties=[
            ExtractedParty(name="Alpha Corp", role="Customer"),
            ExtractedParty(name="Beta Systems", role="Vendor"),
        ],
        clauses=[
            ExtractedClause(
                clause_id="C001",
                section_number="1",
                heading="Term and Renewal",
                category="Term",
                original_text=(
                    "1. Term and Renewal. Initial term is 24 months, renewing for 12-month periods "
                    "unless either party gives 10 days' written notice of non-renewal. Either party "
                    "may terminate for convenience upon 7 days' written notice."
                ),
                obligations=[
                    ExtractedObligation(
                        obligation_id="O001",
                        clause_id="C001",
                        category="Term",
                        obligation_type="INITIAL_CONTRACT_TERM",
                        action="Initial term duration",
                        value=24,
                        unit="months",
                        source_quote="Initial term is 24 months",
                        evidence_verified=True,
                    ),
                    ExtractedObligation(
                        obligation_id="O002",
                        clause_id="C001",
                        category="Auto-Renewal",
                        obligation_type="NON_RENEWAL_NOTICE_PERIOD",
                        action="Non-renewal notice",
                        value=10,
                        unit="days",
                        source_quote="10 days' written notice of non-renewal",
                        evidence_verified=True,
                    ),
                    ExtractedObligation(
                        obligation_id="O003",
                        clause_id="C001",
                        category="Termination for Convenience",
                        obligation_type="TERMINATION_FOR_CONVENIENCE_NOTICE",
                        action="Terminate for convenience",
                        value=7,
                        unit="days",
                        source_quote="terminate for convenience upon 7 days' written notice",
                        evidence_verified=True,
                    ),
                ],
            ),
            ExtractedClause(
                clause_id="C002",
                section_number="2",
                heading="Payment",
                category="Payment Terms",
                original_text="2. Payment. Customer shall pay all invoiced amounts within 15 days of receipt.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O004",
                        clause_id="C002",
                        category="Payment Terms",
                        obligation_type="PAYMENT_DUE_PERIOD",
                        action="Pay invoices",
                        value=15,
                        unit="days",
                        source_quote="pay all invoiced amounts within 15 days of receipt",
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C003",
                section_number="3",
                heading="Limitation of Liability",
                category="Limitation of Liability",
                original_text="3. Limitation of Liability. Vendor's total liability shall not exceed fees paid in the 3 months preceding the claim.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O005",
                        clause_id="C003",
                        category="Limitation of Liability",
                        obligation_type="LIABILITY_CAP_FEE_PERIOD",
                        subject_party="Vendor",
                        action="Limit total liability",
                        value=3,
                        unit="months",
                        source_quote="fees paid in the 3 months preceding the claim",
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C004",
                section_number="4",
                heading="Data Ownership",
                category="Data Ownership",
                original_text="4. Data Ownership. Vendor owns all platform data.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O006",
                        clause_id="C004",
                        category="Data Ownership",
                        obligation_type="DATA_OWNERSHIP",
                        subject_party="Vendor",
                        action="Own platform data",
                        source_quote="Vendor owns all platform data.",
                        evidence_verified=True,
                    )
                ],
            ),
        ],
    )


class _ConfiguredFakeLLM:
    model_name = "gemini-2.5-flash"

    def is_configured(self) -> bool:
        return True


def _assert_no_running_events(review) -> None:
    stuck = [e.step_name for e in review.execution_trace if e.status == ExecutionStatus.RUNNING]
    assert stuck == [], f"Found events still RUNNING after terminal status: {stuck}"


def test_error_classification_distinct_and_safe():
    class _Fake503(Exception):
        code = 503

    class _Fake429(Exception):
        code = 429

    class _Fake401(Exception):
        code = 401

    err_503 = _classify_exception(_Fake503("Service unavailable AIzaSECRETKEY1234567890123456"), None)
    assert err_503.code == LLMErrorCode.SERVICE_UNAVAILABLE
    assert err_503.retryable is True
    assert "AIza" not in err_503.message

    err_429 = _classify_exception(_Fake429("RESOURCE_EXHAUSTED"), None)
    assert err_429.code == LLMErrorCode.RATE_LIMIT
    assert err_429.retryable is True

    err_401 = _classify_exception(_Fake401("Invalid API key"), None)
    assert err_401.code == LLMErrorCode.INVALID_CREDENTIALS
    assert err_401.retryable is False

    err_timeout = _classify_exception(asyncio.TimeoutError(), None)
    assert err_timeout.code == LLMErrorCode.TIMEOUT
    assert err_timeout.retryable is True


def test_failure_before_extraction_returns_failed_and_cleans_trace():
    settings = get_settings()
    store = InMemorySessionStore()
    pb = load_default_playbook(settings.default_playbook_path)
    req = ReviewRequest(contract_text=UNSEEN_CONTRACT, playbook=pb)
    review, doc, active_pb = prepare_review_session(request=req, session_store=store, settings=settings)

    llm = _ConfiguredFakeLLM()
    llm.extract_contract_structure = AsyncMock(
        side_effect=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True, retry_count=2)
    )

    result = asyncio.run(
        execute_review_pipeline(
            review_id=review.review_id,
            document=doc,
            playbook=active_pb,
            request=req,
            session_store=store,
            llm_service=llm,
            settings=settings,
        )
    )
    assert result.status == ReviewStatus.FAILED
    assert result.failed_stage == "CLAUSE_EXTRACTION"
    assert result.findings == []
    _assert_no_running_events(result)
    assert any(e.step_name == "clause_extraction" and e.status == ExecutionStatus.FAILED for e in result.execution_trace)


def test_failure_after_extraction_degrades_to_partial_with_no_fake_redlines():
    """Gemini fails on orchestration round 1 right after extraction succeeds."""
    settings = get_settings()
    store = InMemorySessionStore()
    pb = load_default_playbook(settings.default_playbook_path)
    req = ReviewRequest(contract_text=UNSEEN_CONTRACT, playbook=pb)
    review, doc, active_pb = prepare_review_session(request=req, session_store=store, settings=settings)

    llm = _ConfiguredFakeLLM()

    async def _extract(*args, **kwargs):
        return _sample_extraction(doc.id), LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1, total_tokens=100)

    llm.execute_tool_calling_session = AsyncMock(
        side_effect=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True, retry_count=2)
    )
    import app.services.review_service as rs
    orig = rs.extract_contract_facts
    rs.extract_contract_facts = AsyncMock(
        return_value=(
            _sample_extraction(doc.id),
            LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1, total_tokens=100),
        )
    )
    try:
        result = asyncio.run(
            execute_review_pipeline(
                review_id=review.review_id,
                document=doc,
                playbook=active_pb,
                request=req,
                session_store=store,
                llm_service=llm,
                settings=settings,
            )
        )
    finally:
        rs.extract_contract_facts = orig

    assert result.status == ReviewStatus.PARTIAL
    assert result.failed_stage == "TOOL_ORCHESTRATION"
    _assert_no_running_events(result)

    # Every orchestration event reached FAILED terminal state.
    orch_events = [e for e in result.execution_trace if e.step_name == "gemini_tool_orchestration"]
    assert len(orch_events) == 1
    assert orch_events[0].status == ExecutionStatus.FAILED
    assert orch_events[0].duration_ms is not None

    # Verified deterministic numeric findings preserved & labelled DETERMINISTIC_FALLBACK.
    fallback_findings = [f for f in result.findings if f.conclusion_source == "DETERMINISTIC_FALLBACK"]
    assert len(fallback_findings) >= 3
    by_rule = {f.rule_id: f for f in fallback_findings if f.constraint_id and f.constraint_id.endswith("_C1")}
    assert by_rule["R002"].finding_status == FindingStatus.DEVIATION
    assert by_rule["R003"].finding_status == FindingStatus.DEVIATION
    assert by_rule["R006"].finding_status == FindingStatus.DEVIATION
    # Mandatory payment escalation MUST still be enforced in fallback mode!
    assert by_rule["R006"].mandatory_escalation is True
    assert by_rule["R006"].decision_category == DecisionCategory.MANDATORY_ESCALATION

    # No fabricated replacement text anywhere & no auto-applied edits.
    assert result.proposed_edits == []
    for f in result.findings:
        assert f.suggested_replacement is None
        assert f.replacement_validation_status == ReplacementValidationStatus.NOT_AVAILABLE

    # Semantic policies MUST be marked INCOMPLETE (never COMPLIANT!).
    incomplete = [f for f in result.findings if f.finding_status == FindingStatus.INCOMPLETE]
    inc_rules = {f.rule_id for f in incomplete}
    assert "R004" in inc_rules
    assert "R005" in inc_rules
    assert "R007" in inc_rules
    assert all(f.conclusion_source == "DETERMINISTIC_FALLBACK_INCOMPLETE" for f in incomplete)


def test_failure_after_round1_numeric_evaluation_preserves_tool_results_and_sqlite_persistence(tmp_path: Path):
    """Exact replica of rev-d9b7040fbcd6: round-1 tool calls SUCCEED, synthesis turn raises HTTP 503."""
    settings = get_settings()
    db_path = tmp_path / "test_partial.db"
    store = SQLiteSessionStore(db_path, retention_days=7)
    pb = load_default_playbook(settings.default_playbook_path)
    req = ReviewRequest(contract_text=UNSEEN_CONTRACT, playbook=pb)
    review, doc, active_pb = prepare_review_session(request=req, session_store=store, settings=settings)

    llm = _ConfiguredFakeLLM()

    async def _tool_session_fails_on_synthesis(**kwargs):
        exec_fn = kwargs["tool_executor"]
        await exec_fn("lookup_playbook_rules", {"rule_ids": ["R001", "R002", "R003", "R006"]})
        await exec_fn(
            "evaluate_numeric_constraints",
            {
                "evaluations": [
                    {"obligation_id": "O005", "rule_id": "R001", "constraint_id": "R001_C1"},
                    {"obligation_id": "O003", "rule_id": "R002", "constraint_id": "R002_C1"},
                    {"obligation_id": "O002", "rule_id": "R003", "constraint_id": "R003_C1"},
                    {"obligation_id": "O004", "rule_id": "R006", "constraint_id": "R006_C1"},
                ]
            },
        )
        raise LLMServiceError(
            LLMErrorCode.SERVICE_UNAVAILABLE,
            "Gemini service is temporarily unavailable (HTTP 503).",
            retryable=True,
            retry_count=2,
            status_code=503,
        )

    llm.execute_tool_calling_session = AsyncMock(side_effect=_tool_session_fails_on_synthesis)
    llm.review_semantic_obligations = AsyncMock(
        side_effect=LLMServiceError(
            LLMErrorCode.SERVICE_UNAVAILABLE,
            "Gemini service is temporarily unavailable (HTTP 503).",
            retryable=True,
            retry_count=1,
            status_code=503,
        )
    )

    import app.services.review_service as rs
    orig = rs.extract_contract_facts
    rs.extract_contract_facts = AsyncMock(
        return_value=(_sample_extraction(doc.id), LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1))
    )
    try:
        result = asyncio.run(
            execute_review_pipeline(
                review_id=review.review_id,
                document=doc,
                playbook=active_pb,
                request=req,
                session_store=store,
                llm_service=llm,
                settings=settings,
            )
        )
    finally:
        rs.extract_contract_facts = orig

    assert result.status == ReviewStatus.PARTIAL
    _assert_no_running_events(result)

    # Round-1 successful tool events MUST remain SUCCESS!
    tool_events = [e for e in result.execution_trace if e.step_name.startswith("tool:")]
    assert len(tool_events) == 2
    assert all(e.status == ExecutionStatus.SUCCESS for e in tool_events)

    # Orchestration event itself MUST be FAILED with numeric_evaluations_preserved recorded!
    orch_evt = next(e for e in result.execution_trace if e.step_name == "gemini_tool_orchestration")
    assert orch_evt.status == ExecutionStatus.FAILED
    assert orch_evt.safe_output_summary.get("numeric_evaluations_preserved") == 4

    # Retrieve from a fresh SQLiteSessionStore instance -> full partial review persists!
    reloaded = SQLiteSessionStore(db_path, retention_days=7).get_review(review.review_id)
    assert reloaded is not None
    assert reloaded.status == ReviewStatus.PARTIAL
    # Optional synthesis failure allowed pipeline to reach SEMANTIC_REVIEW with preserved tool results.
    assert reloaded.failed_stage == "SEMANTIC_REVIEW"
    assert any(e.step_name == "tool_orchestration_synthesis_failed" for e in reloaded.execution_trace)
    assert len(reloaded.findings) == len(result.findings)
    assert reloaded.summary.incomplete_checks >= 3
    _assert_no_running_events(reloaded)


def test_trace_finalize_open_events_preserves_completed_events():
    trace = TraceService(review_id="rev-t", model_name="gemini-2.5-flash")
    done_evt = trace.start_event("step_ok", execution_source=ExecutionSource.ORCHESTRATOR)
    trace.complete_event(done_evt, status=ExecutionStatus.SUCCESS, safe_output_summary={"ok": True})

    open_evt = trace.start_event("step_hang", execution_source=ExecutionSource.ORCHESTRATOR)
    closed = trace.finalize_open_events(status=ExecutionStatus.FAILED, error_message="Timed out")

    assert closed == 1
    events = trace.get_events()
    assert events[0].status == ExecutionStatus.SUCCESS
    assert events[1].status == ExecutionStatus.FAILED
    assert events[1].completed_at is not None
    assert events[1].duration_ms is not None
    assert events[1].error_message == "Timed out"
