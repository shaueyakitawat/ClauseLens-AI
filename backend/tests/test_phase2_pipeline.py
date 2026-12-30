"""Mocked Gemini orchestration & pipeline tests (no live API key required)."""

import asyncio
from unittest.mock import AsyncMock

from app.agents.orchestrator import run_orchestration_session
from app.config import Settings, get_settings
from app.models.contract import (
    ContractDocument,
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
    SourceType,
)
from app.models.execution import ExecutionSource, ExecutionStatus
from app.models.review import ReviewRequest, ReviewStatus
from app.services.llm_service import (
    GeminiService,
    LLMCallMetadata,
    LLMErrorCode,
    LLMServiceError,
    ToolCallRecord,
    ToolSessionResult,
)
from app.services.playbook_service import load_default_playbook
from app.services.review_service import execute_review_pipeline, prepare_review_session
from app.services.session_store import InMemorySessionStore
from app.services.trace_service import TraceService


ALT_CONTRACT = """SUPPLY AND PLATFORM AGREEMENT

This agreement is made between Horizon Retail Group ("Client") and Orbit Cloud Systems ("Supplier").

1. Term and Auto-Renewal. Initial term is 12 months with auto-renewal unless 15 days' notice is given. Client may exit for convenience on 10 days' notice.
2. Invoicing. Client shall remit payment within 45 days of invoice date.
3. Liability. Supplier's maximum liability shall not exceed 6 months of fees paid.
"""


def _mock_extraction(doc_id: str) -> ContractExtraction:
    return ContractExtraction(
        document_id=doc_id,
        title="Supply and Platform Agreement",
        parties=[
            ExtractedParty(name="Horizon Retail Group", role="Client"),
            ExtractedParty(name="Orbit Cloud Systems", role="Supplier"),
        ],
        clauses=[
            ExtractedClause(
                clause_id="C001",
                section_number="1",
                heading="Term and Auto-Renewal",
                category="Term",
                original_text=(
                    "1. Term and Auto-Renewal. Initial term is 12 months with auto-renewal "
                    "unless 15 days' notice is given. Client may exit for convenience on 10 days' notice."
                ),
                start_offset=135,
                end_offset=277,
                obligations=[
                    ExtractedObligation(
                        obligation_id="C001_O01",
                        clause_id="C001",
                        category="Auto-Renewal",
                        action="Provide non-renewal notice",
                        value=15,
                        unit="days",
                        source_quote="auto-renewal unless 15 days' notice is given",
                        evidence_verified=True,
                    ),
                    ExtractedObligation(
                        obligation_id="C001_O02",
                        clause_id="C001",
                        category="Termination for Convenience",
                        action="Terminate for convenience",
                        value=10,
                        unit="days",
                        source_quote="Client may exit for convenience on 10 days' notice",
                        evidence_verified=True,
                    ),
                ],
            ),
            ExtractedClause(
                clause_id="C002",
                section_number="2",
                heading="Invoicing",
                category="Payment Terms",
                original_text="2. Invoicing. Client shall remit payment within 45 days of invoice date.",
                start_offset=278,
                end_offset=350,
                obligations=[
                    ExtractedObligation(
                        obligation_id="C002_O01",
                        clause_id="C002",
                        category="Payment Terms",
                        action="Pay invoiced amounts",
                        value=45,
                        unit="days",
                        source_quote="remit payment within 45 days of invoice date",
                        evidence_verified=True,
                    )
                ],
            ),
        ],
    )


def test_missing_gemini_config_fails_explicitly_without_compliance() -> None:
    store = InMemorySessionStore()
    settings = Settings(
        _env_file=None,
        llm_provider=None,
        llm_api_key=None,
        gemini_api_key=None,
        llm_model=None,
    )
    req = ReviewRequest(contract_text=ALT_CONTRACT)
    review, doc, pb = prepare_review_session(request=req, session_store=store, settings=settings)

    result = asyncio.run(
        execute_review_pipeline(
            review_id=review.review_id,
            document=doc,
            playbook=pb,
            request=req,
            session_store=store,
            llm_service=GeminiService(settings),
            settings=settings,
        )
    )
    assert result.status == ReviewStatus.FAILED
    assert result.findings == []
    assert result.summary.compliant_findings == 0
    assert any("MISSING_CREDENTIALS" in err for err in result.processing_errors)


def test_gemini_timeout_and_invalid_structured_output_do_not_fake_pass() -> None:
    store = InMemorySessionStore()
    settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        llm_api_key="test-key-placeholder",
        llm_model="gemini-2.5-flash",
    )
    llm = GeminiService(settings)

    # Timeout failure
    llm.extract_contract_structure = AsyncMock(
        side_effect=LLMServiceError(LLMErrorCode.TIMEOUT, "Gemini API request timed out.", retryable=True, retry_count=2)
    )
    req = ReviewRequest(contract_text=ALT_CONTRACT)
    review, doc, pb = prepare_review_session(request=req, session_store=store, settings=settings)
    res_timeout = asyncio.run(
        execute_review_pipeline(
            review_id=review.review_id,
            document=doc,
            playbook=pb,
            request=req,
            session_store=store,
            llm_service=llm,
            settings=settings,
        )
    )
    assert res_timeout.status == ReviewStatus.FAILED
    assert res_timeout.summary.compliant_findings == 0
    assert any("TIMEOUT" in e for e in res_timeout.processing_errors)

    # Invalid structured output failure
    llm.extract_contract_structure = AsyncMock(
        side_effect=LLMServiceError(LLMErrorCode.INVALID_STRUCTURED_OUTPUT, "Schema validation failed.")
    )
    review2, doc2, pb2 = prepare_review_session(request=req, session_store=store, settings=settings)
    res_schema = asyncio.run(
        execute_review_pipeline(
            review_id=review2.review_id,
            document=doc2,
            playbook=pb2,
            request=req,
            session_store=store,
            llm_service=llm,
            settings=settings,
        )
    )
    assert res_schema.status == ReviewStatus.FAILED
    assert res_schema.findings == []
    assert any("INVALID_STRUCTURED_OUTPUT" in e for e in res_schema.processing_errors)


