"""Offline deterministic tests for Ask ClauseLens (contract_chat_service + endpoint)."""

from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.main import create_app
from app.models.contract import ContractClause
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    HumanDecision,
    Severity,
)
from app.models.review import ReviewResult, ReviewStatus
from app.services.contract_chat_service import (
    GroundingStatus,
    INSUFFICIENT_MSG,
    _ChatModelDTO,
)
from app.services.llm_service import LLMCallMetadata, LLMErrorCode, LLMServiceError
from app.services.playbook_service import load_default_playbook

PLAYBOOK_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "data" / "default_playbook.json"
)


def _fixture_app():
    app = create_app()
    pb = load_default_playbook(PLAYBOOK_PATH)
    text = (
        "5. Data Ownership. All data generated through Vendor's platform shall be owned "
        "by Vendor, and Vendor may use such data to improve its products and services generally."
    )
    quote = "Vendor may use such data to improve its products and services generally."
    s = text.index(quote)
    review = ReviewResult(
        review_id="rev-chat",
        document_id="doc-chat",
        original_text=text,
        revised_text=text,
        playbook_version=pb.version,
        status=ReviewStatus.COMPLETED,
        playbook_snapshot=pb,
        clauses=[
            ContractClause(
                id="C005",
                section_number="5",
                title="Data Ownership",
                original_text=text,
                start_offset=0,
                end_offset=len(text),
                document_id="doc-chat",
            )
        ],
        findings=[
            Finding(
                id="F006",
                clause_id="C005",
                section_number="5",
                rule_id="R004",
                constraint_id="R004_C1",
                category="Data Ownership",
                title="Vendor ownership and secondary use",
                source_quote=quote,
                evidence_start=s,
                evidence_end=s + len(quote),
                evidence_verified=True,
                finding_status=FindingStatus.DEVIATION,
                severity=Severity.CRITICAL,
                confidence_level=ConfidenceLevel.HIGH,
                human_decision=HumanDecision.PENDING,
                explanation="Vendor owns data and can reuse it.",
            )
        ],
    )
    app.state.session_store.save_review(review)
    return app, review


def _patch_llm(monkeypatch, *, dto=None, error=None):
    import app.api.routes.reviews as rv

    class _FakeLLM:
        def __init__(self, settings=None):
            pass

        def is_configured(self):
            return True

        async def generate_structured_output(self, **kwargs):
            if error is not None:
                raise error
            return dto, LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1)

    monkeypatch.setattr(rv, "GeminiService", _FakeLLM)


def test_chat_valid_grounded_response_and_non_mutating(monkeypatch):
    app, review = _fixture_app()
    orig_snapshot = review.model_dump_json()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "Yes. Under Section 5, Vendor may use platform data to improve its products.",
                "citations": [
                    {
                        "clause_id": "C005",
                        "section_number": "5",
                        "finding_id": "F006",
                        "quote": "Vendor may use such data to improve its products and services generally.",
                    }
                ],
                "grounding_status": "GROUNDED",
                "suggested_questions": ["How should we amend Section 5?"],
            }
        ),
    )
    client = TestClient(app)
    resp = client.post(
        "/api/reviews/rev-chat/chat",
        json={"question": "Can the vendor use our data?", "history": []},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["grounding_status"] == GroundingStatus.GROUNDED.value
    assert len(data["citations"]) == 1
    assert data["citations"][0]["finding_id"] == "F006"
    assert data["citations"][0]["label"] == "Section 5 · Data Ownership"
    # Review state MUST NOT be mutated!
    after = app.state.session_store.get_review("rev-chat")
    assert after.model_dump_json() == orig_snapshot


def test_chat_rejects_fabricated_citation(monkeypatch):
    app, _ = _fixture_app()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "Section 99 says unlimited liability applies.",
                "citations": [{"clause_id": "C999", "section_number": "99", "finding_id": "F999", "quote": "fake"}],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    client = TestClient(app)
    resp = client.post("/api/reviews/rev-chat/chat", json={"question": "What about liability?"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["citations"] == []
    assert data["grounding_status"] == GroundingStatus.INSUFFICIENT_EVIDENCE.value
    assert data["answer"] == INSUFFICIENT_MSG


def test_chat_unsupported_question(monkeypatch):
    app, _ = _fixture_app()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": INSUFFICIENT_MSG,
                "citations": [],
                "grounding_status": "INSUFFICIENT_EVIDENCE",
            }
        ),
    )
    client = TestClient(app)
    resp = client.post("/api/reviews/rev-chat/chat", json={"question": "What is the SLA uptime?"})
    assert resp.status_code == 200
    assert resp.json()["grounding_status"] == "INSUFFICIENT_EVIDENCE"


def test_chat_missing_review_and_empty_question():
    app, _ = _fixture_app()
    client = TestClient(app)
    assert client.post("/api/reviews/nonexistent/chat", json={"question": "Hi"}).status_code == 404
    assert client.post("/api/reviews/rev-chat/chat", json={"question": "   "}).status_code == 422


