"""Comprehensive offline Phase 3 regression tests.

Covers policy reconciliation, party-aware interpretation, mandatory escalation,
independent redline validation, overlap conflict detection, human decisions,
document preview, advisory separation, DOCX/JSON export, and policy simulation.
"""

import asyncio
from copy import deepcopy
import hashlib
from io import BytesIO
import json

from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.agents.orchestrator import run_orchestration_session
from app.config import get_settings
from app.main import create_app
from app.models.contract import (
    ContractClause,
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
)
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    HumanDecision,
    RecommendedAction,
    ReplacementValidationStatus,
    Severity,
)
from app.models.review import (
    DecisionAction,
    ExportRequest,
    HumanDecisionUpdateRequest,
    ReviewResult,
    ReviewStatus,
    SimulationRequest,
)
from app.services.export_service import export_review
from app.services.llm_service import LLMCallMetadata, ToolCallRecord, ToolSessionResult
from app.services.playbook_service import load_default_playbook
from app.services.reconciliation_service import reconcile_policy_outcomes
from app.services.redline_service import (
    apply_human_decision,
    build_proposed_edits,
    build_review_preview,
    reconstruct_revised_text,
)
from app.services.review_service import compute_review_summary, refresh_review_metrics
from app.services.simulator_service import simulate_playbook_changes
from app.services.trace_service import TraceService
from app.tools.policy_coverage import check_policy_coverage
from app.tools.redline_validator import validate_redline
from app.tools.uncertainty_engine import apply_uncertainty_gates


FIXTURE_TEXT = (
    "PLATFORM SERVICES AGREEMENT\n\n"
    "1. Term and Exit. Initial term is 12 months with auto-renewal unless 10 days' prior notice is given. "
    "Either party may exit for convenience on 7 days' written notice.\n\n"
    "2. Payments. Client pays invoices within 15 days of receipt. Late fee is 2% per month.\n\n"
    "3. Liability. Supplier's total liability shall not exceed 3 months of fees paid.\n\n"
    "4. Law. Governed by the laws of Supplier's headquarters.\n"
)


def _playbook():
    return load_default_playbook(get_settings().default_playbook_path)


