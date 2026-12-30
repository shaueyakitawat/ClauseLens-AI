"""Deterministic regression tests for semantic obligation types,
constraint-to-obligation compatibility, tool argument validation,
deterministic recovery, and independent numerical quote verification.

Covers Cases A through J plus word/digit conflict and day-qualifier checks.
"""

from pathlib import Path
from typing import Dict

from app.models.contract import (
    ContractClause,
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
)
from app.models.finding import (
    ConfidenceLevel,
    DecisionCategory,
    Finding,
    FindingStatus,
    Severity,
)
from app.models.playbook import (
    ConstraintOperator,
    EscalationPolicy,
    EvaluationType,
    Playbook,
    PlaybookRule,
    RuleConstraint,
)
from app.services.playbook_service import load_default_playbook
from app.services.reconciliation_service import (
    reconcile_policy_outcomes,
    sanitize_not_applicable_rules,
)
from app.tools.obligation_types import (
    ObligationType,
    extract_quantities_from_text,
    normalize_obligation_type,
    verify_numeric_value_in_quote,
)
from app.tools.rule_evaluator import (
    check_obligation_compatibility,
    evaluate_numeric_constraints,
    evaluate_single_constraint,
)
from app.tools.uncertainty_engine import apply_uncertainty_gates

PLAYBOOK_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "data" / "default_playbook.json"
)


def _ob(
    oid: str,
    ob_type: str,
    value,
    unit: str | None = "days",
    *,
    clause_id: str = "C001",
    quote: str | None = None,
    verified: bool = True,
    action: str = "Obligation",
    category: str = "General",
    context: str | None = None,
) -> ExtractedObligation:
    return ExtractedObligation(
        obligation_id=oid,
        clause_id=clause_id,
        category=category,
        obligation_type=ob_type,
        action=action,
        value=value,
        unit=unit,
        comparison_context=context,
        source_quote=quote,
        evidence_verified=verified,
    )


def _playbook() -> Playbook:
    return load_default_playbook(PLAYBOOK_PATH)


def test_canonical_obligation_type_alias_normalization():
    assert normalize_obligation_type("initial_term") == ObligationType.INITIAL_CONTRACT_TERM
    assert normalize_obligation_type("agreement duration") == ObligationType.INITIAL_CONTRACT_TERM
    assert normalize_obligation_type("successive_term") == ObligationType.RENEWAL_TERM_DURATION
    assert normalize_obligation_type("auto_renewal_notice") == ObligationType.NON_RENEWAL_NOTICE_PERIOD
    assert normalize_obligation_type("notice_of_non_renewal") == ObligationType.NON_RENEWAL_NOTICE_PERIOD
    assert normalize_obligation_type("termination_convenience_notice") == ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE
    assert normalize_obligation_type("cure_period") == ObligationType.TERMINATION_FOR_CAUSE_NOTICE
    assert normalize_obligation_type("net_terms") == ObligationType.PAYMENT_DUE_PERIOD
    assert normalize_obligation_type("late_fee") == ObligationType.LATE_PAYMENT_INTEREST
    assert normalize_obligation_type("liability_cap") == ObligationType.LIABILITY_CAP_FEE_PERIOD
    assert normalize_obligation_type("consequential_damages_exclusion") == ObligationType.LIABILITY_EXCLUSION
    assert normalize_obligation_type("indemnity") == ObligationType.INDEMNIFICATION_OBLIGATION
    assert normalize_obligation_type("secondary_data_use") == ObligationType.DATA_USAGE_RIGHTS
    assert normalize_obligation_type("venue") == ObligationType.JURISDICTION
    assert normalize_obligation_type("without penalty") == ObligationType.PENALTY_FREE_CANCELLATION
    assert normalize_obligation_type("survival_period") == ObligationType.CONFIDENTIALITY_PERIOD
    assert normalize_obligation_type("miscellaneous_xyz") == ObligationType.UNKNOWN