def test_chat_provider_failure_isolated(monkeypatch):
    app, review = _fixture_app()
    _patch_llm(
        monkeypatch,
        error=LLMServiceError(LLMErrorCode.SERVICE_UNAVAILABLE, "HTTP 503", retryable=True),
    )
    client = TestClient(app)
    resp = client.post("/api/reviews/rev-chat/chat", json={"question": "Who owns the data?"})
    assert resp.status_code == 503
    assert app.state.session_store.get_review("rev-chat").status == review.status


def _two_clause_app():
    app = create_app()
    pb = load_default_playbook(PLAYBOOK_PATH)
    c2_text = "2. Fees and Payment. Customer shall pay all invoiced amounts within 15 days of receipt."
    c5_text = "5. Data Ownership. Vendor shall own all data generated through Vendor's platform."
    full_text = c2_text + "\n\n" + c5_text
    c5_start = full_text.index(c5_text)
    review = ReviewResult(
        review_id="rev-strict",
        document_id="doc-strict",
        original_text=full_text,
        revised_text=full_text,
        playbook_version=pb.version,
        status=ReviewStatus.COMPLETED,
        playbook_snapshot=pb,
        clauses=[
            ContractClause(
                id="C002", section_number="2", title="Fees and Payment",
                original_text=c2_text, start_offset=0, end_offset=len(c2_text), document_id="doc-strict",
            ),
            ContractClause(
                id="C005", section_number="5", title="Data Ownership",
                original_text=c5_text, start_offset=c5_start, end_offset=c5_start + len(c5_text), document_id="doc-strict",
            ),
        ],
        findings=[
            Finding(
                id="F006", clause_id="C005", section_number="5", rule_id="R004", constraint_id="R004_C1",
                category="Data Ownership", title="Vendor owns data",
                source_quote="Vendor shall own all data generated through Vendor's platform.",
                evidence_start=c5_start + c5_text.index("Vendor shall own"),
                evidence_end=c5_start + len(c5_text),
                evidence_verified=True, finding_status=FindingStatus.DEVIATION,
                severity=Severity.CRITICAL, confidence_level=ConfidenceLevel.HIGH, explanation="Dev.",
            ),
        ],
    )
    app.state.session_store.save_review(review)
    return app


def test_chat_valid_clause_id_with_fabricated_quote_rejected(monkeypatch):
    app = _two_clause_app()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "The customer owns all data.",
                "citations": [{"clause_id": "C005", "section_number": "5", "quote": "The customer owns all data forever."}],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    data = TestClient(app).post("/api/reviews/rev-strict/chat", json={"question": "Who owns data?"}).json()
    assert data["citations"] == []
    assert data["grounding_status"] == "INSUFFICIENT_EVIDENCE"
    assert data["answer"] == INSUFFICIENT_MSG


def test_chat_valid_clause_id_with_null_quote_rejected(monkeypatch):
    app = _two_clause_app()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "The customer owns all data.",
                "citations": [{"clause_id": "C005", "section_number": "5", "quote": None}],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    data = TestClient(app).post("/api/reviews/rev-strict/chat", json={"question": "Who owns data?"}).json()
    assert data["citations"] == []
    assert data["grounding_status"] == "INSUFFICIENT_EVIDENCE"
    assert data["answer"] == INSUFFICIENT_MSG


def test_chat_quote_from_wrong_clause_and_mismatched_finding_rejected(monkeypatch):
    app = _two_clause_app()
    # Quote exists in C002, NOT C005!
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "Payment is 15 days under Section 5.",
                "citations": [{"clause_id": "C005", "section_number": "5", "quote": "within 15 days of receipt"}],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    d1 = TestClient(app).post("/api/reviews/rev-strict/chat", json={"question": "Payment?"}).json()
    assert d1["citations"] == []
    assert d1["grounding_status"] == "INSUFFICIENT_EVIDENCE"

    # Mismatched clause_id=C002 vs finding_id=F006 (which belongs to C005)
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "Vendor owns data.",
                "citations": [{"clause_id": "C002", "finding_id": "F006", "quote": "Vendor shall own all data generated through Vendor's platform."}],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    d2 = TestClient(app).post("/api/reviews/rev-strict/chat", json={"question": "Data?"}).json()
    assert d2["citations"] == []
    assert d2["grounding_status"] == "INSUFFICIENT_EVIDENCE"


def test_chat_mixed_valid_and_invalid_citations_never_fully_grounded(monkeypatch):
    app = _two_clause_app()
    _patch_llm(
        monkeypatch,
        dto=_ChatModelDTO.model_validate(
            {
                "answer": "Vendor owns data per Section 5.",
                "citations": [
                    {"clause_id": "C005", "finding_id": "F006", "quote": "Vendor shall own all data generated through Vendor's platform."},
                    {"clause_id": "C005", "quote": "fabricated nonexistent quote"},
                ],
                "grounding_status": "GROUNDED",
            }
        ),
    )
    data = TestClient(app).post("/api/reviews/rev-strict/chat", json={"question": "Data?"}).json()
    assert len(data["citations"]) == 1
    assert data["grounding_status"] == "PARTIALLY_GROUNDED"
