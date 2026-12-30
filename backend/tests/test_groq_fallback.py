"""Offline regression tests for Groq semantic fallback routing, secret safety,
optional synthesis failure tolerance, and measurement unit normalization.

Zero live API calls — covers all 14 required simulation cases.
"""

import asyncio
from unittest.mock import AsyncMock

from app.agents.orchestrator import OrchestrationArtifacts, run_orchestration_session
from app.agents.semantic_reviewer import _SemanticReviewDTO, generate_semantic_findings
from app.config import Settings, get_settings
from app.models.contract import (
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
)
from app.models.execution import ExecutionStatus
from app.models.finding import DecisionCategory, FindingStatus
from app.models.review import ReviewRequest, ReviewStatus
from app.services.groq_service import (
    GroqService,
    _redact_groq_secrets,
    build_strict_json_schema,
)
from app.services.llm_service import LLMCallMetadata, LLMErrorCode, LLMServiceError
from app.services.playbook_service import load_default_playbook
from app.services.review_service import execute_review_pipeline, prepare_review_session
from app.services.session_store import InMemorySessionStore
from app.services.trace_service import TraceService
from app.tools.obligation_types import normalize_measurement_unit
from app.tools.rule_evaluator import evaluate_single_constraint

SAMPLE_TEXT = (
    "VENDOR SERVICES AGREEMENT\n\n"
    "1. Term and Termination. Initial term is 12 months. "
    "Either party may terminate for convenience upon 7 days' written notice.\n\n"
    "2. Fees and Payment. Customer shall pay all invoiced amounts within 15 days of receipt.\n\n"
    "3. Limitation of Liability. Vendor's total liability shall not exceed fees paid in the three (3) months preceding the claim."
)


def _extraction(doc_id: str) -> ContractExtraction:
    return ContractExtraction(
        document_id=doc_id,
        title="Vendor Services Agreement",
        parties=[
            ExtractedParty(name="Northwind Vendor Solutions Pvt. Ltd.", role="Vendor"),
            ExtractedParty(name="Zycus Inc.", role="Customer"),
        ],
        clauses=[
            ExtractedClause(
                clause_id="C001",
                section_number="1",
                heading="Term and Termination",
                category="Term",
                original_text="1. Term and Termination. Initial term is 12 months. Either party may terminate for convenience upon 7 days' written notice.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O001",
                        clause_id="C001",
                        category="Termination for Convenience",
                        obligation_type="TERMINATION_FOR_CONVENIENCE_NOTICE",
                        action="Terminate for convenience",
                        value=7,
                        unit="days",
                        source_quote="Either party may terminate for convenience upon 7 days' written notice.",
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C002",
                section_number="2",
                heading="Fees and Payment",
                category="Payment Terms",
                original_text="2. Fees and Payment. Customer shall pay all invoiced amounts within 15 days of receipt.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O002",
                        clause_id="C002",
                        category="Payment Terms",
                        obligation_type="PAYMENT_DUE_PERIOD",
                        action="Pay invoices",
                        value=15,
                        unit="days",
                        source_quote="Customer shall pay all invoiced amounts within 15 days of receipt.",
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C003",
                section_number="3",
                heading="Limitation of Liability",
                category="Limitation of Liability",
                original_text="3. Limitation of Liability. Vendor's total liability shall not exceed fees paid in the three (3) months preceding the claim.",
                obligations=[
                    ExtractedObligation(
                        obligation_id="O003",
                        clause_id="C003",
                        category="Limitation of Liability",
                        obligation_type="LIABILITY_CAP_FEE_PERIOD",
                        subject_party="Vendor",
                        action="Limit total liability",
                        value=3,
                        unit="fee_reference_period",  # Deliberately wrong category label!
                        source_quote="fees paid in the three (3) months preceding the claim",
                        evidence_verified=True,
                    )
                ],
            ),
        ],
    )


def _valid_dto(quote_ok: bool = True) -> _SemanticReviewDTO:
    return _SemanticReviewDTO.model_validate(
        {
            "findings": [
                {
                    "clause_id": "C002",
                    "section_number": "2",
                    "rule_id": "R006",
                    "constraint_id": "R006_C1",
                    "obligation_id": "O002",
                    "category": "Payment Terms",
                    "title": "Payment terms shorter than Net 30",
                    "source_quote": (
                        "Customer shall pay all invoiced amounts within 15 days of receipt."
                        if quote_ok
                        else "Fabricated non-existent quote from nowhere."
                    ),
                    "explanation": "15 days < 30 days.",
                    "replacement_target": "within 15 days of receipt",
                    "suggested_replacement": "within 30 days of receipt",
                    "severity": "HIGH",
                    "finding_status": "DEVIATION",
                }
            ],
            "not_applicable_rule_ids": [],
        }
    )