def test_case_a_distinct_term_renewal_and_termination_mapped_independently():
    """Agreement lasts 24 months, renews every 12 months, 20 days non-renewal, 45 days termination."""
    pb = _playbook()
    obs: Dict[str, ExtractedObligation] = {
        "O1": _ob("O1", "INITIAL_CONTRACT_TERM", 24, "months", quote="initial term of 24 months"),
        "O2": _ob("O2", "RENEWAL_TERM_DURATION", 12, "months", quote="renews every 12 months"),
        "O3": _ob("O3", "NON_RENEWAL_NOTICE_PERIOD", 20, "days", quote="20 days' notice of non-renewal"),
        "O4": _ob("O4", "TERMINATION_FOR_CONVENIENCE_NOTICE", 45, "days", quote="45 days' written notice to terminate for convenience"),
    }

    res = evaluate_numeric_constraints(
        pb,
        obs,
        [
            {"obligation_id": "O3", "rule_id": "R003", "constraint_id": "R003_C1"},
            {"obligation_id": "O4", "rule_id": "R002", "constraint_id": "R002_C1"},
        ],
    )
    by_cid = {r["constraint_id"]: r for r in res["results"]}
    assert by_cid["R003_C1"]["actual_value"] == 20
    assert by_cid["R003_C1"]["comparison_result"] == "FAIL"
    assert by_cid["R003_C1"]["mapping_corrected"] is False
    assert by_cid["R002_C1"]["actual_value"] == 45
    assert by_cid["R002_C1"]["comparison_result"] == "PASS"

    # Cross-mapping O1/O2 (durations) onto R003_C1 must be rejected as mismatched & recovered to O3.
    cross = evaluate_numeric_constraints(
        pb,
        obs,
        [{"obligation_id": "O1", "rule_id": "R003", "constraint_id": "R003_C1"}],
    )
    r = cross["results"][0]
    assert r["mapping_corrected"] is True
    assert r["original_requested_obligation_id"] == "O1"
    assert r["obligation_id"] == "O3"
    assert r["actual_value"] == 20
    assert r["comparison_result"] == "FAIL"
    assert len(cross["rejected_mappings"]) == 1
    assert cross["rejected_mappings"][0]["rejected_obligation_id"] == "O1"


def test_case_b_identical_units_do_not_cause_semantic_confusion():
    """Agreement lasts 30 days, renewal notice 60 days, termination notice 7 days (ALL days!)."""
    pb = _playbook()
    obs = {
        "O1": _ob("O1", "INITIAL_CONTRACT_TERM", 30, "days", quote="term of 30 days"),
        "O2": _ob("O2", "NON_RENEWAL_NOTICE_PERIOD", 60, "days", quote="60 days prior to renewal"),
        "O3": _ob("O3", "TERMINATION_FOR_CONVENIENCE_NOTICE", 7, "days", quote="7 days' notice for convenience"),
    }

    r003_rule = next(r for r in pb.rules if r.id == "R003")
    r002_rule = next(r for r in pb.rules if r.id == "R002")

    # Even though O1, O2, O3 are ALL in 'days', compatibility rejects wrong types!
    assert check_obligation_compatibility(obs["O1"], r003_rule, r003_rule.constraints[0])["compatible"] is False
    assert check_obligation_compatibility(obs["O3"], r003_rule, r003_rule.constraints[0])["compatible"] is False
    assert check_obligation_compatibility(obs["O2"], r003_rule, r003_rule.constraints[0])["compatible"] is True

    assert check_obligation_compatibility(obs["O1"], r002_rule, r002_rule.constraints[0])["compatible"] is False
    assert check_obligation_compatibility(obs["O2"], r002_rule, r002_rule.constraints[0])["compatible"] is False
    assert check_obligation_compatibility(obs["O3"], r002_rule, r002_rule.constraints[0])["compatible"] is True

    # Calling R003_C1 with O3 (7 days, termination) rejects & recovers O2 (60 days -> PASS)!
    out = evaluate_numeric_constraints(
        pb,
        obs,
        [{"obligation_id": "O3", "rule_id": "R003", "constraint_id": "R003_C1"}],
    )
    assert out["results"][0]["obligation_id"] == "O2"
    assert out["results"][0]["actual_value"] == 60
    assert out["results"][0]["comparison_result"] == "PASS"
    assert out["results"][0]["mapping_corrected"] is True


