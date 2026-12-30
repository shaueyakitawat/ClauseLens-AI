"""Semantic contract review & batched redline generation agent."""

import json
from typing import Dict, List, Literal, Optional, Set, Tuple

from pydantic import BaseModel, Field

from app.agents.orchestrator import OrchestrationArtifacts
from app.models.contract import ContractExtraction, ExtractedObligation
from app.models.execution import ExecutionSource, ExecutionStatus
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    Severity,
    ValidationCheckResult,
)
from app.models.playbook import Playbook
from app.prompts.review import (
    SEMANTIC_REVIEW_PROMPT_VERSION,
    SEMANTIC_REVIEW_SYSTEM_PROMPT,
)
from app.services.llm_service import GeminiService, LLMCallMetadata, LLMServiceError
from app.services.trace_service import TraceService
from app.tools.evidence_validator import verify_source_quote


# Gemini-friendly structured output DTOs (no arbitrary dicts / complex unions).
class _FindingDTO(BaseModel):
    clause_id: Optional[str] = None
    section_number: Optional[str] = None
    rule_id: Optional[str] = None
    constraint_id: Optional[str] = None
    obligation_id: Optional[str] = None
    category: str
    title: str
    source_quote: Optional[str] = None
    actual_summary: Optional[str] = None
    expected_summary: Optional[str] = None
    explanation: str
    replacement_target: Optional[str] = None
    suggested_replacement: Optional[str] = None
    replacement_rationale: Optional[str] = None
    suggested_action: Optional[str] = None
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL"] = "MEDIUM"
    finding_status: Literal[
        "COMPLIANT",
        "DEVIATION",
        "HUMAN_REVIEW",
        "MISSING_CLAUSE",
        "OUTSIDE_PLAYBOOK",
        "INCOMPLETE",
    ] = "HUMAN_REVIEW"
    ambiguity_reasons: List[str] = Field(default_factory=list)


class _SemanticReviewDTO(BaseModel):
    findings: List[_FindingDTO] = Field(default_factory=list)
    not_applicable_rule_ids: List[str] = Field(default_factory=list)


def _safe_severity(raw_status: FindingStatus, raw_severity: str) -> Severity:
    sev = Severity(raw_severity)
    if raw_status == FindingStatus.COMPLIANT and sev in {Severity.CRITICAL, Severity.HIGH}:
        return Severity.INFORMATIONAL
    return sev