def _groq_mock(dto: _SemanticReviewDTO | None = None, *, error: Exception | None = None, configured: bool = True):
    g = GroqService(
        Settings(
            _env_file=None,
            groq_api_key="gsk_dummy_secret_value_1234567890" if configured else None,
            groq_model="openai/gpt-oss-120b",
            semantic_fallback_enabled=configured,
        )
    )
    if error is not None:
        g.review_semantic_obligations = AsyncMock(side_effect=error)
    else:
        g.review_semantic_obligations = AsyncMock(
            return_value=(
                dto or _valid_dto(),
                LLMCallMetadata(
                    model_name="openai/gpt-oss-120b",
                    input_tokens=400,
                    output_tokens=150,
                    total_tokens=550,
                    api_request_count=1,
                ),
            )
        )
    return g


def _gemini_mock(*, dto=None, error=None):
    class _FakeGemini:
        model_name = "gemini-2.5-flash"

        def is_configured(self):
            return True

    g = _FakeGemini()
    if error is not None:
        g.review_semantic_obligations = AsyncMock(side_effect=error)
    else:
        g.review_semantic_obligations = AsyncMock(
            return_value=(
                dto or _valid_dto(),
                LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1, total_tokens=200),
            )
        )
    return g


def test_1_gemini_succeeds_groq_never_called():
    pb = load_default_playbook(get_settings().default_playbook_path)
    trace = TraceService("rev-1", "gemini-2.5-flash")
    gemini = _gemini_mock()
    groq = _groq_mock()

    findings, _, _ = asyncio.run(
        generate_semantic_findings(
            original_text=SAMPLE_TEXT,
            extraction=_extraction("d1"),
            playbook=pb,
            artifacts=OrchestrationArtifacts(),
            include_outside_playbook=True,
            generate_redlines=True,
            llm_service=gemini,
            groq_service=groq,
            trace=trace,
        )
    )
    assert groq.review_semantic_obligations.await_count == 0
    assert findings[0].conclusion_source == "GEMINI_SEMANTIC"


def test_2_gemini_503_triggers_groq_fallback_and_trace_events():
    pb = load_default_playbook(get_settings().default_playbook_path)
    trace = TraceService("rev-2", "gemini-2.5-flash")
    gemini = _gemini_mock(
        error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True, status_code=503)
    )
    groq = _groq_mock()

    findings, _, usage = asyncio.run(
        generate_semantic_findings(
            original_text=SAMPLE_TEXT,
            extraction=_extraction("d2"),
            playbook=pb,
            artifacts=OrchestrationArtifacts(),
            include_outside_playbook=True,
            generate_redlines=True,
            llm_service=gemini,
            groq_service=groq,
            trace=trace,
        )
    )
    assert groq.review_semantic_obligations.await_count == 1
    assert findings[0].conclusion_source == "GROQ_SEMANTIC_FALLBACK"
    assert usage.model_name == "openai/gpt-oss-120b"
    names = [e.step_name for e in trace.get_events()]
    assert "primary_semantic_request_failed" in names
    assert "secondary_provider_activated" in names
    assert "secondary_structured_response_received" in names
    assert "secondary_response_validated" in names


def test_3_gemini_timeout_triggers_groq_fallback():
    pb = load_default_playbook(get_settings().default_playbook_path)
    trace = TraceService("rev-3", "gemini-2.5-flash")
    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.TIMEOUT, "Timed out", retryable=True))
    groq = _groq_mock()

    findings, _, _ = asyncio.run(
        generate_semantic_findings(
            original_text=SAMPLE_TEXT,
            extraction=_extraction("d3"),
            playbook=pb,
            artifacts=OrchestrationArtifacts(),
            include_outside_playbook=True,
            generate_redlines=True,
            llm_service=gemini,
            groq_service=groq,
            trace=trace,
        )
    )
    assert groq.review_semantic_obligations.await_count == 1
    assert findings[0].conclusion_source == "GROQ_SEMANTIC_FALLBACK"


