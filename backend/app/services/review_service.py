"""End-to-end contract review pipeline with policy reconciliation & redline validation."""

from datetime import datetime, timezone
import logging
import time
from typing import Dict, List, Optional, Set, Tuple
import uuid

from app.agents.clause_extractor import extract_contract_facts
from app.agents.orchestrator import OrchestrationArtifacts, run_orchestration_session
from app.agents.semantic_reviewer import (
    generate_semantic_findings,
    recover_omitted_policies,
)
from app.config import Settings, get_settings
from app.models.contract import (
    ContractClause,
    ContractDocument,
    ContractExtraction,
    SourceType,
)
from app.models.execution import ExecutionSource, ExecutionStatus
from app.models.finding import (
    DecisionCategory,
    Finding,
    FindingStatus,
    HumanDecision,
    ReplacementValidationStatus,
    Severity,
    ValidationCheckResult,
)
from app.models.playbook import Playbook, PlaybookRule
from app.models.review import (
    EditConflict,
    PolicyCoverageReport,
    ReviewRequest,
    ReviewResult,
    ReviewStatus,
    ReviewSummary,
)
from app.services.groq_service import GroqService
from app.services.llm_service import GeminiService, LLMErrorCode, LLMServiceError
from app.services.playbook_service import load_default_playbook, validate_playbook_payload
from app.services.reconciliation_service import (
    find_omitted_policies,
    reconcile_policy_outcomes,
    sanitize_not_applicable_rules,
)
from app.services.redline_service import build_proposed_edits, reconstruct_revised_text
from app.services.session_store import SessionStore
from app.services.trace_service import TraceService
from app.tools.document_parser import DocumentParseError, parse_text_document
from app.tools.policy_coverage import check_policy_coverage
from app.tools.redline_validator import validate_redline
from app.tools.uncertainty_engine import apply_uncertainty_gates

logger = logging.getLogger("clauselens.review")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_review_summary(
    *,
    clauses: List[ContractClause],
    findings: List[Finding],
    coverage: PolicyCoverageReport,
    conflicts: Optional[List[EditConflict]] = None,
    total_duration_ms: float = 0.0,
) -> ReviewSummary:
    """Compute ReviewSummary strictly separating evaluation, risk, confidence, and decisions."""
    by_status: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    by_confidence: Dict[str, int] = {}

    human_review_required = 0
    mandatory_escalations = 0
    auto_suggested_count = 0
    needs_review_count = 0
    clarification_needed_count = 0
    suggested_edits = 0
    accepted_suggestions = 0
    rejected_suggestions = 0
    edited_suggestions = 0
    pending_decisions = 0
    validated_resolutions = 0
    unresolved_deviations = 0
    advisory_observations = 0

    for f in findings:
        st = f.finding_status.value
        sev = f.severity.value
        conf = f.confidence_level.value
        by_status[st] = by_status.get(st, 0) + 1
        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_confidence[conf] = by_confidence.get(conf, 0) + 1

        if f.is_advisory or f.finding_status == FindingStatus.OUTSIDE_PLAYBOOK:
            advisory_observations += 1

        # Mutually exclusive DecisionCategory counters (no double-counting).
        if f.decision_category == DecisionCategory.AUTO_SUGGEST:
            auto_suggested_count += 1
        elif f.decision_category == DecisionCategory.MANDATORY_ESCALATION:
            mandatory_escalations += 1
        elif f.decision_category == DecisionCategory.REQUEST_CLARIFICATION:
            clarification_needed_count += 1
        elif f.decision_category == DecisionCategory.HUMAN_REVIEW:
            needs_review_count += 1

        if f.requires_human_review or f.finding_status == FindingStatus.HUMAN_REVIEW:
            human_review_required += 1
        if f.suggested_replacement and f.suggested_replacement.strip():
            suggested_edits += 1

        if f.human_decision == HumanDecision.ACCEPTED:
            accepted_suggestions += 1
        elif f.human_decision == HumanDecision.REJECTED:
            rejected_suggestions += 1
        elif f.human_decision == HumanDecision.EDITED:
            edited_suggestions += 1
        elif f.human_decision == HumanDecision.PENDING and (
            f.finding_status != FindingStatus.COMPLIANT
        ):
            pending_decisions += 1

        if f.post_edit_resolved:
            validated_resolutions += 1

        if (
            not f.is_advisory
            and f.finding_status in {FindingStatus.DEVIATION, FindingStatus.MISSING_CLAUSE}
            and not f.post_edit_resolved
        ):
            unresolved_deviations += 1

    # Deviations exclude advisory outside-playbook observations.
    binding_deviations = sum(
        1 for f in findings
        if not f.is_advisory and f.finding_status == FindingStatus.DEVIATION
    )
    unresolved_rules = sum(
        1 for item in coverage.items
        if item.business_resolution in {"UNRESOLVED", "ESCALATED"}
    )

    return ReviewSummary(
        total_clauses=len(clauses),
        total_active_rules=coverage.total_active_rules,
        total_rules_checked=len(coverage.evaluated_rules) + len(coverage.partially_evaluated_rules),
        evaluated_rules=len(coverage.evaluated_rules),
        fully_evaluated_rules=len(coverage.evaluated_rules),
        partially_evaluated_rules=len(coverage.partially_evaluated_rules),
        unresolved_rules=unresolved_rules,
        total_findings=len(findings),
        compliant_findings=by_status.get(FindingStatus.COMPLIANT.value, 0),
        deviations=binding_deviations,
        human_review_required=human_review_required,
        mandatory_escalations=mandatory_escalations,
        auto_suggested_count=auto_suggested_count,
        needs_review_count=needs_review_count,
        clarification_needed_count=clarification_needed_count,
        missing_clauses=by_status.get(FindingStatus.MISSING_CLAUSE.value, 0),
        outside_playbook=by_status.get(FindingStatus.OUTSIDE_PLAYBOOK.value, 0),
        advisory_observations=advisory_observations,
        incomplete_checks=by_status.get(FindingStatus.INCOMPLETE.value, 0),
        critical_findings=by_severity.get(Severity.CRITICAL.value, 0),
        high_findings=by_severity.get(Severity.HIGH.value, 0),
        medium_findings=by_severity.get(Severity.MEDIUM.value, 0),
        low_findings=by_severity.get(Severity.LOW.value, 0),
        suggested_edits=suggested_edits,
        accepted_suggestions=accepted_suggestions,
        rejected_suggestions=rejected_suggestions,
        edited_suggestions=edited_suggestions,
        pending_decisions=pending_decisions,
        validated_resolutions=validated_resolutions,
        unresolved_deviations=unresolved_deviations,
        conflicting_edits=len(conflicts or []),
        total_duration_ms=max(0.0, round(total_duration_ms, 2)),
        counts_by_status=by_status,
        counts_by_severity=by_severity,
        counts_by_confidence=by_confidence,
    )