def test_case_c_payment_termination_renewal_each_use_own_obligation():
    """Payment 15 days, termination 30 days, renewal 45 days."""
    pb = _playbook()
    obs = {
        "PAY": _ob("PAY", "PAYMENT_DUE_PERIOD", 15, "days", quote="within 15 days of receipt"),
        "TFC": _ob("TFC", "TERMINATION_FOR_CONVENIENCE_NOTICE", 30, "days", quote="30 days' written notice"),
        "REN": _ob("REN", "NON_RENEWAL_NOTICE_PERIOD", 45, "days", quote="45 days before renewal"),
    }
    res = evaluate_numeric_constraints(
        pb,
        obs,
        [
            {"obligation_id": "TFC", "rule_id": "R006", "constraint_id": "R006_C1"},  # wrong -> recovers PAY
            {"obligation_id": "REN", "rule_id": "R002", "constraint_id": "R002_C1"},  # wrong -> recovers TFC
            {"obligation_id": "PAY", "rule_id": "R003", "constraint_id": "R003_C1"},  # wrong -> recovers REN
        ],
    )
    by_cid = {r["constraint_id"]: r for r in res["results"]}
    assert by_cid["R006_C1"]["obligation_id"] == "PAY"
    assert by_cid["R006_C1"]["actual_value"] == 15
    assert by_cid["R006_C1"]["comparison_result"] == "FAIL"
    assert by_cid["R002_C1"]["obligation_id"] == "TFC"
    assert by_cid["R002_C1"]["actual_value"] == 30
    assert by_cid["R002_C1"]["comparison_result"] == "PASS"
    assert by_cid["R003_C1"]["obligation_id"] == "REN"
    assert by_cid["R003_C1"]["actual_value"] == 45
    assert by_cid["R003_C1"]["comparison_result"] == "PASS"


def test_case_d_textual_thirty_30_days_inclusive_threshold_passes():
    """Renewal notice written as 'thirty (30) days' passes >= 30 inclusive boundary."""
    quote = "either party may opt out upon thirty (30) days prior written notice"
    qcheck = verify_numeric_value_in_quote(30, "days", quote)
    assert qcheck["verified"] is True
    assert qcheck["conflict"] is False

    pb = _playbook()
    ob = _ob("O1", "NON_RENEWAL_NOTICE_PERIOD", 30, "days", quote=quote)
    r003 = next(r for r in pb.rules if r.id == "R003")
    res = evaluate_single_constraint(
        obligation=ob, rule=r003, constraint=r003.constraints[0], constraint_id="R003_C1"
    )
    assert res["comparison_result"] == "PASS"


def test_case_e_reasonable_prior_notice_never_invents_number():
    """'reasonable prior notice' produces no invented number -> MISSING_VALUE."""
    quote = "automatically renews unless a party provides reasonable prior notice"
    parsed = extract_quantities_from_text(quote)
    assert parsed["has_explicit_number"] is False
    assert parsed["quantities"] == []

    qcheck = verify_numeric_value_in_quote(30, "days", quote)
    assert qcheck["verified"] is False

    pb = _playbook()
    ob = _ob("O1", "NON_RENEWAL_NOTICE_PERIOD", None, None, quote=quote)
    r003 = next(r for r in pb.rules if r.id == "R003")
    res = evaluate_single_constraint(
        obligation=ob, rule=r003, constraint=r003.constraints[0], constraint_id="R003_C1"
    )
    assert res["comparison_result"] == "MISSING_VALUE"
    assert res["requires_review"] is True


def test_case_f_conflicting_notice_periods_preserve_ambiguity():
    """Separate sections state 20 days and 45 days for non-renewal notice -> CONFLICT."""
    pb = _playbook()
    obs = {
        "S2_O1": _ob("S2_O1", "NON_RENEWAL_NOTICE_PERIOD", 20, "days", clause_id="C002", quote="20 days prior notice of non-renewal"),
        "S8_O1": _ob("S8_O1", "NON_RENEWAL_NOTICE_PERIOD", 45, "days", clause_id="C008", quote="45 days prior notice of non-renewal"),
    }
    # Even if Gemini selects one directly, sibling conflict preserves ambiguity!
    res = evaluate_numeric_constraints(
        pb,
        obs,
        [{"obligation_id": "S2_O1", "rule_id": "R003", "constraint_id": "R003_C1"}],
    )
    item = res["results"][0]
    assert item["comparison_result"] == "CONFLICT"
    assert item["requires_review"] is True
    assert set(item["conflicting_obligation_ids"]) == {"S2_O1", "S8_O1"}