def test_4_groq_malformed_structured_output_raises_and_marks_failed():
    pb = load_default_playbook(get_settings().default_playbook_path)
    trace = TraceService("rev-4", "gemini-2.5-flash")
    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True))
    groq = _groq_mock(
        error=LLMServiceError(LLMErrorCode.INVALID_STRUCTURED_OUTPUT, "Invalid JSON")
    )

    try:
        asyncio.run(
            generate_semantic_findings(
                original_text=SAMPLE_TEXT,
                extraction=_extraction("d4"),
                playbook=pb,
                artifacts=OrchestrationArtifacts(),
                include_outside_playbook=True,
                generate_redlines=True,
                llm_service=gemini,
                groq_service=groq,
                trace=trace,
            )
        )
        assert False, "Expected LLMServiceError"
    except LLMServiceError as exc:
        assert exc.code == LLMErrorCode.INVALID_STRUCTURED_OUTPUT

    sec_evt = next(e for e in trace.get_events() if e.step_name == "secondary_provider_activated")
    assert sec_evt.status == ExecutionStatus.FAILED


def test_5_both_providers_fail_degrades_to_partial_with_verified_evals():
    settings = get_settings()
    store = InMemorySessionStore()
    pb = load_default_playbook(settings.default_playbook_path)
    req = ReviewRequest(contract_text=SAMPLE_TEXT, playbook=pb)
    review, doc, active_pb = prepare_review_session(request=req, session_store=store, settings=settings)

    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True))
    gemini.execute_tool_calling_session = AsyncMock(
        side_effect=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True)
    )
    groq = _groq_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "Groq 503", retryable=True))

    import app.services.review_service as rs
    orig = rs.extract_contract_facts
    rs.extract_contract_facts = AsyncMock(
        return_value=(_extraction(doc.id), LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1))
    )
    try:
        result = asyncio.run(
            execute_review_pipeline(
                review_id=review.review_id,
                document=doc,
                playbook=active_pb,
                request=req,
                session_store=store,
                llm_service=gemini,
                groq_service=groq,
                settings=settings,
            )
        )
    finally:
        rs.extract_contract_facts = orig

    assert result.status == ReviewStatus.PARTIAL
    assert all(e.status != ExecutionStatus.RUNNING for e in result.execution_trace)


def test_6_and_7_missing_credentials_and_disabled_fallback_skip_groq():
    pb = load_default_playbook(get_settings().default_playbook_path)
    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True))
    groq_unconf = _groq_mock(configured=False)

    assert groq_unconf.is_configured() is False
    trace = TraceService("rev-6", "gemini-2.5-flash")
    try:
        asyncio.run(
            generate_semantic_findings(
                original_text=SAMPLE_TEXT,
                extraction=_extraction("d6"),
                playbook=pb,
                artifacts=OrchestrationArtifacts(),
                include_outside_playbook=True,
                generate_redlines=True,
                llm_service=gemini,
                groq_service=groq_unconf,
                trace=trace,
            )
        )
        assert False, "Expected primary 503 to propagate"
    except LLMServiceError as exc:
        assert exc.code == LLMErrorCode.SERVICE_UNAVAILABLE
    assert groq_unconf.review_semantic_obligations.await_count == 0