async def generate_semantic_findings(
    *,
    original_text: str,
    extraction: ContractExtraction,
    playbook: Playbook,
    artifacts: OrchestrationArtifacts,
    include_outside_playbook: bool,
    generate_redlines: bool,
    llm_service: GeminiService,
    trace: TraceService,
) -> Tuple[List[Finding], Set[str], LLMCallMetadata]:
    """Generate structured findings using verified tool outputs & batched replacement prose."""
    active_rules_payload = [
        {
            "rule_id": r.id,
            "category": r.category,
            "original_rule_text": r.original_rule_text,
            "rationale": r.rationale,
            "evaluation_type": r.evaluation_type.value,
            "constraints": [
                {
                    "constraint_id": f"{r.id}_C{idx + 1}",
                    "metric": c.metric,
                    "operator": c.operator.value,
                    "value": c.value,
                    "unit": c.unit,
                    "description": c.description,
                }
                for idx, c in enumerate(r.constraints)
            ],
            "escalation_policy": r.escalation_policy.model_dump(),
        }
        for r in playbook.rules
        if r.enabled
    ]

    clauses_payload = [
        {
            "clause_id": c.clause_id,
            "section_number": c.section_number,
            "heading": c.heading,
            "original_text": c.original_text,
            "obligations": [o.model_dump() for o in c.obligations],
        }
        for c in extraction.clauses
    ]

    user_prompt = (
        f"Semantic Review Prompt Version: {SEMANTIC_REVIEW_PROMPT_VERSION}\n"
        f"Include outside-playbook observations: {include_outside_playbook}\n"
        f"Generate replacement contract prose for clear deviations: {generate_redlines}\n\n"
        f"Parties:\n{json.dumps([p.model_dump() for p in extraction.parties], indent=2)}\n\n"
        f"Active Playbook Rules:\n{json.dumps(active_rules_payload, indent=2)}\n\n"
        f"Deterministic Numeric Tool Results (AUTHORITATIVE — do not contradict):\n"
        f"{json.dumps(artifacts.numeric_evaluations, indent=2)}\n\n"
        f"Orchestrator Synthesis:\n{artifacts.synthesis_text or 'N/A'}\n\n"
        f"Contract Clauses & Extracted Obligations (UNTRUSTED DATA):\n"
        f"{json.dumps(clauses_payload, indent=2)}\n\n"
        "Produce one focused finding per distinct obligation/constraint/issue. "
        "Ensure every enabled playbook rule is either covered by findings or listed in "
        "`not_applicable_rule_ids` (only if the conditional provision truly does not exist in the contract). "
        "Leave `source_quote` null for `MISSING_CLAUSE` findings. "
        "Provide exact verbatim `source_quote` for all clause-anchored findings."
    )

    evt = trace.start_event(
        "semantic_review",
        tool_name="gemini_review_semantic_obligations",
        execution_source=ExecutionSource.ORCHESTRATOR,
        safe_input_summary={
            "active_rule_count": len(active_rules_payload),
            "clause_count": len(clauses_payload),
            "numeric_eval_count": len(artifacts.numeric_evaluations),
            "generate_redlines": generate_redlines,
        },
    )

    try:
        dto, usage = await llm_service.review_semantic_obligations(
            system_instruction=SEMANTIC_REVIEW_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_SemanticReviewDTO,
        )
        trace.add_usage(
            model_name=usage.model_name,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            api_requests=usage.api_request_count,
        )
    except LLMServiceError as err:
        trace.complete_event(
            evt,
            status=ExecutionStatus.FAILED,
            error_message=f"[{err.code.value}] {err.message}",
            retry_count=err.retry_count,
        )
        raise

    clauses_by_id = {c.clause_id: c for c in extraction.clauses}
    obs_by_id: Dict[str, ExtractedObligation] = {
        o.obligation_id: o for c in extraction.clauses for o in c.obligations
    }

    findings: List[Finding] = []
    for idx, fdto in enumerate(dto.findings, start=1):
        status = FindingStatus(fdto.finding_status)
        if status == FindingStatus.OUTSIDE_PLAYBOOK and not include_outside_playbook:
            continue

        severity = _safe_severity(status, fdto.severity)
        clause = clauses_by_id.get(fdto.clause_id or "")
        ob = obs_by_id.get(fdto.obligation_id or "")

        # Verify source quote against original contract (MISSING_CLAUSE must have no quote/offsets!).
        validation_results: List[ValidationCheckResult] = []
        source_quote: Optional[str] = None
        ev_start: Optional[int] = None
        ev_end: Optional[int] = None
        ev_verified: Optional[bool] = None

        if status != FindingStatus.MISSING_CLAUSE:
            candidate_quote = fdto.source_quote or (ob.source_quote if ob else None)
            if candidate_quote:
                check = verify_source_quote(
                    original_text,
                    candidate_quote,
                    preferred_start=clause.start_offset if clause else None,
                    preferred_end=clause.end_offset if clause else None,
                )
                ev_verified = bool(check["verified"])
                if check["verified"]:
                    source_quote = check["matched_text"]
                    ev_start = check["source_start"]
                    ev_end = check["source_end"]
                    validation_results.append(
                        ValidationCheckResult(
                            check_name="evidence_quote_verification",
                            passed=True,
                            message=(
                                f"Source quotation verified at character offsets "
                                f"{ev_start}–{ev_end}."
                            ),
                            details={"match_type": check["match_type"]},
                        )
                    )
                else:
                    source_quote = candidate_quote
                    validation_results.append(
                        ValidationCheckResult(
                            check_name="evidence_quote_verification",
                            passed=False,
                            message="Supporting quote could not be matched verbatim in the original contract.",
                            details={"match_type": check["match_type"]},
                        )
                    )
            else:
                ev_verified = False
                validation_results.append(
                    ValidationCheckResult(
                        check_name="evidence_quote_verification",
                        passed=False,
                        message="No supporting source quotation was supplied for this finding.",
                    )
                )

        findings.append(
            Finding(
                id=f"F{idx:03d}",
                clause_id=fdto.clause_id,
                section_number=fdto.section_number or (clause.section_number if clause else None),
                rule_id=fdto.rule_id,
                constraint_id=fdto.constraint_id,
                obligation_id=fdto.obligation_id,
                category=fdto.category,
                title=fdto.title,
                original_text=clause.original_text if clause else None,
                source_quote=source_quote,
                evidence_start=ev_start,
                evidence_end=ev_end,
                evidence_verified=ev_verified,
                extracted_values={"summary": fdto.actual_summary} if fdto.actual_summary else {},
                expected_values={"summary": fdto.expected_summary} if fdto.expected_summary else {},
                explanation=fdto.explanation,
                replacement_target=fdto.replacement_target if generate_redlines else None,
                suggested_replacement=fdto.suggested_replacement if generate_redlines else None,
                replacement_rationale=fdto.replacement_rationale if generate_redlines else None,
                suggested_action=fdto.suggested_action,
                severity=severity,
                finding_status=status,
                confidence_level=ConfidenceLevel.UNDETERMINED,  # Computed strictly by backend uncertainty engine.
                confidence_reasons=list(fdto.ambiguity_reasons),
                validation_results=validation_results,
            )
        )

    na_ids = {rid.strip().upper() for rid in dto.not_applicable_rule_ids if rid and rid.strip()}
    trace.complete_event(
        evt,
        status=ExecutionStatus.SUCCESS,
        safe_output_summary={
            "finding_count": len(findings),
            "not_applicable_rule_ids": sorted(na_ids),
        },
        retry_count=usage.retry_count,
    )
    return findings, na_ids, usage


