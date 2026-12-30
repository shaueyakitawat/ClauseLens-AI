"""Review request, result, edit tracking, preview, audit, simulation, and export models."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from .contract import ContractClause, ContractExtraction
from .execution import ExecutionEvent, UsageMetadata
from .finding import (
    Finding,
    FindingStatus,
    HumanDecision,
    ReplacementValidationStatus,
)
from .playbook import Playbook


class ReviewStatus(str, Enum):
    CREATED = "CREATED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class DecisionAction(str, Enum):
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    EDIT = "EDIT"
    ESCALATE = "ESCALATE"
    RESET = "RESET"


class ReviewOptions(BaseModel):
    """Configurable execution options for a contract review run."""

    include_outside_playbook: bool = Field(default=True)
    generate_redlines: bool = Field(default=True)
    strict_evidence_validation: bool = Field(default=True)


class ReviewRequest(BaseModel):
    """Input payload for initiating a contract review."""

    contract_text: Optional[str] = Field(default=None)
    document_id: Optional[str] = Field(default=None)
    playbook: Optional[Playbook] = Field(default=None)
    review_options: ReviewOptions = Field(default_factory=ReviewOptions)

    @model_validator(mode="after")
    def require_contract_source(self) -> "ReviewRequest":
        has_text = bool(self.contract_text and self.contract_text.strip())
        has_doc_id = bool(self.document_id and self.document_id.strip())
        if not has_text and not has_doc_id:
            raise ValueError(
                "Either contract_text or document_id must be provided"
            )
        return self


class ProposedEdit(BaseModel):
    """Structured immutable-offset edit anchored to original contract text."""

    edit_id: str
    finding_id: str
    clause_id: Optional[str] = None
    original_start: int = Field(..., ge=0)
    original_end: int = Field(..., ge=0)
    original_text: str
    replacement_text: str
    document_hash: str
    verification_status: ReplacementValidationStatus = (
        ReplacementValidationStatus.NOT_AVAILABLE
    )
    conflict_ids: List[str] = Field(default_factory=list)
    decision_status: HumanDecision = HumanDecision.PENDING
    is_insertion: bool = False


class EditConflict(BaseModel):
    """Structured overlap conflict between two proposed or accepted edits."""

    conflict_id: str
    edit_ids: List[str]
    finding_ids: List[str]
    clause_id: Optional[str] = None
    overlap_start: int = Field(..., ge=0)
    overlap_end: int = Field(..., ge=0)
    reason: str


class DecisionAuditEvent(BaseModel):
    """Per-review human decision audit entry (prototype unauthenticated workflow)."""

    event_id: str
    finding_id: str
    previous_decision: HumanDecision
    new_decision: HumanDecision
    action: DecisionAction
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    reviewer_notes: Optional[str] = None
    edit_metadata: Dict[str, Any] = Field(default_factory=dict)
    identity_note: str = "Prototype reviewer (unauthenticated)"


class RuleCoverageItem(BaseModel):
    """Tracks evaluation coverage separately from business resolution."""

    rule_id: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    evaluated: bool = Field(default=False)
    coverage_state: str = Field(default="UNEVALUATED")
    business_resolution: str = Field(default="UNRESOLVED")
    finding_ids: List[str] = Field(default_factory=list)
    evaluated_constraints: List[str] = Field(default_factory=list)
    unresolved_constraints: List[str] = Field(default_factory=list)
    status: Optional[FindingStatus] = Field(default=None)
    notes: Optional[str] = Field(default=None)


class PolicyCoverageReport(BaseModel):
    """Structured policy coverage accounting across active playbook rules."""

    total_active_rules: int = Field(default=0, ge=0)
    evaluated_rules: List[str] = Field(default_factory=list)
    partially_evaluated_rules: List[str] = Field(default_factory=list)
    unevaluated_rules: List[str] = Field(default_factory=list)
    potentially_missing_clauses: List[str] = Field(default_factory=list)
    not_applicable_rules: List[str] = Field(default_factory=list)
    unresolved_constraints: List[Dict[str, Any]] = Field(default_factory=list)
    items: List[RuleCoverageItem] = Field(default_factory=list)


class ReviewSummary(BaseModel):
    """Aggregate metrics separating evaluation, confidence, risk, and decisions."""

    total_clauses: int = Field(default=0, ge=0)
    total_active_rules: int = Field(default=0, ge=0)
    total_rules_checked: int = Field(default=0, ge=0)
    evaluated_rules: int = Field(default=0, ge=0)
    fully_evaluated_rules: int = Field(default=0, ge=0)
    partially_evaluated_rules: int = Field(default=0, ge=0)
    unresolved_rules: int = Field(default=0, ge=0)
    total_findings: int = Field(default=0, ge=0)
    compliant_findings: int = Field(default=0, ge=0)
    deviations: int = Field(default=0, ge=0)
    human_review_required: int = Field(default=0, ge=0)
    mandatory_escalations: int = Field(default=0, ge=0)
    auto_suggested_count: int = Field(default=0, ge=0)
    needs_review_count: int = Field(default=0, ge=0)
    clarification_needed_count: int = Field(default=0, ge=0)
    missing_clauses: int = Field(default=0, ge=0)
    outside_playbook: int = Field(default=0, ge=0)
    advisory_observations: int = Field(default=0, ge=0)
    incomplete_checks: int = Field(default=0, ge=0)
    critical_findings: int = Field(default=0, ge=0)
    high_findings: int = Field(default=0, ge=0)
    medium_findings: int = Field(default=0, ge=0)
    low_findings: int = Field(default=0, ge=0)
    suggested_edits: int = Field(default=0, ge=0)
    accepted_suggestions: int = Field(default=0, ge=0)
    rejected_suggestions: int = Field(default=0, ge=0)
    edited_suggestions: int = Field(default=0, ge=0)
    pending_decisions: int = Field(default=0, ge=0)
    validated_resolutions: int = Field(default=0, ge=0)
    unresolved_deviations: int = Field(default=0, ge=0)
    conflicting_edits: int = Field(default=0, ge=0)
    total_duration_ms: float = Field(default=0.0, ge=0.0)
    counts_by_status: Dict[str, int] = Field(default_factory=dict)
    counts_by_severity: Dict[str, int] = Field(default_factory=dict)
    counts_by_confidence: Dict[str, int] = Field(default_factory=dict)


class ReviewResult(BaseModel):
    """Complete result returned for a contract review session."""

    review_id: str = Field(..., min_length=1)
    document_id: str = Field(..., min_length=1)
    document_hash: Optional[str] = Field(default=None)
    document_version: int = Field(default=1, ge=1)
    original_text: Optional[str] = Field(default=None)
    revised_text: Optional[str] = Field(default=None)
    playbook_version: str = Field(..., min_length=1)
    status: ReviewStatus = Field(default=ReviewStatus.CREATED)
    current_stage: Optional[str] = Field(default="INITIALIZED")
    failed_stage: Optional[str] = Field(default=None)
    contract_metadata: Dict[str, Any] = Field(default_factory=dict)
    playbook_snapshot: Optional[Playbook] = Field(default=None)
    clauses: List[ContractClause] = Field(default_factory=list)
    extraction: Optional[ContractExtraction] = Field(default=None)
    findings: List[Finding] = Field(default_factory=list)
    proposed_edits: List[ProposedEdit] = Field(default_factory=list)
    edit_conflicts: List[EditConflict] = Field(default_factory=list)
    decision_audit_log: List[DecisionAuditEvent] = Field(default_factory=list)
    constraint_reconciliation: List[Dict[str, Any]] = Field(default_factory=list)
    execution_trace: List[ExecutionEvent] = Field(default_factory=list)
    rule_coverage: List[RuleCoverageItem] = Field(default_factory=list)
    policy_coverage: Optional[PolicyCoverageReport] = Field(default=None)
    summary: ReviewSummary = Field(default_factory=ReviewSummary)
    usage_metadata: Optional[UsageMetadata] = Field(default=None)
    processing_errors: List[str] = Field(default_factory=list)
    total_duration_ms: Optional[float] = Field(default=None, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = Field(default=None)


class ReviewAcceptedResponse(BaseModel):
    """HTTP 202 payload returned when an asynchronous review is queued."""

    review_id: str
    status: ReviewStatus


class HumanDecisionUpdateRequest(BaseModel):
    """Request payload for PATCH /api/reviews/{review_id}/findings/{finding_id}.

    Supports Phase 3 `action` (`ACCEPT`, `REJECT`, `EDIT`, `ESCALATE`, `RESET`)
    and backward-compatible Phase 1 `human_decision` field.
    """

    action: Optional[DecisionAction] = None
    human_decision: Optional[HumanDecision] = None
    replacement_text: Optional[str] = None
    edited_replacement: Optional[str] = None
    reviewer_notes: Optional[str] = None
    document_hash: Optional[str] = None
    confirm_escalation_override: bool = False

    def resolved_action(self) -> DecisionAction:
        if self.action is not None:
            return self.action
        mapping = {
            HumanDecision.ACCEPTED: DecisionAction.ACCEPT,
            HumanDecision.REJECTED: DecisionAction.REJECT,
            HumanDecision.EDITED: DecisionAction.EDIT,
            HumanDecision.ESCALATED: DecisionAction.ESCALATE,
            HumanDecision.PENDING: DecisionAction.RESET,
        }
        if self.human_decision is not None:
            return mapping[self.human_decision]
        raise ValueError("Either 'action' or 'human_decision' must be provided.")

    def resolved_replacement_text(self) -> Optional[str]:
        if self.replacement_text is not None:
            return self.replacement_text
        return self.edited_replacement


class ReviewPreviewResponse(BaseModel):
    """Response payload for GET /api/reviews/{review_id}/preview."""

    review_id: str
    document_id: str
    document_hash: Optional[str] = None
    document_version: int = 1
    is_draft: bool = True
    original_text: str
    revised_text: str
    accepted_edits: List[ProposedEdit] = Field(default_factory=list)
    pending_edits: List[ProposedEdit] = Field(default_factory=list)
    rejected_edits: List[ProposedEdit] = Field(default_factory=list)
    conflicts: List[EditConflict] = Field(default_factory=list)
    escalated_findings: List[str] = Field(default_factory=list)
    summary: ReviewSummary = Field(default_factory=ReviewSummary)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SimulationChange(BaseModel):
    """Single what-if threshold override for POST /api/reviews/{review_id}/simulate."""

    rule_id: str = Field(..., min_length=1)
    constraint_id: str = Field(..., min_length=1)
    value: Any
    unit: Optional[str] = None


class SimulationRequest(BaseModel):
    """Request payload for deterministic playbook simulation."""

    changes: List[SimulationChange] = Field(..., min_length=1)


class SimulationResultItem(BaseModel):
    rule_id: str
    constraint_id: str
    original_constraint: Dict[str, Any]
    simulated_constraint: Dict[str, Any]
    actual_contract_value: Any = None
    actual_contract_unit: Optional[str] = None
    previous_numerical_result: Optional[str] = None
    simulated_numerical_result: str
    affected_findings: List[str] = Field(default_factory=list)
    explanation: str
    requires_full_reanalysis: bool = False


class SimulationResponse(BaseModel):
    review_id: str
    is_what_if_only: bool = True
    playbook_version: str
    results: List[SimulationResultItem] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExportRequest(BaseModel):
    """Request payload for exporting a completed review report."""

    format: str = Field(default="docx", pattern="^(json|markdown|docx)$")
    include_trace: bool = Field(default=True)
    include_accepted_only: bool = Field(default=False)