def refresh_review_metrics(review: ReviewResult) -> None:
    """Recompute coverage and summary after human decisions or edits.

    Preserves validated evaluation evidence (`not_applicable_rule_ids` and
    `evaluated_constraints_map`) from the original review coverage so unrelated
    human decisions never regress NOT_APPLICABLE or evaluated rules to UNEVALUATED.
    Genuinely incomplete evaluations are never promoted to complete.
    """
    if review.playbook_snapshot is not None:
        existing_cov = review.policy_coverage
        existing_items = (
            existing_cov.items if existing_cov is not None else review.rule_coverage
        )
        preserved_na: Set[str] = set()
        if existing_cov is not None:
            preserved_na.update(r.upper() for r in existing_cov.not_applicable_rules if r)
        preserved_eval_map: Dict[str, List[str]] = {}
        incomplete_rule_ids = {
            f.rule_id.upper()
            for f in review.findings
            if f.rule_id and f.finding_status == FindingStatus.INCOMPLETE
        }
        for item in existing_items:
            rid = item.rule_id.upper()
            if item.coverage_state == "NOT_APPLICABLE":
                preserved_na.add(rid)
            if item.evaluated_constraints and rid not in incomplete_rule_ids:
                preserved_eval_map[rid] = list(item.evaluated_constraints)

        coverage = check_policy_coverage(
            review.playbook_snapshot,
            findings=review.findings,
            evaluated_constraints_map=preserved_eval_map,
            not_applicable_rule_ids=preserved_na,
        )
        review.policy_coverage = coverage
        review.rule_coverage = coverage.items
    else:
        coverage = review.policy_coverage or PolicyCoverageReport()

    review.summary = compute_review_summary(
        clauses=review.clauses,
        findings=review.findings,
        coverage=coverage,
        conflicts=review.edit_conflicts,
        total_duration_ms=review.total_duration_ms or 0.0,
    )


def _deduplicate_findings(findings: List[Finding]) -> List[Finding]:
    seen: Set[Tuple[Optional[str], Optional[str], Optional[str], Optional[int], Optional[int], str]] = set()
    unique: List[Finding] = []
    for f in findings:
        key = (
            f.obligation_id,
            f.rule_id,
            f.constraint_id,
            f.evidence_start,
            f.evidence_end,
            f.category.lower(),
        )
        if key in seen and (f.obligation_id or f.constraint_id or f.evidence_start is not None):
            continue
        seen.add(key)
        unique.append(f)
    return unique


def _match_numeric_eval(
    finding: Finding,
    numeric_evals: List[Dict],
) -> Optional[Dict]:
    if not finding.rule_id:
        return None
    rid = finding.rule_id.upper()
    cid = (finding.constraint_id or "").upper()
    oid = finding.obligation_id

    def _priority(ev: Dict) -> int:
        res = ev.get("comparison_result")
        if res in ("PASS", "FAIL", "CONFLICT") and ev.get("mapping_corrected"):
            return 0
        if res in ("PASS", "FAIL", "CONFLICT"):
            return 1
        if res in ("MISSING_VALUE", "INCOMPATIBLE_UNIT", "INCOMPATIBLE_SCOPE"):
            return 2
        if res == "OBLIGATION_MISMATCH":
            return 3
        return 4

    candidates = [
        ev for ev in numeric_evals
        if (ev.get("rule_id") or "").upper() == rid
        and ev.get("comparison_result") not in ("NO_RULE", "NO_CONSTRAINT")
        and (not cid or (ev.get("constraint_id") or "").upper() == cid)
    ]
    if not candidates:
        return None

    # First prefer exact obligation_id match among non-mismatch results.
    exact = [ev for ev in candidates if oid and ev.get("obligation_id") == oid]
    if exact:
        exact.sort(key=_priority)
        return exact[0]

    candidates.sort(key=_priority)
    return candidates[0]


