"""Regression tests for targeted escalation triage and DecisionCategory semantics."""

from copy import deepcopy

from app.config import get_settings
from app.models.finding import (
    ConfidenceLevel,
    DecisionCategory,
    Finding,
    FindingStatus,
    ReplacementValidationStatus,
    Severity,
)
from app.models.review import DecisionAction, HumanDecisionUpdateRequest
from app.services.playbook_service import load_default_playbook
from app.services.redline_service import RedlineConflictError, apply_human_decision
from app.services.review_service import compute_review_summary
from app.tools.policy_coverage import check_policy_coverage
from app.tools.uncertainty_engine import apply_uncertainty_gates
from tests.test_phase3 import _fixture_review
import pytest


def _pb():
    return load_default_playbook(get_settings().default_playbook_path)


def test_default_playbook_only_payment_terms_mandates_escalation() -> None:
    pb = _pb()
    assert pb.version == "1.1.0"
    escalating = [r.id for r in pb.rules if r.escalation_policy.escalate_on_deviation]
    assert escalating == ["R006"]


def test_verified_simple_numeric_deviation_is_auto_suggest_not_escalation() -> None:
    pb = _pb()
    r002 = next(r for r in pb.rules if r.id == "R002")
    f = Finding(
        id="F_TERM",
        rule_id="R002",
        constraint_id="R002_C1",
        category="Termination for Convenience",
        title="Short notice",
        explanation="7 days < 30 days.",
        source_quote="7 days' written notice",
        evidence_verified=True,
        suggested_replacement="30 days' written notice",
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(f, rule=r002)
    assert f.decision_category == DecisionCategory.AUTO_SUGGEST
    assert f.mandatory_escalation is False
    assert f.escalation_source is None
    assert f.auto_suggestion_allowed is True
    # High risk & high confidence remain independent!
    assert f.severity == Severity.HIGH
    assert f.confidence_level == ConfidenceLevel.HIGH


def test_explicit_payment_escalation_is_preserved() -> None:
    pb = _pb()
    r006 = next(r for r in pb.rules if r.id == "R006")
    f = Finding(
        id="F_PAY",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Net 15 below Net 30",
        explanation="Shorter than Net 30.",
        source_quote="within 15 days of receipt",
        evidence_verified=True,
        suggested_replacement="within 30 days of receipt",
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(f, rule=r006)
    assert f.decision_category == DecisionCategory.MANDATORY_ESCALATION
    assert f.mandatory_escalation is True
    assert f.escalation_source == "PLAYBOOK_POLICY"
    assert f.verification_checks["explicit_playbook_escalation"] is True


def test_ambiguous_liability_scope_routes_to_human_review_not_mandatory_escalation() -> None:
    pb = _pb()
    r001 = next(r for r in pb.rules if r.id == "R001")
    f = Finding(
        id="F_LIAB",
        rule_id="R001",
        constraint_id="R001_C1",
        category="Limitation of Liability",
        title="Single-party liability cap",
        explanation="Numeric pass, ambiguous party scope.",
        source_quote="Supplier liability capped at 3 months.",
        evidence_verified=True,
        numeric_outcome="PASS",
        semantic_outcome="AMBIGUOUS",
        severity=Severity.LOW,
        finding_status=FindingStatus.HUMAN_REVIEW,
        confidence_level=ConfidenceLevel.MEDIUM,
    )
    apply_uncertainty_gates(f, rule=r001, unresolved_parties=True)
    assert f.decision_category == DecisionCategory.HUMAN_REVIEW
    assert f.mandatory_escalation is False
    assert f.requires_human_review is True
    assert f.escalation_source is None


def test_missing_jurisdiction_routes_to_request_clarification() -> None:
    pb = _pb()
    r007 = next(r for r in pb.rules if r.id == "R007")
    f = Finding(
        id="F_LAW",
        rule_id="R007",
        constraint_id="R007_C1",
        category="Governing Law and Jurisdiction",
        title="Home jurisdiction",
        explanation="Defaults to vendor headquarters.",
        source_quote="jurisdiction of Vendor's headquarters",
        evidence_verified=True,
        suggested_replacement=None,
        replacement_validation_status=ReplacementValidationStatus.NOT_AVAILABLE,
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(f, rule=r007)
    assert f.decision_category == DecisionCategory.REQUEST_CLARIFICATION
    assert f.mandatory_escalation is False


def test_unverified_replacement_cannot_be_accepted_directly() -> None:
    review = _fixture_review()
    f = review.findings[1]  # F002
    f.suggested_replacement = "within 5 days"  # Fails Net 30 / invalid target
    f.replacement_target = "NON_EXISTENT_PHRASE_XYZ"
    with pytest.raises(RedlineConflictError) as exc:
        apply_human_decision(review, f.id, HumanDecisionUpdateRequest(action=DecisionAction.ACCEPT))
    assert exc.value.code == "INVALID_REPLACEMENT"


def test_custom_user_escalation_policy_enforced() -> None:
    pb = deepcopy(_pb())
    r002 = next(r for r in pb.rules if r.id == "R002")
    r002.escalation_policy.escalate_on_deviation = True
    f = Finding(
        id="F_CUST",
        rule_id="R002",
        constraint_id="R002_C1",
        category="Termination for Convenience",
        title="Short notice",
        explanation="7 days < 30 days.",
        source_quote="7 days' written notice",
        evidence_verified=True,
        suggested_replacement="30 days' written notice",
        replacement_validation_status=ReplacementValidationStatus.VERIFIED,
        severity=Severity.HIGH,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    apply_uncertainty_gates(f, rule=r002)
    assert f.decision_category == DecisionCategory.MANDATORY_ESCALATION
    assert f.mandatory_escalation is True
    assert f.escalation_source == "PLAYBOOK_POLICY"


def test_summary_metrics_mutually_exclusive_no_double_count() -> None:
    pb = _pb()
    r002 = next(r for r in pb.rules if r.id == "R002")
    r006 = next(r for r in pb.rules if r.id == "R006")
    r001 = next(r for r in pb.rules if r.id == "R001")
    r007 = next(r for r in pb.rules if r.id == "R007")

    f_auto = apply_uncertainty_gates(
        Finding(
            id="F1", rule_id="R002", category="Termination", title="t", explanation="e",
            source_quote="q", evidence_verified=True, suggested_replacement="r",
            replacement_validation_status=ReplacementValidationStatus.VERIFIED,
            severity=Severity.HIGH, finding_status=FindingStatus.DEVIATION,
            confidence_level=ConfidenceLevel.HIGH,
        ),
        rule=r002,
    )
    f_esc = apply_uncertainty_gates(
        Finding(
            id="F2", rule_id="R006", category="Payment", title="t", explanation="e",
            source_quote="q", evidence_verified=True, suggested_replacement="r",
            replacement_validation_status=ReplacementValidationStatus.VERIFIED,
            severity=Severity.MEDIUM, finding_status=FindingStatus.DEVIATION,
            confidence_level=ConfidenceLevel.HIGH,
        ),
        rule=r006,
    )
    f_rev = apply_uncertainty_gates(
        Finding(
            id="F3", rule_id="R001", category="Liability", title="t", explanation="e",
            source_quote="q", evidence_verified=True, severity=Severity.LOW,
            finding_status=FindingStatus.HUMAN_REVIEW, confidence_level=ConfidenceLevel.MEDIUM,
        ),
        rule=r001,
        unresolved_parties=True,
    )
    f_clar = apply_uncertainty_gates(
        Finding(
            id="F4", rule_id="R007", category="Law", title="t", explanation="e",
            source_quote="q", evidence_verified=True, severity=Severity.MEDIUM,
            finding_status=FindingStatus.DEVIATION, confidence_level=ConfidenceLevel.HIGH,
        ),
        rule=r007,
    )
    cov = check_policy_coverage(pb, findings=[f_auto, f_esc, f_rev, f_clar])
    summary = compute_review_summary(clauses=[], findings=[f_auto, f_esc, f_rev, f_clar], coverage=cov)
    assert summary.auto_suggested_count == 1
    assert summary.mandatory_escalations == 1
    assert summary.needs_review_count == 1
    assert summary.clarification_needed_count == 1
    assert (
        summary.auto_suggested_count
        + summary.mandatory_escalations
        + summary.needs_review_count
        + summary.clarification_needed_count
    ) == 4