def _fixture_review() -> ReviewResult:
    pb = _playbook()
    doc_hash = hashlib.sha256(FIXTURE_TEXT.encode("utf-8")).hexdigest()
    c1_start = FIXTURE_TEXT.index("1. Term and Exit.")
    c1_end = FIXTURE_TEXT.index("\n\n2. Payments.")
    c2_start = FIXTURE_TEXT.index("2. Payments.")
    c2_end = FIXTURE_TEXT.index("\n\n3. Liability.")
    c3_start = FIXTURE_TEXT.index("3. Liability.")
    c3_end = FIXTURE_TEXT.index("\n\n4. Law.")

    clauses = [
        ContractClause(id="C001", section_number="1", title="Term and Exit", original_text=FIXTURE_TEXT[c1_start:c1_end], start_offset=c1_start, end_offset=c1_end, document_id="doc-fix"),
        ContractClause(id="C002", section_number="2", title="Payments", original_text=FIXTURE_TEXT[c2_start:c2_end], start_offset=c2_start, end_offset=c2_end, document_id="doc-fix"),
        ContractClause(id="C003", section_number="3", title="Liability", original_text=FIXTURE_TEXT[c3_start:c3_end], start_offset=c3_start, end_offset=c3_end, document_id="doc-fix"),
    ]
    extraction = ContractExtraction(
        document_id="doc-fix",
        title="Platform Services Agreement",
        parties=[
            ExtractedParty(name="Client", role="Buyer"),
            ExtractedParty(name="Supplier", role="Vendor"),
        ],
        clauses=[
            ExtractedClause(
                clause_id="C002",
                section_number="2",
                heading="Payments",
                original_text=clauses[1].original_text,
                start_offset=c2_start,
                end_offset=c2_end,
                obligations=[
                    ExtractedObligation(
                        obligation_id="C002_O01",
                        clause_id="C002",
                        category="Payment Terms",
                        subject_party="Client",
                        action="Pay invoices",
                        value=15,
                        unit="days",
                        source_quote="Client pays invoices within 15 days of receipt.",
                        source_start=FIXTURE_TEXT.index("Client pays invoices"),
                        source_end=FIXTURE_TEXT.index("Client pays invoices") + len("Client pays invoices within 15 days of receipt."),
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C003",
                section_number="3",
                heading="Liability",
                original_text=clauses[2].original_text,
                start_offset=c3_start,
                end_offset=c3_end,
                obligations=[
                    ExtractedObligation(
                        obligation_id="C003_O01",
                        clause_id="C003",
                        category="Limitation of Liability",
                        subject_party="Supplier",
                        action="Cap liability",
                        value=3,
                        unit="months",
                        source_quote="Supplier's total liability shall not exceed 3 months of fees paid.",
                        source_start=FIXTURE_TEXT.index("Supplier's total liability"),
                        source_end=FIXTURE_TEXT.index("Supplier's total liability") + len("Supplier's total liability shall not exceed 3 months of fees paid."),
                        evidence_verified=True,
                    )
                ],
            ),
        ],
    )

    f1 = Finding(
        id="F001",
        clause_id="C001",
        section_number="1",
        rule_id="R003",
        constraint_id="R003_C1",
        category="Auto-Renewal",
        title="Short renewal notice",
        source_quote="10 days' prior notice",
        evidence_start=FIXTURE_TEXT.index("10 days' prior notice"),
        evidence_end=FIXTURE_TEXT.index("10 days' prior notice") + len("10 days' prior notice"),
        evidence_verified=True,
        replacement_target="10 days' prior notice",
        target_start=FIXTURE_TEXT.index("10 days' prior notice"),
        target_end=FIXTURE_TEXT.index("10 days' prior notice") + len("10 days' prior notice"),
        suggested_replacement="30 days' prior notice",
        explanation="Notice is below 30 days.",
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
        mandatory_escalation=True,
    )
    f2 = Finding(
        id="F002",
        clause_id="C001",
        section_number="1",
        rule_id="R002",
        constraint_id="R002_C1",
        category="Termination for Convenience",
        title="Short exit notice",
        source_quote="7 days' written notice",
        evidence_start=FIXTURE_TEXT.index("7 days' written notice"),
        evidence_end=FIXTURE_TEXT.index("7 days' written notice") + len("7 days' written notice"),
        evidence_verified=True,
        replacement_target="7 days' written notice",
        target_start=FIXTURE_TEXT.index("7 days' written notice"),
        target_end=FIXTURE_TEXT.index("7 days' written notice") + len("7 days' written notice"),
        suggested_replacement="30 days' written notice",
        explanation="Termination notice is below 30 days.",
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
        mandatory_escalation=False,
    )
    f3 = Finding(
        id="F003",
        clause_id="C002",
        section_number="2",
        rule_id="R006",
        constraint_id="R006_C1",
        obligation_id="C002_O01",
        category="Payment Terms",
        title="Net 15 below Net 30",
        source_quote="within 15 days of receipt",
        evidence_start=FIXTURE_TEXT.index("within 15 days of receipt"),
        evidence_end=FIXTURE_TEXT.index("within 15 days of receipt") + len("within 15 days of receipt"),
        evidence_verified=True,
        numeric_evaluation={"comparison_result": "FAIL", "actual_value": 15, "actual_unit": "days", "required_value": 30, "required_unit": "days", "operator": "gte"},
        numeric_outcome="FAIL",
        semantic_outcome="FAIL",
        replacement_target="within 15 days of receipt",
        target_start=FIXTURE_TEXT.index("within 15 days of receipt"),
        target_end=FIXTURE_TEXT.index("within 15 days of receipt") + len("within 15 days of receipt"),
        suggested_replacement="within 30 days of receipt",
        explanation="Net 15 violates Net 30 policy.",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
        mandatory_escalation=False,
    )
    f4 = Finding(
        id="F004",
        clause_id="C002",
        section_number="2",
        category="Late Payment Interest",
        title="High late fee rate outside playbook",
        source_quote="Late fee is 2% per month.",
        evidence_start=FIXTURE_TEXT.index("Late fee is 2% per month."),
        evidence_end=FIXTURE_TEXT.index("Late fee is 2% per month.") + len("Late fee is 2% per month."),
        evidence_verified=True,
        explanation="Playbook does not set a late fee cap; commercially notable.",
        severity=Severity.LOW,
        finding_status=FindingStatus.OUTSIDE_PLAYBOOK,
        confidence_level=ConfidenceLevel.MEDIUM,
        is_advisory=True,
    )

    # Validate replacements up front
    rules_by_id = {r.id: r for r in pb.rules}
    for f in (f1, f2, f3):
        rep = validate_redline(f, FIXTURE_TEXT, rule=rules_by_id.get(f.rule_id), parties=extraction.parties)
        f.redline_validation = rep
        f.replacement_validation_status = rep.status
        f.replacement_verified = rep.status == ReplacementValidationStatus.VERIFIED

    review = ReviewResult(
        review_id="rev-fixture",
        document_id="doc-fix",
        document_hash=doc_hash,
        original_text=FIXTURE_TEXT,
        revised_text=FIXTURE_TEXT,
        playbook_version=pb.version,
        status=ReviewStatus.COMPLETED,
        contract_metadata={"title": "Platform Services Agreement"},
        playbook_snapshot=pb,
        clauses=clauses,
        extraction=extraction,
        findings=[f1, f2, f3, f4],
    )
    edits, conflicts = build_proposed_edits(review)
    review.proposed_edits = edits
    review.edit_conflicts = conflicts
    refresh_review_metrics(review)
    return review


def test_reconciliation_numeric_pass_with_party_scope_ambiguity() -> None:
    review = _fixture_review()
    # Deterministic PASS on R001_C1 (3 months <= 12 months), NO Gemini finding emitted!
    numeric_evals = [
        {
            "rule_id": "R001",
            "constraint_id": "R001_C1",
            "obligation_id": "C003_O01",
            "comparison_result": "PASS",
            "actual_value": 3,
            "actual_unit": "months",
            "required_value": 12,
            "required_unit": "months",
            "operator": "lte",
            "explanation": "3 months <= 12 months maximum.",
        }
    ]
    reconciled, rows = reconcile_policy_outcomes(
        playbook=review.playbook_snapshot,
        extraction=review.extraction,
        findings=review.findings,
        numeric_evaluations=numeric_evals,
        not_applicable_rule_ids=set(),
    )
    r001_findings = [f for f in reconciled if f.rule_id == "R001"]
    assert len(r001_findings) == 1
    rf = r001_findings[0]
    # Numeric PASS MUST remain distinct from semantic ambiguity (policy doesn't specify party scope)!
    assert rf.numeric_outcome == "PASS"
    assert rf.semantic_outcome == "AMBIGUOUS"
    assert rf.finding_status == FindingStatus.HUMAN_REVIEW
    assert rf.conclusion_source == "BACKEND_RECONCILED_REVIEW"
    assert any(r["rule_id"] == "R001" and r["numeric_outcome"] == "PASS" for r in rows)


def test_mandatory_escalation_despite_high_confidence_and_enforced_on_api() -> None:
    pb = _playbook()
    r006 = next(r for r in pb.rules if r.id == "R006")
    finding = Finding(
        id="F1",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Net 15 deviation",
        explanation="Violates Net 30.",
        source_quote="within 15 days",
        evidence_verified=True,
        suggested_replacement="within 30 days",
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(finding, rule=r006)
    assert finding.confidence_level == ConfidenceLevel.HIGH
    assert finding.mandatory_escalation is True
    assert finding.verification_checks["mandatory_escalation"] is True
    assert finding.recommended_action == RecommendedAction.SUGGEST_EDIT

    app = create_app()
    rev = _fixture_review()
    app.state.session_store.save_review(rev)
    client = TestClient(app)

    # F001 has mandatory_escalation=True -> backend MUST return 409 without override
    resp_block = client.patch(
        "/api/reviews/rev-fixture/findings/F001",
        json={"action": "ACCEPT"},
    )
    assert resp_block.status_code == 409
    assert resp_block.json()["detail"]["code"] == "MANDATORY_ESCALATION_REQUIRED"

    # Explicit override with reviewer notes allowed
    resp_ok = client.patch(
        "/api/reviews/rev-fixture/findings/F001",
        json={
            "action": "ACCEPT",
            "confirm_escalation_override": True,
            "reviewer_notes": "Approved for prototype test after finance review.",
        },
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["human_decision"] == "ACCEPTED"


def test_redline_validator_numeric_preservation_target_and_placeholder() -> None:
    pb = _playbook()
    r006 = next(r for r in pb.rules if r.id == "R006")
    r007 = next(r for r in pb.rules if r.id == "R007")
    text = (
        "1. Payment. Client pays within 15 days of receipt. Late interest 2% per month.\n"
        "2. Notice. Notice is 15 days. Notice is 15 days.\n"
        "3. Law. Governed by Supplier home law."
    )
    # Valid numeric replacement (passes Net 30 boundary)
    f_ok = Finding(
        id="F1",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Net 15",
        explanation="Too short",
        replacement_target="within 15 days of receipt",
        suggested_replacement="within 30 days of receipt",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    rep_ok = validate_redline(f_ok, text, rule=r006)
    assert rep_ok.status == ReplacementValidationStatus.VERIFIED
    assert rep_ok.post_edit_numeric_result == "PASS"

    # Invalid numeric replacement (still violates Net 30)
    f_bad = f_ok.model_copy(update={"suggested_replacement": "within 20 days of receipt"})
    rep_bad = validate_redline(f_bad, text, rule=r006)
    assert rep_bad.status == ReplacementValidationStatus.INVALID
    assert rep_bad.post_edit_numeric_result == "FAIL"

    # Unrelated numeric value dropped -> REQUIRES_REVIEW
    f_drop = f_ok.model_copy(
        update={
            "replacement_target": "Client pays within 15 days of receipt. Late interest 2% per month.",
            "suggested_replacement": "Client pays within 30 days of receipt.",
        }
    )
    rep_drop = validate_redline(f_drop, text, rule=r006)
    assert rep_drop.status == ReplacementValidationStatus.REQUIRES_REVIEW
    assert any(not c.passed and c.check_name == "unrelated_numbers_preserved" for c in rep_drop.validation_checks)

    # Ambiguous repeated target without enclosing window -> INVALID
    f_amb = f_ok.model_copy(update={"replacement_target": "Notice is 15 days."})
    rep_amb = validate_redline(f_amb, text, rule=r006)
    assert rep_amb.status == ReplacementValidationStatus.INVALID
    assert rep_amb.ambiguous_target is True

    # Unknown jurisdiction placeholder -> INVALID
    f_jur = Finding(
        id="F2",
        rule_id="R007",
        constraint_id="R007_C1",
        category="Governing Law",
        title="Law",
        explanation="Home law",
        replacement_target="Governed by Supplier home law.",
        suggested_replacement="Governed by the laws of [TBD jurisdiction].",
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.MEDIUM,
    )
    rep_jur = validate_redline(f_jur, text, rule=r007)
    assert rep_jur.status == ReplacementValidationStatus.INVALID


def test_non_overlapping_edits_conflict_detection_idempotence_edit_reject_reset() -> None:
    review = _fixture_review()

    # Non-overlapping edits F001 & F002 inside the SAME clause C001 must BOTH apply cleanly!
    apply_human_decision(
        review,
        "F001",
        HumanDecisionUpdateRequest(
            action=DecisionAction.ACCEPT,
            confirm_escalation_override=True,
            reviewer_notes="Override approved in test fixture.",
        ),
    )
    apply_human_decision(review, "F002", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    preview = build_review_preview(review)
    assert "30 days' prior notice" in preview.revised_text
    assert "30 days' written notice" in preview.revised_text
    assert "10 days' prior notice" not in preview.revised_text
    assert "7 days' written notice" not in preview.revised_text
    # Original text remains immutable!
    assert "10 days' prior notice" in preview.original_text

    # Idempotent repeated ACCEPT
    v_before = review.document_version
    apply_human_decision(review, "F002", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    assert review.document_version == v_before

    # Overlapping edit F_OVERLAP targeting overlapping span inside F002 must return conflict!
    f_ov = Finding(
        id="F_OV",
        clause_id="C001",
        section_number="1",
        rule_id="R002",
        category="Termination for Convenience",
        title="Overlapping edit",
        explanation="Overlaps F002",
        replacement_target="on 7 days' written notice",
        target_start=FIXTURE_TEXT.index("on 7 days' written notice"),
        target_end=FIXTURE_TEXT.index("on 7 days' written notice") + len("on 7 days' written notice"),
        suggested_replacement="on 45 days' written notice",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    review.findings.append(f_ov)
    try:
        apply_human_decision(review, "F_OV", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
        raise AssertionError("Expected overlap conflict error")
    except Exception as exc:
        assert getattr(exc, "code", None) == "OVERLAPPING_EDIT_CONFLICT"

    # Stale document hash rejected
    try:
        apply_human_decision(
            review,
            "F003",
            HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT, document_hash="stale-hash-000"),
        )
        raise AssertionError("Expected stale document hash error")
    except Exception as exc:
        assert getattr(exc, "code", None) == "STALE_DOCUMENT_HASH"

    # Reject preserves original text
    apply_human_decision(review, "F003", HumanDecisionUpdateRequest(action=DecisionAction.REJECT, reviewer_notes="Keep Net 15"))
    assert "within 15 days of receipt" in build_review_preview(review).revised_text

    # Edit re-runs validation & preserves original AI replacement & stays EDITED (not auto-accepted)
    apply_human_decision(review, "F003", HumanDecisionUpdateRequest(action=DecisionAction.EDIT, replacement_text="within 45 days of receipt"))
    f003 = next(f for f in review.findings if f.id == "F003")
    assert f003.human_decision == HumanDecision.EDITED
    assert f003.original_ai_replacement == "within 30 days of receipt"
    assert f003.replacement_validation_status == ReplacementValidationStatus.VERIFIED
    assert "within 15 days of receipt" in build_review_preview(review).revised_text  # Not yet accepted!

    # Reset restores original text and original AI suggestion
    apply_human_decision(review, "F001", HumanDecisionUpdateRequest(action=DecisionAction.RESET))
    apply_human_decision(review, "F002", HumanDecisionUpdateRequest(action=DecisionAction.RESET))
    apply_human_decision(review, "F003", HumanDecisionUpdateRequest(action=DecisionAction.RESET))
    assert build_review_preview(review).revised_text == FIXTURE_TEXT
    assert f003.suggested_replacement == "within 30 days of receipt"


def test_advisory_excluded_from_deviations_and_accepted_semantic_not_auto_resolved() -> None:
    review = _fixture_review()
    refresh_review_metrics(review)
    # F001, F002, F003 are deviations; F004 is OUTSIDE_PLAYBOOK advisory.
    assert review.summary.deviations == 3
    assert review.summary.advisory_observations == 1

    # Semantic edit without numeric post-edit PASS does not auto-count as validated resolution
    f_sem = Finding(
        id="F_SEM",
        clause_id="C002",
        category="Data Ownership",
        title="Semantic clause",
        explanation="Needs legal review",
        replacement_target="Late fee is 2% per month.",
        suggested_replacement="Late fee is capped by mutual written agreement.",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.MEDIUM,
    )
    review.findings.append(f_sem)
    apply_human_decision(review, "F_SEM", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    assert f_sem.human_decision == HumanDecision.ACCEPTED
    assert f_sem.post_edit_resolved is False


def test_docx_and_json_export_and_reopen() -> None:
    review = _fixture_review()
    # Accept F002 (30 days' written notice), reject F003 (keeps 15 days)
    apply_human_decision(review, "F002", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    apply_human_decision(review, "F003", HumanDecisionUpdateRequest(action=DecisionAction.REJECT, reviewer_notes="Approved exception"))
    refresh_review_metrics(review)

    docx_bytes, mime, filename = export_review(review, ExportRequest(format="docx"))
    assert mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert filename.endswith(".docx")

    reopened = DocxDocument(BytesIO(docx_bytes))
    full_text = "\n".join(p.text for p in reopened.paragraphs)
    assert "DRAFT" in full_text
    assert "30 days' written notice" in full_text  # Accepted edit present
    assert "within 15 days of receipt" in full_text  # Rejected edit preserved original
    assert "Review Appendix" in full_text
    assert "Approved exception" in full_text

    json_bytes, jmime, _ = export_review(review, ExportRequest(format="json"))
    assert jmime == "application/json"
    parsed = json.loads(json_bytes.decode("utf-8"))
    assert parsed["review_id"] == "rev-fixture"
    assert "api_key" not in json_bytes.decode("utf-8").lower()


def test_simulator_does_not_mutate_original_review_or_playbook() -> None:
    review = _fixture_review()
    orig_threshold = next(r for r in review.playbook_snapshot.rules if r.id == "R006").constraints[0].value
    assert orig_threshold == 30

    sim_resp = simulate_playbook_changes(
        review,
        SimulationRequest(changes=[{"rule_id": "R006", "constraint_id": "R006_C1", "value": 15}]),
    )
    assert sim_resp.is_what_if_only is True
    assert sim_resp.results[0].previous_numerical_result == "FAIL"
    assert sim_resp.results[0].simulated_numerical_result == "PASS"  # Exact boundary 15 >= 15
    # Original review & playbook untouched
    after_threshold = next(r for r in review.playbook_snapshot.rules if r.id == "R006").constraints[0].value
    assert after_threshold == 30


def test_phase2_regression_invalid_constraint_id_not_counted_as_evaluated() -> None:
    pb = _playbook()
    review = _fixture_review()
    trace = TraceService(review_id="rev-reg", model_name="gemini-2.5-flash")

    class BadConstraintLLM:
        model_name = "gemini-2.5-flash"

        async def execute_tool_calling_session(self, **kwargs):
            exec_fn = kwargs["tool_executor"]
            await exec_fn("lookup_playbook_rules", {"rule_ids": ["R006"]})
            res = await exec_fn(
                "evaluate_numeric_constraints",
                {"evaluations": [{"obligation_id": "C002_O01", "rule_id": "R006", "constraint_id": "C002"}]},
            )
            assert res["results"][0]["comparison_result"] == "NO_CONSTRAINT"
            return ToolSessionResult(
                final_text="done",
                tool_calls=[ToolCallRecord(1, "evaluate_numeric_constraints", {}, res)],
                rounds_executed=1,
                usage=LLMCallMetadata(model_name="gemini-2.5-flash", api_request_count=1),
            )

    artifacts = asyncio.run(
        run_orchestration_session(
            original_text=FIXTURE_TEXT,
            extraction=review.extraction,
            playbook=pb,
            llm_service=BadConstraintLLM(),
            trace=trace,
        )
    )
    # Invalid clause ID 'C002' MUST NOT appear in evaluated_constraints_map!
    assert "C002" not in artifacts.evaluated_constraints_map.get("R006", [])
    cov = check_policy_coverage(pb, evaluated_constraints_map=artifacts.evaluated_constraints_map)
    assert "R006" in cov.unevaluated_rules


def test_api_finding_404_and_invalid_edit_flow() -> None:
    app = create_app()
    rev = _fixture_review()
    app.state.session_store.save_review(rev)
    client = TestClient(app)

    assert (
        client.patch(
            "/api/reviews/rev-fixture/findings/NO_SUCH_FINDING",
            json={"action": "REJECT"},
        ).status_code
        == 404
    )
    prev = client.get("/api/reviews/rev-fixture/preview")
    assert prev.status_code == 200
    assert prev.json()["is_draft"] is True
    assert prev.json()["document_hash"] == rev.document_hash


def test_empty_review_result_serializes_to_json() -> None:
    empty = ReviewResult(review_id="r-empty", document_id="d-empty", playbook_version="1.0.0")
    payload = json.loads(empty.model_dump_json())
    assert payload["summary"]["counts_by_confidence"] == {}


def test_sqlite_session_store_persists_reviews_across_instances(tmp_path) -> None:
    from app.services.sqlite_store import SQLiteSessionStore

    db = tmp_path / "test_sessions.db"
    store1 = SQLiteSessionStore(db_path=db, retention_days=7)
    rev = _fixture_review()
    store1.save_review(rev)

    # Simulate backend restart with a fresh SQLiteSessionStore instance.
    store2 = SQLiteSessionStore(db_path=db, retention_days=7)
    loaded = store2.get_review(rev.review_id)
    assert loaded is not None
    assert loaded.review_id == rev.review_id
    assert len(loaded.findings) == len(rev.findings)
    assert loaded.playbook_snapshot is not None
    assert store2.delete_review(rev.review_id) is True
    assert store2.get_review(rev.review_id) is None


def test_explicit_gemini_pass_with_single_party_scope_surfaces_ambiguity() -> None:
    review = _fixture_review()
    # Explicit COMPLIANT finding emitted by Gemini for a rule that doesn't specify party scope,
    # while the contract clause only caps Supplier's liability.
    explicit_pass = Finding(
        id="F_EXPLICIT",
        clause_id="C003",
        section_number="3",
        rule_id="R001",
        constraint_id="R001_C1",
        obligation_id="C003_O01",
        category="Limitation of Liability",
        title="Liability cap within maximum",
        source_quote="Supplier's total liability shall not exceed 3 months of fees paid.",
        evidence_verified=True,
        numeric_evaluation={"comparison_result": "PASS", "actual_value": 3, "actual_unit": "months", "required_value": 12, "required_unit": "months", "operator": "lte"},
        explanation="3 months <= 12 months.",
        severity=Severity.LOW,
        finding_status=FindingStatus.COMPLIANT,
        confidence_level=ConfidenceLevel.HIGH,
    )
    reconciled, _ = reconcile_policy_outcomes(
        playbook=review.playbook_snapshot,
        extraction=review.extraction,
        findings=[explicit_pass],
        numeric_evaluations=[],
        not_applicable_rule_ids=set(),
    )
    rf = reconciled[0]
    assert rf.numeric_outcome == "PASS"  # Literal numerical check preserved
    assert rf.semantic_outcome == "AMBIGUOUS"
    assert rf.finding_status == FindingStatus.HUMAN_REVIEW
    assert any(vr.check_name == "party_scope_validation" and not vr.passed for vr in rf.validation_results)


def test_escalation_sources_distinguished_explicit_vs_safety() -> None:
    pb = deepcopy(_playbook())
    r006 = next(r for r in pb.rules if r.id == "R006")
    # Case 1: explicit playbook escalation on verified deviation
    f_policy = Finding(
        id="F_POL",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Net 15 deviation",
        explanation="Short terms.",
        source_quote="within 15 days",
        evidence_verified=True,
        suggested_replacement="within 30 days",
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(f_policy, rule=r006)
    assert f_policy.verification_checks["explicit_playbook_escalation"] is True
    assert f_policy.verification_checks["safety_escalation"] is False

    # Case 2: playbook escalation disabled -> no mandatory escalation on clean verified finding
    r006.escalation_policy.escalate_on_deviation = False
    f_no_esc = f_policy.model_copy(deep=True)
    f_no_esc.human_review_reasons = []
    apply_uncertainty_gates(f_no_esc, rule=r006)
    assert f_no_esc.mandatory_escalation is False
    assert f_no_esc.verification_checks["explicit_playbook_escalation"] is False
    assert f_no_esc.verification_checks["safety_escalation"] is False