def prepare_review_session(
    *,
    request: ReviewRequest,
    session_store: SessionStore,
    settings: Optional[Settings] = None,
) -> Tuple[ReviewResult, ContractDocument, Playbook]:
    """Validate inputs and create an initial PROCESSING ReviewResult in storage."""
    cfg = settings or get_settings()

    document: Optional[ContractDocument] = None
    if request.document_id and request.document_id.strip():
        document = session_store.get_document(request.document_id.strip())
        if document is None:
            raise DocumentParseError(
                "DOCUMENT_NOT_FOUND",
                f"Document '{request.document_id}' was not found in the active session.",
                status_code=404,
            )
    else:
        parsed = parse_text_document(
            request.contract_text or "",
            source_type=SourceType.TEXT,
        )
        document = ContractDocument(
            id=parsed.document_id,
            title=parsed.title,
            original_text=parsed.extracted_text,
            source_type=parsed.source_type,
            filename=parsed.filename,
            content_hash=parsed.content_hash,
        )
        session_store.save_document(document)

    if request.playbook is not None:
        validation = validate_playbook_payload(request.playbook.model_dump(mode="json"))
        if not validation.valid:
            first_err = validation.errors[0].message if validation.errors else "Invalid playbook."
            raise DocumentParseError("INVALID_PLAYBOOK", first_err, status_code=400)
        playbook = request.playbook.model_copy(deep=True)
    else:
        playbook = load_default_playbook(cfg.default_playbook_path)

    review_id = f"rev-{uuid.uuid4().hex[:12]}"
    review = ReviewResult(
        review_id=review_id,
        document_id=document.id,
        document_hash=document.content_hash,
        document_version=1,
        original_text=document.original_text,
        revised_text=document.original_text,
        playbook_version=playbook.version,
        status=ReviewStatus.PROCESSING,
        current_stage="QUEUED",
        contract_metadata={
            "document_id": document.id,
            "title": document.title,
            "filename": document.filename,
            "source_type": document.source_type.value,
            "character_count": len(document.original_text),
            "content_hash": document.content_hash,
        },
        playbook_snapshot=playbook,
        created_at=_utc_now(),
    )
    session_store.save_review(review)
    return review, document, playbook


