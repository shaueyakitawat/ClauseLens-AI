"""Trust, uncertainty, and decision engine with mutually exclusive triage categories.

Strictly separates:
- Policy compliance (`finding_status`)
- Decision triage (`decision_category`: AUTO_SUGGEST / HUMAN_REVIEW / MANDATORY_ESCALATION / REQUEST_CLARIFICATION / COMPLIANT)
- Confidence (`confidence_level` / `finding_reliable`)
- Risk severity (`severity`)
- Recommended action (`recommended_action`)
- Mandatory escalation (`mandatory_escalation` + honest `escalation_source`: PLAYBOOK_POLICY / SAFETY_CHECK / NONE)
- Replacement verification (`replacement_verified` / `replacement_validation_status`)

Never assigns arbitrary numerical confidence percentages.
Never labels a safety check as an explicit company playbook policy.
"""

from typing import Any, Dict, List, Optional

from app.models.finding import (
    ConfidenceLevel,
    DecisionCategory,
    Finding,
    FindingStatus,
    RecommendedAction,
    ReplacementValidationStatus,
    ValidationCheckResult,
)
from app.models.playbook import PlaybookRule


def apply_uncertainty_gates(
    finding: Finding,
    *,
    rule: Optional[PlaybookRule] = None,
    has_numeric_conflict: bool = False,
    missing_critical_value: bool = False,
    incompatible_units: bool = False,
    unresolved_parties: bool = False,
    contradicts_deterministic: bool = False,
    processing_failed: bool = False,
) -> Finding:
    """Compute final trust dimensions, decision category, verification checks, and action."""
    confidence_reasons: List[str] = list(finding.confidence_reasons)
    escalation_reasons: List[str] = list(finding.human_review_reasons)
    unresolved_questions: List[str] = list(finding.unresolved_questions)

    def _add(target: List[str], reason: str) -> None:
        if reason and reason not in target:
            target.append(reason)

    rep_status = finding.replacement_validation_status
    replacement_validated = rep_status == ReplacementValidationStatus.VERIFIED
    has_replacement = bool(finding.suggested_replacement and finding.suggested_replacement.strip())

    # Incomplete / processing failure state.
    if processing_failed or finding.finding_status == FindingStatus.INCOMPLETE:
        _add(confidence_reasons, "Required analysis did not complete.")
        _add(escalation_reasons, "Review evaluation was incomplete.")
        _add(unresolved_questions, "Re-run analysis or review the clause manually.")
        finding.confidence_level = ConfidenceLevel.UNDETERMINED
        finding.confidence_reasons = confidence_reasons
        finding.requires_human_review = True
        finding.mandatory_escalation = False
        finding.escalation_source = "INCOMPLETE_ANALYSIS"
        finding.decision_category = DecisionCategory.HUMAN_REVIEW
        finding.human_review_reasons = escalation_reasons
        finding.unresolved_questions = unresolved_questions
        finding.finding_reliable = False
        finding.auto_suggestion_allowed = False
        finding.suggested_action_permitted = False
        finding.human_approval_mandatory = False
        finding.recommended_action = RecommendedAction.RETRY_ANALYSIS
        finding.verification_checks = {
            "source_verified": bool(finding.evidence_verified),
            "policy_identified": rule is not None,
            "party_scope_verified": not unresolved_parties,
            "values_verified": False,
            "units_compatible": not incompatible_units,
            "conflicting_evidence": has_numeric_conflict or contradicts_deterministic,
            "replacement_validated": False,
            "mandatory_escalation": False,
            "explicit_playbook_escalation": False,
            "safety_escalation": False,
            "optional_human_review": True,
        }
        return finding

    low_triggers = False
    medium_triggers = False
    clarification_triggers = False

    if contradicts_deterministic:
        low_triggers = True
        _add(confidence_reasons, "Model conclusion contradicted deterministic rule evaluation.")
        _add(escalation_reasons, "Safety check: contradiction with deterministic numeric evaluation.")
        _add(unresolved_questions, "Resolve discrepancy between literal numeric evaluation and semantic interpretation.")

    if has_numeric_conflict:
        low_triggers = True
        clarification_triggers = True
        _add(confidence_reasons, "Contract contains conflicting numerical wording and digits.")
        _add(escalation_reasons, "Safety check: conflicting numerical wording and digits.")
        _add(unresolved_questions, "Confirm which stated quantity governs.")

    if incompatible_units:
        low_triggers = True
        clarification_triggers = True
        _add(confidence_reasons, "Extracted unit is incompatible with active policy unit.")
        _add(escalation_reasons, "Safety check: incompatible units (no silent conversion permitted).")
        _add(unresolved_questions, "Confirm equivalent contractual unit basis.")

    if missing_critical_value:
        low_triggers = True
        clarification_triggers = True
        _add(confidence_reasons, "A critical numerical or conditional value is missing.")
        _add(escalation_reasons, "Missing policy-critical information requires clarification.")
        _add(unresolved_questions, "Obtain missing threshold, notice period, or condition from counterparty.")

    if unresolved_parties:
        medium_triggers = True
        _add(confidence_reasons, "Protected or responsible contract parties are not unambiguously scoped by the policy.")
        _add(escalation_reasons, "Ambiguous party or business scope requires human review.")
        _add(unresolved_questions, "Confirm which party's obligation or liability this policy rule governs.")

    # Evidence verification check (MISSING_CLAUSE intentionally has no quote).
    if finding.finding_status != FindingStatus.MISSING_CLAUSE:
        if finding.evidence_verified is False:
            low_triggers = True
            _add(confidence_reasons, "Supporting source quote could not be verified in the original contract.")
            _add(escalation_reasons, "Safety check: supporting source quote could not be verified verbatim.")
        elif finding.evidence_verified is None:
            medium_triggers = True
            _add(confidence_reasons, "Evidence verification has not yet run.")
    else:
        medium_triggers = True
        _add(confidence_reasons, "Absence of a required provision requires human confirmation.")
        _add(escalation_reasons, "Potentially missing required clause requires reviewer confirmation.")

    if finding.finding_status == FindingStatus.HUMAN_REVIEW:
        medium_triggers = True

    if finding.finding_status == FindingStatus.OUTSIDE_PLAYBOOK:
        medium_triggers = True
        finding.is_advisory = True
        _add(confidence_reasons, "Observation falls outside the supplied company playbook.")

    if rule is None and finding.finding_status != FindingStatus.OUTSIDE_PLAYBOOK:
        medium_triggers = True
        _add(confidence_reasons, "No exact active playbook rule linked to this finding.")

    # Detect deviations where no replacement is available because policy parameters are absent (e.g., jurisdiction).
    missing_policy_parameter = (
        finding.finding_status == FindingStatus.DEVIATION
        and not has_replacement
        and rule is not None
        and rule.evaluation_type.value == "semantic"
    )
    if missing_policy_parameter:
        clarification_triggers = True
        _add(
            unresolved_questions,
            "Provide the approved business parameter (e.g., jurisdiction or policy term) before drafting replacement text.",
        )

    # Distinguish EXPLICIT playbook escalation policy vs SAFETY-BASED escalation.
    explicit_playbook_escalation = False
    safety_escalation = False

    if rule is not None:
        if (
            finding.finding_status == FindingStatus.DEVIATION
            and rule.escalation_policy.escalate_on_deviation
        ):
            explicit_playbook_escalation = True
            _add(
                escalation_reasons,
                rule.escalation_policy.reason
                or f"Active playbook rule {rule.id} explicitly requires escalation on deviation.",
            )
        if (
            finding.finding_status in {FindingStatus.HUMAN_REVIEW, FindingStatus.MISSING_CLAUSE}
            and rule.escalation_policy.escalate_on_uncertainty
        ):
            explicit_playbook_escalation = True
            _add(
                escalation_reasons,
                rule.escalation_policy.reason
                or f"Active playbook rule {rule.id} explicitly requires escalation on uncertainty.",
            )

    # Independently justified safety restrictions (NOT labelled as company playbook policy).
    # Note: ambiguous party scope routes cleanly to HUMAN_REVIEW rather than mandatory escalation.
    if (
        contradicts_deterministic
        or has_numeric_conflict
        or incompatible_units
        or finding.evidence_verified is False
    ):
        safety_escalation = True

    mandatory_escalation = explicit_playbook_escalation or safety_escalation
    if explicit_playbook_escalation and safety_escalation:
        escalation_source = "PLAYBOOK_AND_SAFETY"
    elif explicit_playbook_escalation:
        escalation_source = "PLAYBOOK_POLICY"
    elif safety_escalation:
        escalation_source = "SAFETY_CHECK"
    else:
        escalation_source = None

    # Compute qualitative confidence (never arbitrary numeric percentages).
    if low_triggers:
        confidence = ConfidenceLevel.LOW
        finding_reliable = False
    elif medium_triggers:
        confidence = ConfidenceLevel.MEDIUM
        finding_reliable = True
    else:
        confidence = ConfidenceLevel.HIGH
        finding_reliable = True
        _add(
            confidence_reasons,
            "Verified source quote matches active playbook rule with consistent evaluation.",
        )

    # Auto-suggestion requires independently VERIFIED replacement (no new unrelated terms / no review flags).
    auto_suggestion_allowed = (
        has_replacement
        and rep_status == ReplacementValidationStatus.VERIFIED
        and not mandatory_escalation
        and finding_reliable
        and finding.finding_status == FindingStatus.DEVIATION
        and finding.evidence_verified is True
        and not unresolved_parties
        and not contradicts_deterministic
        and not has_numeric_conflict
        and not incompatible_units
        and not missing_critical_value
    )

    # Mutually exclusive DecisionCategory assignment.
    if mandatory_escalation:
        decision_category = DecisionCategory.MANDATORY_ESCALATION
    elif clarification_triggers:
        decision_category = DecisionCategory.REQUEST_CLARIFICATION
    elif finding.finding_status == FindingStatus.COMPLIANT and not unresolved_parties:
        decision_category = DecisionCategory.COMPLIANT
    elif auto_suggestion_allowed:
        decision_category = DecisionCategory.AUTO_SUGGEST
    else:
        decision_category = DecisionCategory.HUMAN_REVIEW

    # RecommendedAction aligned with DecisionCategory.
    if finding.finding_status == FindingStatus.OUTSIDE_PLAYBOOK:
        recommended_action = RecommendedAction.REVIEW_ADVISORY
    elif decision_category == DecisionCategory.COMPLIANT:
        recommended_action = RecommendedAction.NO_ACTION
    elif decision_category == DecisionCategory.REQUEST_CLARIFICATION:
        recommended_action = RecommendedAction.REQUEST_CLARIFICATION
    elif decision_category == DecisionCategory.MANDATORY_ESCALATION:
        recommended_action = (
            RecommendedAction.SUGGEST_EDIT
            if (has_replacement and rep_status != ReplacementValidationStatus.INVALID)
            else RecommendedAction.ESCALATE
        )
    elif decision_category == DecisionCategory.AUTO_SUGGEST:
        recommended_action = RecommendedAction.SUGGEST_EDIT
    else:
        recommended_action = (
            RecommendedAction.SUGGEST_EDIT
            if (has_replacement and rep_status != ReplacementValidationStatus.INVALID)
            else RecommendedAction.ESCALATE
        )

    requires_human = decision_category in {
        DecisionCategory.MANDATORY_ESCALATION,
        DecisionCategory.HUMAN_REVIEW,
        DecisionCategory.REQUEST_CLARIFICATION,
    }

    verification_checks: Dict[str, Any] = {
        "source_verified": (
            True
            if finding.finding_status == FindingStatus.MISSING_CLAUSE
            else bool(finding.evidence_verified)
        ),
        "policy_identified": rule is not None,
        "party_scope_verified": not unresolved_parties,
        "values_verified": not (has_numeric_conflict or missing_critical_value),
        "units_compatible": not incompatible_units,
        "conflicting_evidence": has_numeric_conflict or contradicts_deterministic,
        "replacement_validated": replacement_validated,
        "mandatory_escalation": mandatory_escalation,
        "explicit_playbook_escalation": explicit_playbook_escalation,
        "safety_escalation": safety_escalation,
        "optional_human_review": (
            not mandatory_escalation
            and decision_category in {DecisionCategory.HUMAN_REVIEW, DecisionCategory.REQUEST_CLARIFICATION}
        ),
    }

    finding.confidence_level = confidence
    finding.confidence_reasons = confidence_reasons
    finding.decision_category = decision_category
    finding.escalation_source = escalation_source
    finding.requires_human_review = requires_human
    finding.mandatory_escalation = mandatory_escalation
    finding.human_review_reasons = escalation_reasons
    finding.unresolved_questions = unresolved_questions
    finding.finding_reliable = finding_reliable
    finding.auto_suggestion_allowed = auto_suggestion_allowed
    finding.suggested_action_permitted = (
        has_replacement and rep_status != ReplacementValidationStatus.INVALID and not safety_escalation
    )
    finding.human_approval_mandatory = mandatory_escalation
    finding.replacement_verified = replacement_validated
    finding.recommended_action = recommended_action
    finding.verification_checks = verification_checks

    finding.validation_results = [
        vr for vr in finding.validation_results if vr.check_name != "uncertainty_gate"
    ]
    finding.validation_results.append(
        ValidationCheckResult(
            check_name="uncertainty_gate",
            passed=not low_triggers,
            message=(
                f"Category={decision_category.value}; confidence={confidence.value}; "
                f"mandatory_escalation={mandatory_escalation} ({escalation_source or 'none'})."
            ),
            details=verification_checks,
        )
    )
    return finding