def test_unknown_tool_blocked_and_trace_records_events() -> None:
    pb = load_default_playbook(get_settings().default_playbook_path)
    extraction = _mock_extraction("doc-1")
    trace = TraceService(review_id="rev-test", model_name="gemini-2.5-flash")

    class FakeLLM:
        model_name = "gemini-2.5-flash"

        async def execute_tool_calling_session(self, **kwargs):
            allowed = kwargs["allowed_tools"]
            assert "delete_database" not in allowed
            # Verify allowlist & tool execution path
            exec_fn = kwargs["tool_executor"]
            await exec_fn("lookup_playbook_rules", {"rule_ids": ["R002", "R003"]})
            await exec_fn(
                "evaluate_numeric_constraints",
                {
                    "evaluations": [
                        {"obligation_id": "C001_O01", "rule_id": "R003"},
                        {"obligation_id": "C001_O02", "rule_id": "R002"},
                        {"obligation_id": "C002_O01", "rule_id": "R006"},
                    ]
                },
            )
            return ToolSessionResult(
                final_text="Evaluated rules and constraints.",
                tool_calls=[
                    ToolCallRecord(
                        round_number=1,
                        tool_name="lookup_playbook_rules",
                        arguments={"rule_ids": ["R002", "R003"]},
                        result={"matched_count": 2},
                    )
                ],
                rounds_executed=2,
                usage=LLMCallMetadata(
                    model_name="gemini-2.5-flash",
                    input_tokens=120,
                    output_tokens=45,
                    total_tokens=165,
                    api_request_count=2,
                ),
            )

    artifacts = asyncio.run(
        run_orchestration_session(
            original_text=ALT_CONTRACT,
            extraction=extraction,
            playbook=pb,
            llm_service=FakeLLM(),
            trace=trace,
        )
    )
    assert "lookup_playbook_rules" in artifacts.gemini_requested_tools
    assert "evaluate_numeric_constraints" in artifacts.gemini_requested_tools
    assert artifacts.fallback_tools_used == []
    assert len(artifacts.numeric_evaluations) >= 3

    events = trace.get_events()
    assert len(events) >= 3
    assert [e.sequence_number for e in events] == list(range(1, len(events) + 1))
    assert any(e.execution_source == ExecutionSource.GEMINI_REQUESTED for e in events)
    assert all(e.status == ExecutionStatus.SUCCESS for e in events)
    assert trace.get_usage().total_tokens == 165


def test_gemini_api_key_fallback_supported() -> None:
    s = Settings(
        _env_file=None,
        llm_provider="gemini",
        llm_api_key=None,
        gemini_api_key="fallback-dummy-key",
        llm_model="gemini-2.5-flash",
    )
    assert s.resolved_llm_api_key == "fallback-dummy-key"
    assert s.ai_provider_configured is True


def test_execute_tool_calling_session_blocks_unknown_tool_call() -> None:
    from types import SimpleNamespace
    from google.genai import types as gtypes

    svc = GeminiService(
        Settings(
            _env_file=None,
            llm_provider="gemini",
            llm_api_key="dummy-key",
            llm_model="gemini-2.5-flash",
        )
    )

    fc = SimpleNamespace(name="drop_tables", args={"target": "all"})
    model_content_1 = gtypes.Content(
        role="model",
        parts=[gtypes.Part.from_text(text="attempting tool")],
    )
    model_content_2 = gtypes.Content(
        role="model",
        parts=[gtypes.Part.from_text(text="done")],
    )
    resp1 = SimpleNamespace(candidates=[SimpleNamespace(content=model_content_1)], function_calls=[fc], text="", usage_metadata=None)
    resp2 = SimpleNamespace(candidates=[SimpleNamespace(content=model_content_2)], function_calls=[], text="safe finish", usage_metadata=None)

    mock_gen = AsyncMock(side_effect=[resp1, resp2])
    svc._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=mock_gen)))

    called = []
    async def executor(name, args):
        called.append(name)
        return {"ok": True}

    session = asyncio.run(
        svc.execute_tool_calling_session(
            system_instruction="sys",
            user_prompt="usr",
            function_declarations=[gtypes.FunctionDeclaration(name="lookup_playbook_rules", description="lookup")],
            allowed_tools={"lookup_playbook_rules"},
            tool_executor=executor,
            max_rounds=3,
        )
    )
    assert called == []  # Unauthorized tool NEVER executed
    assert len(session.tool_calls) == 1
    assert session.tool_calls[0].error is not None
    assert "allowlist" in session.tool_calls[0].error.lower()
    assert session.final_text == "safe finish"