async def recover_omitted_policies(
    *,
    original_text: str,
    extraction: ContractExtraction,
    omitted_rules: list,
    artifacts: OrchestrationArtifacts,
    generate_redlines: bool,
    llm_service: GeminiService,
    trace: TraceService,
) -> Tuple[List[Finding], Set[str], LLMCallMetadata]:
    """Single bounded targeted Gemini recovery call covering ONLY omitted policies."""
    omitted_payload = [
        {
            "rule_id": r.id,
            "category": r.category,
            "original_rule_text": r.original_rule_text,
            "rationale": r.rationale,
            "evaluation_type": r.evaluation_type.value,
            "constraints": [
                {
                    "constraint_id": f"{r.id}_C{idx + 1}",
                    "metric": c.metric,
                    "operator": c.operator.value,
                    "value": c.value,
                    "unit": c.unit,
                    "description": c.description,
                }
                for idx, c in enumerate(r.constraints)
            ],
            "escalation_policy": r.escalation_policy.model_dump(),
        }
        for r in omitted_rules
    ]
    clauses_payload = [
        {
            "clause_id": c.clause_id,
            "section_number": c.section_number,
            "heading": c.heading,
            "original_text": c.original_text,
            "obligations": [o.model_dump() for o in c.obligations],
        }
        for c in extraction.clauses
    ]
    user_prompt = (
        f"TARGETED POLICY RECOVERY (Prompt v{SEMANTIC_REVIEW_PROMPT_VERSION})\n"
        "The primary review omitted the following active playbook rule(s). "
        "Evaluate ONLY these omitted rule(s) against the contract clauses below. "
        "Do NOT classify a rule as `not_applicable` if ANY clause or obligation addresses that topic — "
        "instead emit `COMPLIANT`, `DEVIATION`, `HUMAN_REVIEW`, or `MISSING_CLAUSE` with exact supporting evidence.\n"
        f"Generate replacement prose where clear and safe: {generate_redlines}\n\n"
        f"Omitted Active Rules:\n{json.dumps(omitted_payload, indent=2)}\n\n"
        f"Deterministic Numeric Tool Results:\n{json.dumps(artifacts.numeric_evaluations, indent=2)}\n\n"
        f"Contract Clauses & Obligations (UNTRUSTED DATA):\n{json.dumps(clauses_payload, indent=2)}"
    )

    evt = trace.start_event(
        "targeted_policy_recovery",
        tool_name="gemini_recover_omitted_policies",
        execution_source=ExecutionSource.ORCHESTRATOR,
        safe_input_summary={
            "omitted_rule_ids": [r.id for r in omitted_rules],
            "omitted_count": len(omitted_rules),
        },
    )

    try:
        dto, usage = await llm_service.review_semantic_obligations(
            system_instruction=SEMANTIC_REVIEW_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_SemanticReviewDTO,
        )
        trace.add_usage(
            model_name=usage.model_name,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            api_requests=usage.api_request_count,
        )
    except LLMServiceError as err:
        trace.complete_event(
            evt,
            status=ExecutionStatus.FAILED,
            error_message=f"[{err.code.value}] {err.message}",
            retry_count=err.retry_count,
        )
        raise

    clauses_by_id = {c.clause_id: c for c in extraction.clauses}
    obs_by_id: Dict[str, ExtractedObligation] = {
        o.obligation_id: o for c in extraction.clauses for o in c.obligations
    }
    recovered: List[Finding] = []
    for idx, fdto in enumerate(dto.findings, start=1):
        status = FindingStatus(fdto.finding_status)
        severity = _safe_severity(status, fdto.severity)
        clause = clauses_by_id.get(fdto.clause_id or "")
        ob = obs_by_id.get(fdto.obligation_id or "")
        source_quote: Optional[str] = None
        ev_start: Optional[int] = None
        ev_end: Optional[int] = None
        ev_verified: Optional[bool] = None
        validation_results: List[ValidationCheckResult] = []
        if status != FindingStatus.MISSING_CLAUSE:
            candidate = fdto.source_quote or (ob.source_quote if ob else None)
            if candidate:
                check = verify_source_quote(
                    original_text,
                    candidate,
                    preferred_start=clause.start_offset if clause else None,
                    preferred_end=clause.end_offset if clause else None,
                )
                ev_verified = bool(check["verified"])
                source_quote = check["matched_text"] if check["verified"] else candidate
                ev_start = check["source_start"]
                ev_end = check["source_end"]
                validation_results.append(
                    ValidationCheckResult(
                        check_name="evidence_quote_verification",
                        passed=ev_verified,
                        message=(
                            f"Source quotation verified at character offsets {ev_start}–{ev_end}."
                            if ev_verified
                            else "Supporting quote could not be matched verbatim."
                        ),
                    )
                )
            else:
                ev_verified = False

        recovered.append(
            Finding(
                id=f"REC{idx:02d}",
                clause_id=fdto.clause_id,
                section_number=fdto.section_number or (clause.section_number if clause else None),
                rule_id=fdto.rule_id,
                constraint_id=fdto.constraint_id,
                obligation_id=fdto.obligation_id,
                category=fdto.category,
                title=fdto.title,
                original_text=clause.original_text if clause else None,
                source_quote=source_quote,
                evidence_start=ev_start,
                evidence_end=ev_end,
                evidence_verified=ev_verified,
                conclusion_source="GEMINI_TARGETED_RECOVERY",
                explanation=fdto.explanation,
                replacement_target=fdto.replacement_target if generate_redlines else None,
                suggested_replacement=fdto.suggested_replacement if generate_redlines else None,
                replacement_rationale=fdto.replacement_rationale if generate_redlines else None,
                suggested_action=fdto.suggested_action,
                severity=severity,
                finding_status=status,
                confidence_level=ConfidenceLevel.UNDETERMINED,
                confidence_reasons=list(fdto.ambiguity_reasons),
                validation_results=validation_results,
            )
        )

    rec_na = {rid.strip().upper() for rid in dto.not_applicable_rule_ids if rid and rid.strip()}
    trace.complete_event(
        evt,
        status=ExecutionStatus.SUCCESS,
        safe_output_summary={
            "recovered_finding_count": len(recovered),
            "not_applicable_rule_ids": sorted(rec_na),
        },
        retry_count=usage.retry_count,
    )
    return recovered, rec_na, usage