def test_case_g_wrong_obligation_single_verified_candidate_recovers_without_permanent_escalation():
    """Gemini requests INITIAL_CONTRACT_TERM (12 months); single verified NON_RENEWAL_NOTICE_PERIOD (10 days) recovers."""
    pb = _playbook()
    obs = {
        "C001_O01": _ob("C001_O01", "INITIAL_CONTRACT_TERM", 12, "months", quote="initial term of 12 months"),
        "C001_O02": _ob("C001_O02", "NON_RENEWAL_NOTICE_PERIOD", 10, "days", quote="at least 10 days prior to the end of the then-current term"),
    }
    out = evaluate_numeric_constraints(
        pb,
        obs,
        [{"obligation_id": "C001_O01", "rule_id": "R003", "constraint_id": "R003_C1"}],
    )
    assert out["corrected_count"] == 1
    assert len(out["rejected_mappings"]) == 1
    item = out["results"][0]
    assert item["mapping_corrected"] is True
    assert item["obligation_id"] == "C001_O02"
    assert item["original_requested_obligation_id"] == "C001_O01"
    assert item["comparison_result"] == "FAIL"
    assert item["actual_value"] == 10
    assert item["actual_unit"] == "days"

    # When uncertainty engine runs on the recovered finding with NO incompatible unit flag,
    # it must NOT permanently escalate R003_C1!
    r003 = next(r for r in pb.rules if r.id == "R003")
    finding = Finding(
        id="F001",
        clause_id="C001",
        rule_id="R003",
        constraint_id="R003_C1",
        obligation_id="C001_O02",
        category="Auto-Renewal",
        title="Short non-renewal notice",
        source_quote="at least 10 days prior to the end of the then-current term",
        evidence_verified=True,
        finding_status=FindingStatus.DEVIATION,
        severity=Severity.HIGH,
        confidence_level=ConfidenceLevel.HIGH,
        numeric_evaluation=item,
        explanation="10 days < 30 days.",
    )
    gated = apply_uncertainty_gates(finding, rule=r003, incompatible_units=False)
    assert gated.mandatory_escalation is False
    assert gated.decision_category != DecisionCategory.MANDATORY_ESCALATION


def test_case_h_wrong_obligation_multiple_plausible_candidates_no_unsafe_recovery():
    """Multiple compatible verified candidates exist -> reject mapping, DO NOT auto-select."""
    pb = _playbook()
    obs = {
        "WRONG": _ob("WRONG", "INITIAL_CONTRACT_TERM", 12, "months", quote="initial term of 12 months"),
        "CAND_1": _ob("CAND_1", "NON_RENEWAL_NOTICE_PERIOD", 30, "days", clause_id="C001", quote="30 days notice of non-renewal"),
        "CAND_2": _ob("CAND_2", "NON_RENEWAL_NOTICE_PERIOD", 30, "days", clause_id="C005", quote="30 days prior non-renewal notice"),
    }
    out = evaluate_numeric_constraints(
        pb,
        obs,
        [{"obligation_id": "WRONG", "rule_id": "R003", "constraint_id": "R003_C1"}],
    )
    assert out["corrected_count"] == 0
    item = out["results"][0]
    assert item["comparison_result"] == "OBLIGATION_MISMATCH"
    assert item["mapping_corrected"] is False
    assert item["requires_review"] is True
    assert set(item["candidate_obligation_ids"]) == {"CAND_1", "CAND_2"}
    assert out["rejected_mappings"][0]["recovered"] is False