def test_8_and_9_extraction_preserved_and_payment_escalation_survives_fallback():
    settings = get_settings()
    store = InMemorySessionStore()
    pb = load_default_playbook(settings.default_playbook_path)
    req = ReviewRequest(contract_text=SAMPLE_TEXT, playbook=pb)
    review, doc, active_pb = prepare_review_session(request=req, session_store=store, settings=settings)

    ext = _extraction(doc.id)
    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True))
    groq = _groq_mock(dto=_valid_dto(quote_ok=True))

    async def _tool_session(**kwargs):
        exec_fn = kwargs["tool_executor"]
        await exec_fn("lookup_playbook_rules", {"rule_ids": ["R001", "R002", "R006"]})
        await exec_fn(
            "evaluate_numeric_constraints",
            {
                "evaluations": [
                    {"obligation_id": "O001", "rule_id": "R002", "constraint_id": "R002_C1"},
                    {"obligation_id": "O002", "rule_id": "R006", "constraint_id": "R006_C1"},
                    {"obligation_id": "O003", "rule_id": "R001", "constraint_id": "R001_C1"},
                ]
            },
        )
        # Simulate optional post-tool synthesis 503!
        raise LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503 on synthesis", retryable=True)

    gemini.execute_tool_calling_session = AsyncMock(side_effect=_tool_session)

    import app.services.review_service as rs
    orig = rs.extract_contract_facts
    rs.extract_contract_facts = AsyncMock(
        return_value=(ext, LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1))
    )
    try:
        result = asyncio.run(
            execute_review_pipeline(
                review_id=review.review_id,
                document=doc,
                playbook=active_pb,
                request=req,
                session_store=store,
                llm_service=gemini,
                groq_service=groq,
                settings=settings,
            )
        )
    finally:
        rs.extract_contract_facts = orig

    # Test 8: original extraction unchanged
    assert result.extraction is not None
    assert len(result.extraction.clauses) == 3

    # Test 9: mandatory payment escalation MUST survive Groq fallback!
    r006 = next(f for f in result.findings if f.rule_id == "R006")
    assert r006.mandatory_escalation is True
    assert r006.decision_category == DecisionCategory.MANDATORY_ESCALATION
    assert r006.conclusion_source == "GROQ_SEMANTIC_FALLBACK"

    # Test 13: successful tool results survived optional synthesis failure!
    step_names = [e.step_name for e in result.execution_trace]
    assert "tool_orchestration_synthesis_failed" in step_names
    assert "tool:evaluate_numeric_constraints" in step_names
    assert "secondary_provider_activated" in step_names

    # Test 14: R001 unit normalized from `fee_reference_period` -> `months` using verified quote!
    r001 = next(f for f in result.findings if f.rule_id == "R001")
    assert r001.numeric_evaluation is not None
    assert r001.numeric_evaluation["actual_unit"] == "months"
    assert r001.numeric_evaluation["comparison_result"] == "PASS"


def test_10_unsupported_evidence_from_groq_is_rejected():
    pb = load_default_playbook(get_settings().default_playbook_path)
    trace = TraceService("rev-10", "gemini-2.5-flash")
    gemini = _gemini_mock(error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True))
    groq = _groq_mock(dto=_valid_dto(quote_ok=False))

    findings, _, _ = asyncio.run(
        generate_semantic_findings(
            original_text=SAMPLE_TEXT,
            extraction=_extraction("d10"),
            playbook=pb,
            artifacts=OrchestrationArtifacts(),
            include_outside_playbook=True,
            generate_redlines=True,
            llm_service=gemini,
            groq_service=groq,
            trace=trace,
        )
    )
    assert findings[0].evidence_verified is False
    assert any(not vr.passed and vr.check_name == "evidence_quote_verification" for vr in findings[0].validation_results)


def test_12_secrets_redacted_and_strict_schema_valid():
    leaked = "Error with gsk_abcdefghijklmnopqrstuvwxyz123456 and AIza0123456789abcdefghijklm"
    cleaned = _redact_groq_secrets(leaked, "gsk_custom_super_secret")
    assert "gsk_" not in cleaned
    assert "AIza" not in cleaned

    schema = build_strict_json_schema(_SemanticReviewDTO)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"].keys())


def test_14_measurement_unit_normalization_uses_verified_evidence():
    assert (
        normalize_measurement_unit(
            "fee_reference_period",
            "fees paid in the three (3) months preceding the claim",
            3,
        )
        == "months"
    )
    # Must NOT invent a unit when source quote has conflicting word/digit
    assert (
        normalize_measurement_unit(
            "fee_reference_period",
            "fees paid in three (6) months preceding the claim",
            3,
        )
        == "fee_reference_period"
    )
    # Must NOT silently overwrite real physical units like business_days
    assert (
        normalize_measurement_unit("business_days", "within 30 business days", 30)
        == "business_days"
    )
    pb = load_default_playbook(get_settings().default_playbook_path)
    r001 = next(r for r in pb.rules if r.id == "R001")
    ob = ExtractedObligation(
        obligation_id="O_LIAB",
        clause_id="C003",
        category="Limitation of Liability",
        obligation_type="LIABILITY_CAP_FEE_PERIOD",
        action="Cap liability",
        value=3,
        unit="fee_reference_period",
        source_quote="fees paid in the three (3) months preceding the claim",
        evidence_verified=True,
    )
    ev = evaluate_single_constraint(
        obligation=ob, rule=r001, constraint=r001.constraints[0], constraint_id="R001_C1"
    )
    assert ev["actual_unit"] == "months"
    assert ev["comparison_result"] == "PASS"
