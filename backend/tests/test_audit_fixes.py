"""Focused regression tests for repository audit fixes:
1. Policy coverage regression after human decisions (ACCEPT, REJECT, EDIT, RESET).
2. Rejected overlapping edits do not remain active conflicts (while preserving history).
3. Mandatory escalation override requires non-empty reviewer_notes on the backend.
"""

from pathlib import Path
import pytest

from app.main import create_app
from app.models.contract import ContractClause
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    HumanDecision,
    ReplacementValidationStatus,
    Severity,
)
from app.models.review import (
    DecisionAction,
    HumanDecisionUpdateRequest,
    ReviewResult,
    ReviewStatus,
)
from app.services.playbook_service import load_default_playbook
from app.services.redline_service import (
    RedlineConflictError,
    apply_human_decision,
    build_proposed_edits,
    build_review_preview,
)
from app.services.review_service import refresh_review_metrics
from app.tools.policy_coverage import check_policy_coverage
from fastapi.testclient import TestClient

PLAYBOOK_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "data" / "default_playbook.json"
)


def _make_base_review() -> ReviewResult:
    pb = load_default_playbook(PLAYBOOK_PATH)
    text = (
        "1. Termination. Either party may terminate for convenience upon 7 days' written notice. "
        "2. Payment. Customer shall pay invoiced amounts within 15 days of receipt."
    )
    f_term = Finding(
        id="F001",
        clause_id="C001",
        section_number="1",
        rule_id="R002",
        constraint_id="R002_C1",
        category="Termination for Convenience",
        title="Short termination notice",
        source_quote="upon 7 days' written notice",
        replacement_target="upon 7 days' written notice",
        suggested_replacement="upon 30 days' written notice",
        target_start=text.index("upon 7 days' written notice"),
        target_end=text.index("upon 7 days' written notice") + len("upon 7 days' written notice"),
        evidence_start=text.index("upon 7 days' written notice"),
        evidence_end=text.index("upon 7 days' written notice") + len("upon 7 days' written notice"),
        evidence_verified=True,
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        replacement_verified=True,
        finding_status=FindingStatus.DEVIATION,
        severity=Severity.MEDIUM,
        confidence_level=ConfidenceLevel.HIGH,
        mandatory_escalation=False,
        explanation="7 days < 30 days.",
    )
    f_pay = Finding(
        id="F002",
        clause_id="C002",
        section_number="2",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Short payment terms",
        source_quote="within 15 days of receipt",
        replacement_target="within 15 days of receipt",
        suggested_replacement="within 30 days of receipt",
        target_start=text.index("within 15 days of receipt"),
        target_end=text.index("within 15 days of receipt") + len("within 15 days of receipt"),
        evidence_start=text.index("within 15 days of receipt"),
        evidence_end=text.index("within 15 days of receipt") + len("within 15 days of receipt"),
        evidence_verified=True,
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        replacement_verified=True,
        finding_status=FindingStatus.DEVIATION,
        severity=Severity.HIGH,
        confidence_level=ConfidenceLevel.HIGH,
        mandatory_escalation=True,
        escalation_source="PLAYBOOK_POLICY",
        explanation="15 days < 30 days.",
    )
    f_inc = Finding(
        id="F003",
        clause_id=None,
        rule_id="R004",
        constraint_id="R004_C1",
        category="Data Ownership",
        title="Incomplete data ownership check",
        finding_status=FindingStatus.INCOMPLETE,
        severity=Severity.MEDIUM,
        confidence_level=ConfidenceLevel.UNDETERMINED,
        explanation="Incomplete.",
    )
    review = ReviewResult(
        review_id="rev-audit",
        document_id="doc-audit",
        original_text=text,
        revised_text=text,
        playbook_version=pb.version,
        status=ReviewStatus.PARTIAL,
        playbook_snapshot=pb,
        clauses=[
            ContractClause(
                id="C001", section_number="1", title="Termination",
                original_text=text, start_offset=0, end_offset=len(text), document_id="doc-audit",
            )
        ],
        findings=[f_term, f_pay, f_inc],
    )
    # Initial coverage marks R003 NOT_APPLICABLE and preserves R001 evaluated constraint, while R004 stays incomplete!
    cov = check_policy_coverage(
        pb,
        findings=review.findings,
        evaluated_constraints_map={"R001": ["R001_C1"]},
        not_applicable_rule_ids={"R003"},
    )
    review.policy_coverage = cov
    review.rule_coverage = cov.items
    return review


def test_bug1_coverage_preserved_across_accept_reject_edit_reset():
    review = _make_base_review()
    assert "R003" in review.policy_coverage.not_applicable_rules
    r001_before = next(i for i in review.policy_coverage.items if i.rule_id == "R001")
    assert "R001_C1" in r001_before.evaluated_constraints
    r004_before = next(i for i in review.policy_coverage.items if i.rule_id == "R004")
    assert r004_before.coverage_state != "EVALUATED"

    for action, extra in [
        (DecisionAction.REJECT, {"reviewer_notes": "Rejecting term edit"}),
        (DecisionAction.RESET, {}),
        (DecisionAction.EDIT, {"replacement_text": "upon 45 days' written notice"}),
        (DecisionAction.ACCEPT, {}),
        (DecisionAction.RESET, {}),
    ]:
        apply_human_decision(review, "F001", HumanDecisionUpdateRequest(action=action, **extra))
        refresh_review_metrics(review)
        assert "R003" in review.policy_coverage.not_applicable_rules, f"Lost N/A after {action}"
        assert "R003" not in review.policy_coverage.unevaluated_rules
        r001_after = next(i for i in review.policy_coverage.items if i.rule_id == "R001")
        assert "R001_C1" in r001_after.evaluated_constraints, f"Lost R001_C1 after {action}"
        # Genuinely incomplete rule MUST remain non-evaluated (never fabricated as complete!).
        r004_after = next(i for i in review.policy_coverage.items if i.rule_id == "R004")
        assert r004_after.coverage_state != "EVALUATED", f"R004 promoted after {action}"