def test_case_i_no_auto_renewal_provision_is_not_applicable():
    """Contract with NO auto-renewal provision marks conditional auto-renewal rule NOT_APPLICABLE."""
    pb = _playbook()
    extraction = ContractExtraction(
        document_id="doc-no-ar",
        title="Fixed Term Services Agreement",
        clauses=[
            ExtractedClause(
                clause_id="C001",
                section_number="1",
                heading="Term",
                category="Term",
                original_text="This Agreement lasts for a fixed term of 12 months and terminates automatically upon expiration.",
                obligations=[
                    _ob("C001_O01", "INITIAL_CONTRACT_TERM", 12, "months", quote="fixed term of 12 months")
                ],
            )
        ],
    )
    clauses = [
        ContractClause(
            id="C001",
            section_number="1",
            title="Term",
            original_text=extraction.clauses[0].original_text,
            start_offset=0,
            end_offset=len(extraction.clauses[0].original_text),
            document_id="doc-no-ar",
        )
    ]
    validated_na, rejected_na = sanitize_not_applicable_rules(
        playbook=pb,
        claimed_na_ids={"R003"},
        numeric_evaluations=[],
        extraction=extraction,
        clauses=clauses,
    )
    assert "R003" in validated_na
    assert "R003" not in rejected_na

    _, rows = reconcile_policy_outcomes(
        playbook=pb,
        extraction=extraction,
        findings=[],
        numeric_evaluations=[],
        not_applicable_rule_ids=validated_na,
        clauses=clauses,
    )
    r003_rows = [r for r in rows if r["rule_id"] == "R003"]
    assert len(r003_rows) == 2
    assert all(r["evaluation_state"] == "NOT_APPLICABLE" for r in r003_rows)


def test_case_j_changed_company_names_numbering_and_section_order():
    """No sample-specific company names, clause numbers, or section ordering dependencies."""
    custom_pb = Playbook(
        name="Unseen Custom Playbook",
        version="1.0.0",
        rules=[
            PlaybookRule(
                id="POL_NOTICE",
                category="Opt-Out Timing",
                original_rule_text="Non-renewal notice must be at least 30 days.",
                rationale="Operational lead time.",
                evaluation_type=EvaluationType.DETERMINISTIC,
                constraints=[
                    RuleConstraint(
                        metric="opt_out_notice",
                        operator=ConstraintOperator.GTE,
                        value=30,
                        unit="days",
                        applicable_obligation_types=["NON_RENEWAL_NOTICE_PERIOD"],
                        disallowed_obligation_types=["INITIAL_CONTRACT_TERM", "PAYMENT_DUE_PERIOD"],
                    )
                ],
                escalation_policy=EscalationPolicy(escalate_on_deviation=False, escalate_on_uncertainty=False),
            )
        ],
    )
    obs = {
        "SEC9_O1": _ob("SEC9_O1", "PAYMENT_DUE_PERIOD", 45, "days", clause_id="SEC9", quote="Acme shall pay Globex within 45 days of receipt"),
        "SEC4_O1": _ob("SEC4_O1", "INITIAL_CONTRACT_TERM", 24, "months", clause_id="SEC4", quote="initial period of twenty-four (24) months"),
        "SEC2_O1": _ob("SEC2_O1", "NON_RENEWAL_NOTICE_PERIOD", 14, "days", clause_id="SEC2", quote="fourteen (14) days advance notice to prevent renewal"),
    }
    out = evaluate_numeric_constraints(
        custom_pb,
        obs,
        [{"obligation_id": "SEC9_O1", "rule_id": "POL_NOTICE"}],
    )
    item = out["results"][0]
    assert item["mapping_corrected"] is True
    assert item["obligation_id"] == "SEC2_O1"
    assert item["actual_value"] == 14
    assert item["comparison_result"] == "FAIL"


def test_word_digit_conflict_and_formats_and_day_qualifiers():
    """Verify word/digit conflicts, Net 30, within 45 days, 12 months, and business vs calendar days."""
    assert verify_numeric_value_in_quote(30, "days", "Payment terms are Net 30.")["verified"] is True
    assert verify_numeric_value_in_quote(45, "days", "payable within 45 days of receipt")["verified"] is True
    assert verify_numeric_value_in_quote(12, "months", "twelve (12) months preceding the claim")["verified"] is True
    assert verify_numeric_value_in_quote(30, "days", "thirty days' written notice")["verified"] is True

    # Contradiction: thirty (15) days
    conflict = verify_numeric_value_in_quote(30, "days", "at least thirty (15) days prior notice")
    assert conflict["conflict"] is True
    assert conflict["verified"] is False

    # Day qualifier mismatch: business days vs plain days (no silent conversion!)
    qual = verify_numeric_value_in_quote(30, "days", "within 30 business days")
    assert qual["conflict"] is True
    assert qual["verified"] is False