def _build_deterministic_fallback_findings(
    *,
    playbook: Playbook,
    extraction: ContractExtraction,
    partial_artifacts: OrchestrationArtifacts,
    clauses: List[ContractClause],
    failed_stage: str,
    safe_error: str,
) -> Tuple[List[Finding], List[Dict], int]:
    """Build honest backend-derived fallback findings when Gemini fails mid-pipeline.

    - Preserves verified extracted obligations and actual deterministic numeric evaluations.
    - Labels deterministic findings explicitly as `DETERMINISTIC_FALLBACK`.
    - Marks unavailable semantic evaluations strictly as `INCOMPLETE` (never compliant).
    - Never fabricates replacement language.
    - Enforces existing mandatory escalation rules via `apply_uncertainty_gates`.
    Returns: (findings, reconciliation_rows, verified_deterministic_count)
    """
    raw_reconciled, rec_rows = reconcile_policy_outcomes(
        playbook=playbook,
        extraction=extraction,
        findings=[],
        numeric_evaluations=list(partial_artifacts.numeric_evaluations),
        not_applicable_rule_ids=set(),
        clauses=clauses,
        processing_failed=False,
    )
    rules_by_id: Dict[str, PlaybookRule] = {r.id.upper(): r for r in playbook.rules}
    obs_by_id = {o.obligation_id: o for c in extraction.clauses for o in c.obligations}

    final_findings: List[Finding] = []
    verified_count = 0
    for f in raw_reconciled:
        rule = rules_by_id.get((f.rule_id or "").upper())
        ob = obs_by_id.get(f.obligation_id or "")
        # Never fabricate replacement text during partial/fallback mode.
        f.suggested_replacement = None
        f.original_ai_replacement = None
        f.replacement_target = None
        f.replacement_verified = False
        f.replacement_validation_status = ReplacementValidationStatus.NOT_AVAILABLE

        num_eval = f.numeric_evaluation or _match_numeric_eval(f, partial_artifacts.numeric_evaluations)
        comp = num_eval.get("comparison_result") if num_eval else None
        is_verified_deterministic = bool(
            num_eval is not None
            and comp in {"PASS", "FAIL", "CONFLICT", "MISSING_VALUE", "INCOMPATIBLE_UNIT", "INCOMPATIBLE_SCOPE"}
            and (
                bool(f.evidence_verified)
                or comp == "MISSING_VALUE"
                or (ob is not None and ob.evidence_verified)
            )
        )

        if is_verified_deterministic and num_eval is not None:
            f.numeric_evaluation = num_eval
            f.conclusion_source = "DETERMINISTIC_FALLBACK"
            has_conflict = bool(ob and ob.numeric_conflict) or comp == "CONFLICT"
            missing_val = comp == "MISSING_VALUE"
            incompat_unit = comp in {"INCOMPATIBLE_UNIT", "INCOMPATIBLE_SCOPE"}
            unresolved_party = bool(
                any(vr.check_name == "party_scope_validation" and not vr.passed for vr in f.validation_results)
                or (f.finding_status == FindingStatus.HUMAN_REVIEW and f.numeric_outcome == "PASS")
            )
            if comp == "FAIL":
                f.finding_status = FindingStatus.DEVIATION
                f.title = f"{f.category}: Policy Deviation (Deterministic Fallback)"
                f.explanation = (
                    f"{num_eval.get('explanation', '')} "
                    f"Preserved from verified deterministic evaluation after AI failure at stage {failed_stage}. "
                    "No AI replacement language was generated."
                ).strip()
            elif comp == "PASS":
                if unresolved_party:
                    f.finding_status = FindingStatus.HUMAN_REVIEW
                    f.title = f"{f.category}: Numeric Check Passed — Scope Review Required (Fallback)"
                else:
                    f.finding_status = FindingStatus.COMPLIANT
                    f.title = f"{f.category}: Numeric Check Passed (Deterministic Fallback)"
            elif comp == "MISSING_VALUE":
                f.finding_status = FindingStatus.MISSING_CLAUSE if not f.source_quote else FindingStatus.HUMAN_REVIEW
                f.title = f"{f.category}: Missing Required Value (Deterministic Fallback)"
            else:
                f.finding_status = FindingStatus.HUMAN_REVIEW
                f.title = f"{f.category}: Ambiguous Check Requires Review (Deterministic Fallback)"

            f = apply_uncertainty_gates(
                f,
                rule=rule,
                has_numeric_conflict=has_conflict,
                missing_critical_value=missing_val,
                incompatible_units=incompat_unit,
                unresolved_parties=unresolved_party,
            )
            verified_count += 1
        else:
            # Semantic or unverified evaluation could not finish -> mark INCOMPLETE (never compliant!).
            f.finding_status = FindingStatus.INCOMPLETE
            f.semantic_outcome = "INCOMPLETE"
            f.conclusion_source = "DETERMINISTIC_FALLBACK_INCOMPLETE"
            f.severity = Severity.MEDIUM
            f.title = f"{f.category}: Incomplete — AI Analysis Unavailable"
            f.explanation = (
                f"AI semantic evaluation did not finish (failed at {failed_stage}: {safe_error}). "
                "This rule has NOT been marked compliant; manual review or retry is required."
            )
            f = apply_uncertainty_gates(f, rule=rule, processing_failed=True)

        final_findings.append(f)

    # Keep reconciliation rows synchronized with updated fallback statuses/sources.
    by_fid = {f.id: f for f in final_findings}
    for row in rec_rows:
        fids = row.get("finding_ids") or []
        if fids and fids[0] in by_fid:
            ff = by_fid[fids[0]]
            row["evaluation_state"] = (
                ff.semantic_outcome or ff.numeric_outcome or ff.finding_status.value
            )
            row["conclusion_source"] = ff.conclusion_source

    return final_findings, rec_rows, verified_count