def test_bug2_rejected_overlapping_edit_clears_active_conflict_and_reset_restores():
    pb = load_default_playbook(PLAYBOOK_PATH)
    text = "Either party may terminate for convenience upon 7 days' written notice."
    orig = text
    span = "upon 7 days' written notice"
    s = text.index(span)
    e = s + len(span)

    fa = Finding(
        id="FA", clause_id="C001", rule_id="R002", constraint_id="R002_C1",
        category="Termination for Convenience", title="Edit A",
        source_quote=span, replacement_target=span, suggested_replacement="upon 30 days' written notice",
        target_start=s, target_end=e, evidence_start=s, evidence_end=e, evidence_verified=True,
        replacement_validation_status=ReplacementValidationStatus.VERIFIED, replacement_verified=True,
        finding_status=FindingStatus.DEVIATION, severity=Severity.MEDIUM, confidence_level=ConfidenceLevel.HIGH,
        explanation="A",
    )
    fb = Finding(
        id="FB", clause_id="C001", rule_id="R002", constraint_id="R002_C1",
        category="Termination for Convenience", title="Edit B",
        source_quote=span, replacement_target=span, suggested_replacement="upon 45 days' written notice",
        target_start=s, target_end=e, evidence_start=s, evidence_end=e, evidence_verified=True,
        replacement_validation_status=ReplacementValidationStatus.VERIFIED, replacement_verified=True,
        finding_status=FindingStatus.DEVIATION, severity=Severity.MEDIUM, confidence_level=ConfidenceLevel.HIGH,
        explanation="B",
    )
    review = ReviewResult(
        review_id="rev-ov", document_id="doc-ov", original_text=text, revised_text=text,
        playbook_version=pb.version, status=ReviewStatus.COMPLETED, playbook_snapshot=pb,
        clauses=[ContractClause(id="C001", section_number="1", title="Termination", original_text=text, start_offset=0, end_offset=len(text), document_id="doc-ov")],
        findings=[fa, fb],
    )
    review.proposed_edits, review.edit_conflicts = build_proposed_edits(review)
    assert len(review.edit_conflicts) == 1

    # Accept A -> pending B still produces active overlapping conflict.
    apply_human_decision(review, "FA", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    preview_pending = build_review_preview(review)
    assert len(preview_pending.conflicts) == 1

    # Two accepted overlapping edits remain blocked.
    with pytest.raises(RedlineConflictError) as exc_info:
        apply_human_decision(review, "FB", HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    assert exc_info.value.code == "OVERLAPPING_EDIT_CONFLICT"

    # Reject B -> NO active conflict, B remains in edits/audit, underlying deviation NOT resolved!
    apply_human_decision(review, "FB", HumanDecisionUpdateRequest(action=DecisionAction.REJECT, reviewer_notes="Prefer 30 days"))
    preview_rejected = build_review_preview(review)
    assert preview_rejected.conflicts == []
    assert any(ed.finding_id == "FB" and ed.decision_status == HumanDecision.REJECTED for ed in review.proposed_edits)
    assert fb.finding_status == FindingStatus.DEVIATION
    assert fb.post_edit_resolved is False
    assert review.original_text == orig

    # Reset B back to PENDING -> overlapping conflict detection restored!
    apply_human_decision(review, "FB", HumanDecisionUpdateRequest(action=DecisionAction.RESET))
    preview_reset = build_review_preview(review)
    assert len(preview_reset.conflicts) == 1


def test_improvement3_escalation_override_requires_non_empty_notes():
    review = _make_base_review()
    app = create_app()
    app.state.session_store.save_review(review)
    client = TestClient(app)

    # Missing notes -> HTTP 409 ESCALATION_OVERRIDE_NOTES_REQUIRED
    r_missing = client.patch(
        "/api/reviews/rev-audit/findings/F002",
        json={"action": "ACCEPT", "confirm_escalation_override": True},
    )
    assert r_missing.status_code == 409
    assert r_missing.json()["detail"]["code"] == "ESCALATION_OVERRIDE_NOTES_REQUIRED"

    # Whitespace-only notes -> HTTP 409
    r_ws = client.patch(
        "/api/reviews/rev-audit/findings/F002",
        json={"action": "ACCEPT", "confirm_escalation_override": True, "reviewer_notes": "   "},
    )
    assert r_ws.status_code == 409
    assert r_ws.json()["detail"]["code"] == "ESCALATION_OVERRIDE_NOTES_REQUIRED"

    # Non-empty notes -> succeeds and records audit history
    r_ok = client.patch(
        "/api/reviews/rev-audit/findings/F002",
        json={
            "action": "ACCEPT",
            "confirm_escalation_override": True,
            "reviewer_notes": "Approved temporarily for prototype testing.",
        },
    )
    assert r_ok.status_code == 200
    updated = app.state.session_store.get_review("rev-audit")
    assert updated.findings[1].human_decision == HumanDecision.ACCEPTED
    assert len(updated.decision_audit_log) == 1
    assert updated.decision_audit_log[0].reviewer_notes == "Approved temporarily for prototype testing."
