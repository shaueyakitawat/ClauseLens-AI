"""Regression tests for context-aware semantic redline validation (Priority 1)."""

from pathlib import Path

from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    ReplacementValidationStatus,
    Severity,
)
from app.services.playbook_service import load_default_playbook
from app.tools.redline_validator import validate_redline

PLAYBOOK_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "data" / "default_playbook.json"
)


def _rule(rule_id: str):
    pb = load_default_playbook(PLAYBOOK_PATH)
    return next(r for r in pb.rules if r.id == rule_id)


def _finding(rule_id: str, cid: str, target: str, replacement: str) -> Finding:
    return Finding(
        id="F001",
        clause_id="C001",
        rule_id=rule_id,
        constraint_id=cid,
        category="Contract Clause",
        title="Test finding",
        source_quote=target,
        replacement_target=target,
        suggested_replacement=replacement,
        evidence_verified=True,
        finding_status=FindingStatus.DEVIATION,
        severity=Severity.HIGH,
        confidence_level=ConfidenceLevel.HIGH,
        explanation="Deviation.",
    )


def test_incorrect_same_unit_replacement_rejected_not_verified():
    """Exact assignment example: raising payment 15->30 days must NOT verify termination (7 days)."""
    orig = "Either party may terminate for convenience upon 7 days' notice. Payment shall be made within 15 days."
    bad_rep = "Either party may terminate for convenience upon 7 days' notice. Payment shall be made within 30 days."
    f = _finding("R002", "R002_C1", orig, bad_rep)

    report = validate_redline(f, orig, rule=_rule("R002"))
    assert report.status == ReplacementValidationStatus.INVALID
    assert report.post_edit_numeric_result == "FAIL"
    assert any(c.check_name == "unrelated_numbers_preserved" and not c.passed for c in report.validation_checks)


def test_correct_localized_replacement_verified_and_unrelated_preserved():
    """Raising termination 7->30 days while keeping payment 15 days MUST verify."""
    orig = "Either party may terminate for convenience upon 7 days' notice. Payment shall be made within 15 days."
    good_rep = "Either party may terminate for convenience upon 30 days' notice. Payment shall be made within 15 days."
    f = _finding("R002", "R002_C1", orig, good_rep)

    report = validate_redline(f, orig, rule=_rule("R002"))
    assert report.status == ReplacementValidationStatus.VERIFIED
    assert report.post_edit_numeric_result == "PASS"
    assert all(c.passed for c in report.validation_checks if c.check_name in ("numerical_policy_check", "unrelated_numbers_preserved"))


def test_renewal_and_termination_notices_both_in_days_validated_independently():
    orig = (
        "Either party may provide notice of non-renewal at least 10 days prior to renewal. "
        "Either party may terminate for convenience upon 7 days' written notice."
    )
    # Wrongly alters non-renewal notice to 30 days while leaving termination at 7 days.
    bad_rep = (
        "Either party may provide notice of non-renewal at least 30 days prior to renewal. "
        "Either party may terminate for convenience upon 7 days' written notice."
    )
    bad = validate_redline(_finding("R002", "R002_C1", orig, bad_rep), orig, rule=_rule("R002"))
    assert bad.status == ReplacementValidationStatus.INVALID
    assert bad.post_edit_numeric_result == "FAIL"

    # Correctly fixes non-renewal notice to 30 days while preserving termination 7 days.
    good_rep = (
        "Either party may provide notice of non-renewal at least 30 days prior to renewal. "
        "Either party may terminate for convenience upon 7 days' written notice."
    )
    good = validate_redline(_finding("R003", "R003_C1", orig, good_rep), orig, rule=_rule("R003"))
    assert good.status == ReplacementValidationStatus.VERIFIED
    assert good.post_edit_numeric_result == "PASS"


def test_reordered_wording_preserves_check_and_omitted_unrelated_flags_review():
    orig = "Either party may terminate for convenience upon 7 days' notice. Payment shall be made within 15 days."
    reordered_ok = "Payment shall be made within 15 days. Upon 30 days' notice, either party may terminate for convenience."
    r_ok = validate_redline(_finding("R002", "R002_C1", orig, reordered_ok), orig, rule=_rule("R002"))
    assert r_ok.status == ReplacementValidationStatus.VERIFIED

    # Dropping unrelated payment term (15 days) must require review!
    omitted = "Either party may terminate for convenience upon 30 days' notice."
    r_omit = validate_redline(_finding("R002", "R002_C1", orig, omitted), orig, rule=_rule("R002"))
    assert r_omit.status == ReplacementValidationStatus.REQUIRES_REVIEW
    assert any(c.check_name == "unrelated_numbers_preserved" and not c.passed for c in r_omit.validation_checks)


def test_contradictory_word_and_digit_replacement_is_invalid():
    orig = "Either party may terminate for convenience upon 7 days' written notice."
    bad = "Either party may terminate for convenience upon thirty (15) days' written notice."
    report = validate_redline(_finding("R002", "R002_C1", orig, bad), orig, rule=_rule("R002"))
    assert report.status == ReplacementValidationStatus.INVALID
    assert any(c.check_name == "word_digit_conflict_check" and not c.passed for c in report.validation_checks)


def test_ambiguous_revised_obligation_routes_to_requires_review():
    """Multiple same-unit values without clear obligation wording cannot be auto-verified."""
    orig = "Provide notice of 7 days and complete onboarding in 10 days."
    amb = "Complete setup in 30 days and finalize handoff in 45 days."
    report = validate_redline(_finding("R002", "R002_C1", orig, amb), orig, rule=_rule("R002"))
    assert report.status == ReplacementValidationStatus.REQUIRES_REVIEW