async def execute_review_pipeline(
    *,
    review_id: str,
    document: ContractDocument,
    playbook: Playbook,
    request: ReviewRequest,
    session_store: SessionStore,
    llm_service: Optional[GeminiService] = None,
    groq_service: Optional[GroqService] = None,
    settings: Optional[Settings] = None,
) -> ReviewResult:
    """Execute the full traceable Gemini-powered pipeline with Phase 3 trust engine."""
    cfg = settings or get_settings()
    llm = llm_service or GeminiService(cfg)
    groq = groq_service or GroqService(cfg)
    trace = TraceService(review_id=review_id, model_name=llm.model_name)
    start_perf = time.perf_counter()

    review = session_store.get_review(review_id)
    if review is None:
        raise RuntimeError(f"Review '{review_id}' missing from session store.")

    extraction: Optional[ContractExtraction] = None
    partial_artifacts = OrchestrationArtifacts()
    current_stage = "DOCUMENT_PARSING"

    def _persist(stage: str, status: Optional[ReviewStatus] = None) -> None:
        review.current_stage = stage
        if status is not None:
            review.status = status
        review.execution_trace = trace.get_events()
        review.usage_metadata = trace.get_usage()
        review.total_duration_ms = round((time.perf_counter() - start_perf) * 1000, 2)
        session_store.save_review(review)

    try:
        # Step 1: Parse & segment document deterministically.
        parse_evt = trace.start_event(
            "document_parsing",
            tool_name="document_parser",
            execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
            safe_input_summary={
                "document_id": document.id,
                "source_type": document.source_type.value,
                "character_count": len(document.original_text),
            },
        )
        parsed = parse_text_document(
            document.original_text,
            title=document.title,
            filename=document.filename,
            source_type=document.source_type,
            document_id=document.id,
        )
        review.original_text = parsed.extracted_text
        review.revised_text = parsed.extracted_text
        review.document_hash = parsed.content_hash
        review.clauses = [
            ContractClause(
                id=sec.clause_id,
                section_number=sec.section_number,
                title=sec.heading,
                original_text=sec.original_text,
                start_offset=sec.start_offset,
                end_offset=sec.end_offset,
                document_id=document.id,
            )
            for sec in parsed.parsed_sections
        ]
        trace.complete_event(
            parse_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary={
                "section_count": len(parsed.parsed_sections),
                "warning_count": len(parsed.extraction_warnings),
            },
        )
        current_stage = "CLAUSE_EXTRACTION"
        _persist("CLAUSE_EXTRACTION")

        if not llm.is_configured():
            err_msg = (
                f"[{LLMErrorCode.MISSING_CREDENTIALS.value}] "
                "Gemini provider is not configured on the server. "
                "Set LLM_PROVIDER=gemini, LLM_API_KEY (or GEMINI_API_KEY), and LLM_MODEL."
            )
            trace.record_event(
                "provider_configuration_check",
                tool_name="gemini_service",
                execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
                status=ExecutionStatus.FAILED,
                error_message=err_msg,
            )
            review.processing_errors.append(err_msg)
            review.failed_stage = "PROVIDER_CONFIGURATION"
            coverage = check_policy_coverage(playbook)
            review.policy_coverage = coverage
            review.rule_coverage = coverage.items
            review.summary = compute_review_summary(
                clauses=review.clauses,
                findings=[],
                coverage=coverage,
                total_duration_ms=(time.perf_counter() - start_perf) * 1000,
            )
            review.completed_at = _utc_now()
            _persist("FAILED", ReviewStatus.FAILED)
            return review

        # Step 2: Factual clause & obligation extraction.
        extraction, _ = await extract_contract_facts(
            parsed=parsed,
            llm_service=llm,
            trace=trace,
        )
        review.extraction = extraction
        current_stage = "TOOL_ORCHESTRATION"
        _persist("TOOL_ORCHESTRATION")

        # Step 3: Native Gemini function-calling orchestration (writes progressively into partial_artifacts).
        artifacts = await run_orchestration_session(
            original_text=parsed.extracted_text,
            extraction=extraction,
            playbook=playbook,
            llm_service=llm,
            trace=trace,
            max_rounds=4,
            artifacts_out=partial_artifacts,
        )
        current_stage = "SEMANTIC_REVIEW"
        _persist("SEMANTIC_REVIEW")

        # Step 4: Semantic review & initial batched replacement generation.
        raw_findings, claimed_na_ids, _ = await generate_semantic_findings(
            original_text=parsed.extracted_text,
            extraction=extraction,
            playbook=playbook,
            artifacts=artifacts,
            include_outside_playbook=request.review_options.include_outside_playbook,
            generate_redlines=request.review_options.generate_redlines,
            llm_service=llm,
            trace=trace,
            groq_service=groq,
        )
        raw_findings = list(raw_findings)
        claimed_na_ids = set(claimed_na_ids)
        claimed_na_ids.update(artifacts.not_applicable_rule_ids)

        # Reject false NOT_APPLICABLE claims whenever evidence or evaluations exist.
        validated_na_ids, rejected_na_ids = sanitize_not_applicable_rules(
            playbook=playbook,
            claimed_na_ids=claimed_na_ids,
            numeric_evaluations=artifacts.numeric_evaluations,
            extraction=extraction,
            clauses=review.clauses,
        )
        if rejected_na_ids:
            trace.record_event(
                "reject_invalid_not_applicable",
                tool_name="sanitize_not_applicable_rules",
                execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
                status=ExecutionStatus.SUCCESS,
                safe_output_summary={
                    "rejected_not_applicable_rule_ids": rejected_na_ids,
                    "summary": (
                        f"Rejected invalid NOT_APPLICABLE claim(s) {rejected_na_ids} "
                        "because matching contract evidence or evaluations exist."
                    ),
                },
            )

        # Check for omitted active policies & run at most ONE bounded targeted Gemini recovery call.
        omitted_rules = find_omitted_policies(
            playbook=playbook,
            findings=raw_findings,
            validated_na_ids=validated_na_ids,
        )
        if omitted_rules:
            try:
                rec_findings, rec_na, _ = await recover_omitted_policies(
                    original_text=parsed.extracted_text,
                    extraction=extraction,
                    omitted_rules=omitted_rules,
                    artifacts=artifacts,
                    generate_redlines=request.review_options.generate_redlines,
                    llm_service=llm,
                    trace=trace,
                    groq_service=groq,
                )
                raw_findings.extend(rec_findings)
                if rec_na:
                    extra_na, _ = sanitize_not_applicable_rules(
                        playbook=playbook,
                        claimed_na_ids=rec_na,
                        numeric_evaluations=artifacts.numeric_evaluations,
                        extraction=extraction,
                        clauses=review.clauses,
                    )
                    validated_na_ids.update(extra_na)
            except LLMServiceError as rec_err:
                logger.warning(
                    "Targeted policy recovery failed for %s: %s",
                    review_id,
                    rec_err.code.value,
                )

        _persist("POLICY_RECONCILIATION")

        # Step 5: Deterministic Policy Reconciliation (handles any still-omitted constraints cleanly).
        rec_evt = trace.start_event(
            "policy_reconciliation",
            tool_name="reconciliation_service",
            execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
            safe_input_summary={
                "gemini_findings": len(raw_findings),
                "omitted_rules_before_recovery": [r.id for r in omitted_rules],
                "numeric_evaluations": len(artifacts.numeric_evaluations),
            },
        )
        reconciled_findings, reconciliation_rows = reconcile_policy_outcomes(
            playbook=playbook,
            extraction=extraction,
            findings=raw_findings,
            numeric_evaluations=artifacts.numeric_evaluations,
            not_applicable_rule_ids=validated_na_ids,
            clauses=review.clauses,
        )
        review.constraint_reconciliation = reconciliation_rows
        trace.complete_event(
            rec_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary={
                "reconciled_finding_count": len(reconciled_findings),
                "backend_added_count": len(reconciled_findings) - len(raw_findings),
                "constraint_rows": len(reconciliation_rows),
                "rejected_not_applicable": rejected_na_ids,
            },
        )

        # Step 6: Independent redline validation, deterministic consistency & trust gates.
        val_evt = trace.start_event(
            "redline_validation_and_trust_gates",
            tool_name="redline_validator+uncertainty_engine",
            execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
            safe_input_summary={
                "candidate_findings": len(reconciled_findings),
                "numeric_evaluations": len(artifacts.numeric_evaluations),
            },
        )
        rules_by_id: Dict[str, PlaybookRule] = {r.id.upper(): r for r in playbook.rules}
        clauses_by_id = {c.id: c for c in review.clauses}
        obs_by_id = {o.obligation_id: o for c in extraction.clauses for o in c.obligations}

        validated_findings: List[Finding] = []
        contradictions = 0
        redlines_verified = 0

        for finding in reconciled_findings:
            rule = rules_by_id.get((finding.rule_id or "").upper())
            clause = clauses_by_id.get(finding.clause_id or "")
            ob = obs_by_id.get(finding.obligation_id or "")
            num_eval = finding.numeric_evaluation or _match_numeric_eval(
                finding, artifacts.numeric_evaluations
            )

            has_conflict = bool(ob and ob.numeric_conflict)
            missing_val = False
            incompat_unit = False
            contradicts_det = False
            unresolved_party = bool(
                any(vr.check_name == "party_scope_validation" and not vr.passed for vr in finding.validation_results)
                or (
                    finding.conclusion_source == "BACKEND_RECONCILED_REVIEW"
                    and finding.finding_status == FindingStatus.HUMAN_REVIEW
                    and finding.numeric_outcome == "PASS"
                )
            )

            if num_eval is not None:
                finding.numeric_evaluation = num_eval
                comp = num_eval.get("comparison_result")
                if not finding.numeric_outcome and comp:
                    finding.numeric_outcome = {
                        "PASS": "PASS",
                        "FAIL": "FAIL",
                        "CONFLICT": "AMBIGUOUS",
                        "MISSING_VALUE": "MISSING_REQUIRED_INFORMATION",
                        "INCOMPATIBLE_UNIT": "AMBIGUOUS",
                        "INCOMPATIBLE_SCOPE": "AMBIGUOUS",
                        "OBLIGATION_MISMATCH": "AMBIGUOUS",
                        "SEMANTIC_REVIEW_REQUIRED": "AMBIGUOUS",
                    }.get(comp, "INCOMPLETE")
                if num_eval.get("actual_value") is not None:
                    finding.extracted_values["value"] = num_eval.get("actual_value")
                if num_eval.get("actual_unit") is not None:
                    finding.extracted_values["unit"] = num_eval.get("actual_unit")
                if num_eval.get("required_value") is not None:
                    finding.expected_values["value"] = num_eval.get("required_value")
                if num_eval.get("required_unit") is not None:
                    finding.expected_values["unit"] = num_eval.get("required_unit")
                if num_eval.get("operator") is not None:
                    finding.expected_values["operator"] = num_eval.get("operator")

                if num_eval.get("mapping_corrected"):
                    # Do NOT permanently escalate when verified deterministic recovery succeeded!
                    finding.validation_results.append(
                        ValidationCheckResult(
                            check_name="obligation_mapping_recovery",
                            passed=True,
                            message=num_eval.get("correction_note")
                            or (
                                f"Recovered compatible obligation "
                                f"'{num_eval.get('obligation_id')}' after rejecting "
                                f"'{num_eval.get('original_requested_obligation_id')}'."
                            ),
                            details=num_eval.get("rejected_mapping"),
                        )
                    )

                if comp == "CONFLICT":
                    has_conflict = True
                elif comp == "MISSING_VALUE":
                    missing_val = True
                elif comp in ("INCOMPATIBLE_UNIT", "INCOMPATIBLE_SCOPE", "OBLIGATION_MISMATCH"):
                    incompat_unit = True
                elif comp == "PASS" and finding.finding_status == FindingStatus.DEVIATION:
                    contradicts_det = True
                    contradictions += 1
                    finding.finding_status = FindingStatus.HUMAN_REVIEW
                    finding.validation_results.append(
                        ValidationCheckResult(
                            check_name="deterministic_consistency_check",
                            passed=False,
                            message=(
                                "Model flagged DEVIATION but deterministic rule evaluator "
                                "returned PASS. Escalated to HUMAN_REVIEW."
                            ),
                        )
                    )
                elif comp == "FAIL" and finding.finding_status == FindingStatus.COMPLIANT:
                    contradicts_det = True
                    contradictions += 1
                    finding.finding_status = FindingStatus.DEVIATION
                    finding.validation_results.append(
                        ValidationCheckResult(
                            check_name="deterministic_consistency_check",
                            passed=False,
                            message=(
                                "Model marked COMPLIANT but deterministic rule evaluator "
                                "returned FAIL. Overridden to DEVIATION and escalated."
                            ),
                        )
                    )
                elif not any(
                    vr.check_name == "deterministic_consistency_check"
                    for vr in finding.validation_results
                ):
                    finding.validation_results.append(
                        ValidationCheckResult(
                            check_name="deterministic_consistency_check",
                            passed=True,
                            message=f"Consistent with deterministic evaluation ({comp}).",
                        )
                    )

            # Independent A/B/C/D redline validation
            if finding.suggested_replacement:
                finding.original_ai_replacement = finding.suggested_replacement
            report = validate_redline(
                finding,
                parsed.extracted_text,
                rule=rule,
                clause_start=clause.start_offset if clause else None,
                clause_end=clause.end_offset if clause else None,
                parties=extraction.parties,
            )
            finding.redline_validation = report
            finding.replacement_validation_status = report.status
            finding.replacement_verified = report.status == ReplacementValidationStatus.VERIFIED
            if report.target_start is not None:
                finding.target_start = report.target_start
                finding.target_end = report.target_end
            if report.status == ReplacementValidationStatus.VERIFIED:
                redlines_verified += 1
            finding.validation_results.extend(report.validation_checks)

            # Enhanced uncertainty & decision engine
            finding = apply_uncertainty_gates(
                finding,
                rule=rule,
                has_numeric_conflict=has_conflict,
                missing_critical_value=missing_val,
                incompatible_units=incompat_unit,
                unresolved_parties=unresolved_party,
                contradicts_deterministic=contradicts_det,
            )
            validated_findings.append(finding)

        deduped = _deduplicate_findings(validated_findings)
        id_map: Dict[str, str] = {}
        for idx, f in enumerate(deduped, start=1):
            old_id = f.id
            f.id = f"F{idx:03d}"
            id_map[old_id] = f.id
        # Keep reconciliation rows synchronized with renumbered IDs
        for row in review.constraint_reconciliation:
            row["finding_ids"] = [id_map.get(fid, fid) for fid in row.get("finding_ids", [])]

        review.findings = deduped
        edits, conflicts = build_proposed_edits(review)
        revised_text, _ = reconstruct_revised_text(parsed.extracted_text, edits)
        review.proposed_edits = edits
        review.edit_conflicts = conflicts
        review.revised_text = revised_text

        trace.complete_event(
            val_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary={
                "final_findings": len(deduped),
                "duplicates_removed": len(validated_findings) - len(deduped),
                "deterministic_contradictions": contradictions,
                "redlines_verified": redlines_verified,
                "proposed_edits": len(edits),
                "overlapping_conflicts": len(conflicts),
            },
        )

        # Step 7: Independent policy coverage & business resolution accounting.
        cov_evt = trace.start_event(
            "policy_coverage_check",
            tool_name="check_policy_coverage",
            execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
            safe_input_summary={"active_rules": sum(1 for r in playbook.rules if r.enabled)},
        )
        coverage = check_policy_coverage(
            playbook,
            findings=deduped,
            evaluated_constraints_map=artifacts.evaluated_constraints_map,
            not_applicable_rule_ids=validated_na_ids,
        )
        review.policy_coverage = coverage
        review.rule_coverage = coverage.items
        trace.complete_event(
            cov_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary={
                "evaluated_rules": len(coverage.evaluated_rules),
                "partial_rules": len(coverage.partially_evaluated_rules),
                "unevaluated_rules": len(coverage.unevaluated_rules),
                "missing_clauses": len(coverage.potentially_missing_clauses),
                "not_applicable_rules": len(coverage.not_applicable_rules),
            },
        )

        total_ms = (time.perf_counter() - start_perf) * 1000
        review.summary = compute_review_summary(
            clauses=review.clauses,
            findings=review.findings,
            coverage=coverage,
            conflicts=conflicts,
            total_duration_ms=total_ms,
        )
        review.completed_at = _utc_now()
        has_incomplete = any(f.finding_status == FindingStatus.INCOMPLETE for f in deduped)
        final_status = (
            ReviewStatus.PARTIAL
            if has_incomplete
            or coverage.unevaluated_rules
            or coverage.partially_evaluated_rules
            or review.processing_errors
            else ReviewStatus.COMPLETED
        )
        _persist("COMPLETED" if final_status == ReviewStatus.COMPLETED else "PARTIAL", final_status)
        return review

    except LLMServiceError as err:
        safe_msg = f"[{err.code.value}] {err.message}"
        logger.warning("Review %s stopped at %s on LLM error: %s", review_id, current_stage, safe_msg)
        trace.finalize_open_events(
            status=ExecutionStatus.FAILED,
            error_message=safe_msg,
        )
        review.processing_errors.append(safe_msg)
        review.failed_stage = current_stage

        verified_det_count = 0
        if extraction is not None and not review.findings:
            fb_evt = trace.start_event(
                "graceful_degradation_fallback",
                tool_name="reconciliation_service",
                execution_source=ExecutionSource.FALLBACK,
                safe_input_summary={
                    "failed_stage": current_stage,
                    "error_code": err.code.value,
                    "preserved_obligations": sum(len(c.obligations) for c in extraction.clauses),
                    "preserved_numeric_evals": len(partial_artifacts.numeric_evaluations),
                },
            )
            fb_findings, fb_rows, verified_det_count = _build_deterministic_fallback_findings(
                playbook=playbook,
                extraction=extraction,
                partial_artifacts=partial_artifacts,
                clauses=review.clauses,
                failed_stage=current_stage,
                safe_error=safe_msg,
            )
            review.findings = fb_findings
            review.constraint_reconciliation = fb_rows
            # Never auto-apply edits from incomplete analysis.
            review.proposed_edits = []
            review.edit_conflicts = []
            review.revised_text = review.original_text
            trace.complete_event(
                fb_evt,
                status=ExecutionStatus.SUCCESS,
                safe_output_summary={
                    "verified_deterministic_findings": verified_det_count,
                    "incomplete_findings": sum(
                        1 for f in fb_findings if f.finding_status == FindingStatus.INCOMPLETE
                    ),
                    "total_findings": len(fb_findings),
                },
            )

        coverage = check_policy_coverage(
            playbook,
            findings=review.findings,
            evaluated_constraints_map=partial_artifacts.evaluated_constraints_map,
        )
        review.policy_coverage = coverage
        review.rule_coverage = coverage.items
        review.summary = compute_review_summary(
            clauses=review.clauses,
            findings=review.findings,
            coverage=coverage,
            total_duration_ms=(time.perf_counter() - start_perf) * 1000,
        )
        review.completed_at = _utc_now()
        has_meaningful = verified_det_count > 0 or any(
            f.finding_status != FindingStatus.INCOMPLETE for f in review.findings
        )
        status = ReviewStatus.PARTIAL if has_meaningful else ReviewStatus.FAILED
        _persist(status.value, status)
        return review

    except Exception as exc:
        safe_msg = f"[PIPELINE_ERROR] Unexpected error during contract review ({type(exc).__name__})."
        logger.exception("Unexpected review failure for %s at stage %s", review_id, current_stage)
        trace.finalize_open_events(
            status=ExecutionStatus.FAILED,
            error_message=safe_msg,
        )
        review.processing_errors.append(safe_msg)
        review.failed_stage = current_stage

        verified_det_count = 0
        if extraction is not None and not review.findings:
            fb_findings, fb_rows, verified_det_count = _build_deterministic_fallback_findings(
                playbook=playbook,
                extraction=extraction,
                partial_artifacts=partial_artifacts,
                clauses=review.clauses,
                failed_stage=current_stage,
                safe_error=safe_msg,
            )
            review.findings = fb_findings
            review.constraint_reconciliation = fb_rows
            review.proposed_edits = []
            review.edit_conflicts = []
            review.revised_text = review.original_text

        coverage = check_policy_coverage(
            playbook,
            findings=review.findings,
            evaluated_constraints_map=partial_artifacts.evaluated_constraints_map,
        )
        review.policy_coverage = coverage
        review.rule_coverage = coverage.items
        review.summary = compute_review_summary(
            clauses=review.clauses,
            findings=review.findings,
            coverage=coverage,
            total_duration_ms=(time.perf_counter() - start_perf) * 1000,
        )
        review.completed_at = _utc_now()
        has_meaningful = verified_det_count > 0 or any(
            f.finding_status != FindingStatus.INCOMPLETE for f in review.findings
        )
        status = ReviewStatus.PARTIAL if has_meaningful else ReviewStatus.FAILED
        _persist(status.value, status)
        return review
    finally:
        # Defense-in-depth: guarantee zero RUNNING/PENDING trace events remain.
        if trace.finalize_open_events(
            status=ExecutionStatus.FAILED,
            error_message=f"Execution ended unexpectedly at stage {current_stage}.",
        ):
            review.execution_trace = trace.get_events()
            session_store.save_review(review)
