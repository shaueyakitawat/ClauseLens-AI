"""Finding models, enums, trust/decision fields, and state consistency validators."""

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class FindingStatus(str, Enum):
    COMPLIANT = "COMPLIANT"
    DEVIATION = "DEVIATION"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    MISSING_CLAUSE = "MISSING_CLAUSE"
    OUTSIDE_PLAYBOOK = "OUTSIDE_PLAYBOOK"
    INCOMPLETE = "INCOMPLETE"


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFORMATIONAL = "INFORMATIONAL"


class ConfidenceLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNDETERMINED = "UNDETERMINED"


class HumanDecision(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EDITED = "EDITED"
    ESCALATED = "ESCALATED"


class RecommendedAction(str, Enum):
    NO_ACTION = "NO_ACTION"
    SUGGEST_EDIT = "SUGGEST_EDIT"
    ESCALATE = "ESCALATE"
    REQUEST_CLARIFICATION = "REQUEST_CLARIFICATION"
    REVIEW_ADVISORY = "REVIEW_ADVISORY"
    RETRY_ANALYSIS = "RETRY_ANALYSIS"


class DecisionCategory(str, Enum):
    """Mutually exclusive triage category separating suggestion, review, and escalation."""

    AUTO_SUGGEST = "AUTO_SUGGEST"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    MANDATORY_ESCALATION = "MANDATORY_ESCALATION"
    REQUEST_CLARIFICATION = "REQUEST_CLARIFICATION"
    COMPLIANT = "COMPLIANT"


class ReplacementValidationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"
    INVALID = "INVALID"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class ConstraintEvaluationState(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    AMBIGUOUS = "AMBIGUOUS"
    MISSING_REQUIRED_INFORMATION = "MISSING_REQUIRED_INFORMATION"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    INCOMPLETE = "INCOMPLETE"


class ValidationCheckResult(BaseModel):
    """Outcome of a deterministic validator (evidence, redline, rule check)."""

    check_name: str = Field(..., min_length=1)
    passed: bool
    message: Optional[str] = Field(default=None)
    details: Optional[Dict[str, Any]] = Field(default=None)


class RedlineValidationReport(BaseModel):
    """Independent validation report for a proposed replacement edit."""

    status: ReplacementValidationStatus = ReplacementValidationStatus.NOT_AVAILABLE
    validation_checks: List[ValidationCheckResult] = Field(default_factory=list)
    corrected_constraints: List[str] = Field(default_factory=list)
    remaining_issues: List[str] = Field(default_factory=list)
    newly_introduced_terms: List[str] = Field(default_factory=list)
    validation_explanation: str = ""
    target_start: Optional[int] = Field(default=None, ge=0)
    target_end: Optional[int] = Field(default=None, ge=0)
    ambiguous_target: bool = False
    revised_numeric_values: List[Dict[str, Any]] = Field(default_factory=list)
    post_edit_numeric_result: Optional[str] = None


class Finding(BaseModel):
    """Single clause/rule review finding with strictly separated trust dimensions."""

    id: str = Field(..., min_length=1)
    clause_id: Optional[str] = Field(default=None)
    section_number: Optional[str] = Field(default=None)
    rule_id: Optional[str] = Field(default=None)
    constraint_id: Optional[str] = Field(default=None)
    obligation_id: Optional[str] = Field(default=None)
    category: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    original_text: Optional[str] = Field(default=None)
    source_quote: Optional[str] = Field(default=None)
    evidence_start: Optional[int] = Field(default=None, ge=0)
    evidence_end: Optional[int] = Field(default=None, ge=0)
    evidence_verified: Optional[bool] = Field(default=None)
    extracted_values: Dict[str, Any] = Field(default_factory=dict)
    expected_values: Dict[str, Any] = Field(default_factory=dict)
    numeric_evaluation: Optional[Dict[str, Any]] = Field(default=None)
    numeric_outcome: Optional[str] = Field(default=None)
    semantic_outcome: Optional[str] = Field(default=None)
    affected_party: Optional[str] = Field(default=None)
    conclusion_source: str = Field(default="GEMINI_SEMANTIC")
    explanation: str = Field(..., min_length=1)

    # Replacement fields (AI suggestion preserved separately from reviewer edits)
    replacement_target: Optional[str] = Field(default=None)
    target_start: Optional[int] = Field(default=None, ge=0)
    target_end: Optional[int] = Field(default=None, ge=0)
    suggested_replacement: Optional[str] = Field(default=None)
    original_ai_replacement: Optional[str] = Field(default=None)
    reviewer_edited_replacement: Optional[str] = Field(default=None)
    replacement_rationale: Optional[str] = Field(default=None)
    suggested_action: Optional[str] = Field(default=None)
    replacement_verified: bool = Field(default=False)
    replacement_validation_status: ReplacementValidationStatus = Field(
        default=ReplacementValidationStatus.NOT_AVAILABLE
    )
    redline_validation: Optional[RedlineValidationReport] = Field(default=None)

    # Independent risk, compliance, confidence, action & escalation dimensions
    severity: Severity
    finding_status: FindingStatus
    confidence_level: ConfidenceLevel
    confidence_reasons: List[str] = Field(default_factory=list)
    decision_category: DecisionCategory = Field(default=DecisionCategory.HUMAN_REVIEW)
    escalation_source: Optional[str] = Field(default=None)
    recommended_action: RecommendedAction = Field(default=RecommendedAction.NO_ACTION)
    mandatory_escalation: bool = Field(default=False)
    auto_suggestion_allowed: bool = Field(default=False)
    requires_human_review: bool = Field(default=False)
    human_review_reasons: List[str] = Field(default_factory=list)
    unresolved_questions: List[str] = Field(default_factory=list)
    verification_checks: Dict[str, Any] = Field(default_factory=dict)
    finding_reliable: Optional[bool] = Field(default=None)
    suggested_action_permitted: Optional[bool] = Field(default=None)
    human_approval_mandatory: Optional[bool] = Field(default=None)
    is_advisory: bool = Field(default=False)
    post_edit_resolved: bool = Field(default=False)
    edit_id: Optional[str] = Field(default=None)

    validation_results: List[ValidationCheckResult] = Field(default_factory=list)
    human_decision: HumanDecision = Field(default=HumanDecision.PENDING)
    reviewer_notes: Optional[str] = Field(default=None)

    @model_validator(mode="after")
    def validate_state_combinations(self) -> "Finding":
        if (self.evidence_start is None) != (self.evidence_end is None):
            raise ValueError(
                "evidence_start and evidence_end must both be provided or both be omitted"
            )
        if (
            self.evidence_start is not None
            and self.evidence_end is not None
            and self.evidence_end < self.evidence_start
        ):
            raise ValueError(
                "evidence_end must be greater than or equal to evidence_start"
            )

        if self.finding_status == FindingStatus.MISSING_CLAUSE:
            if (
                self.source_quote is not None
                or self.evidence_start is not None
                or self.evidence_end is not None
            ):
                raise ValueError(
                    "MISSING_CLAUSE findings must not contain source_quote, "
                    "evidence_start, or evidence_end"
                )

        if self.finding_status == FindingStatus.COMPLIANT and self.severity in {
            Severity.CRITICAL,
            Severity.HIGH,
        }:
            raise ValueError(
                "COMPLIANT findings cannot have HIGH or CRITICAL severity"
            )

        if self.finding_status == FindingStatus.OUTSIDE_PLAYBOOK:
            self.is_advisory = True

        return self
