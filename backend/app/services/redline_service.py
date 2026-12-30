"""Safe immutable-offset redline application, conflict detection & human decision service."""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
import uuid

from app.models.finding import (
    Finding,
    FindingStatus,
    HumanDecision,
    ReplacementValidationStatus,
)
from app.models.playbook import PlaybookRule
from app.models.review import (
    DecisionAction,
    DecisionAuditEvent,
    EditConflict,
    HumanDecisionUpdateRequest,
    ProposedEdit,
    ReviewPreviewResponse,
    ReviewResult,
)
from app.tools.redline_validator import validate_redline
from app.tools.uncertainty_engine import apply_uncertainty_gates


class RedlineConflictError(RuntimeError):
    """Structured HTTP 409 error for overlapping edits, escalations, or stale hashes."""

    def __init__(self, code: str, message: str, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _spans_overlap(a: ProposedEdit, b: ProposedEdit) -> bool:
    """Return True if two anchored source spans genuinely overlap (not merely adjacent)."""
    if a.is_insertion or b.is_insertion:
        return a.original_start == b.original_start
    return a.original_start < b.original_end and b.original_start < a.original_end


def build_proposed_edits(review: ReviewResult) -> Tuple[List[ProposedEdit], List[EditConflict]]:
    """Build structured ProposedEdit entries and detect pairwise overlap conflicts."""
    doc_hash = review.document_hash or ""
    edits: List[ProposedEdit] = []

    for finding in review.findings:
        active_rep = (
            finding.reviewer_edited_replacement
            if finding.human_decision == HumanDecision.EDITED and finding.reviewer_edited_replacement
            else finding.suggested_replacement
        )
        if not active_rep or not active_rep.strip():
            continue

        t_start = finding.target_start
        t_end = finding.target_end
        if t_start is None or t_end is None:
            if finding.redline_validation and finding.redline_validation.target_start is not None:
                t_start = finding.redline_validation.target_start
                t_end = finding.redline_validation.target_end
        if t_start is None or t_end is None:
            # Missing-clause insertion without safe anchored span — cannot auto-apply.
            continue

        orig_span = (
            review.original_text[t_start:t_end]
            if review.original_text is not None and 0 <= t_start <= t_end <= len(review.original_text)
            else (finding.replacement_target or "")
        )
        edit_id = finding.edit_id or f"edit-{finding.id.lower()}"
        finding.edit_id = edit_id
        finding.target_start = t_start
        finding.target_end = t_end

        edits.append(
            ProposedEdit(
                edit_id=edit_id,
                finding_id=finding.id,
                clause_id=finding.clause_id,
                original_start=t_start,
                original_end=t_end,
                original_text=orig_span,
                replacement_text=active_rep.strip(),
                document_hash=doc_hash,
                verification_status=finding.replacement_validation_status,
                decision_status=finding.human_decision,
                is_insertion=(t_start == t_end),
            )
        )

    conflicts: List[EditConflict] = []
    for i in range(len(edits)):
        for j in range(i + 1, len(edits)):
            a, b = edits[i], edits[j]
            # Rejected amendments remain in edits/audit history but do not create active conflicts.
            if (
                a.decision_status == HumanDecision.REJECTED
                or b.decision_status == HumanDecision.REJECTED
            ):
                continue
            if _spans_overlap(a, b):
                cid = f"conf-{a.finding_id.lower()}-{b.finding_id.lower()}"
                a.conflict_ids.append(cid)
                b.conflict_ids.append(cid)
                ov_start = max(a.original_start, b.original_start)
                ov_end = min(a.original_end, b.original_end)
                conflicts.append(
                    EditConflict(
                        conflict_id=cid,
                        edit_ids=[a.edit_id, b.edit_id],
                        finding_ids=[a.finding_id, b.finding_id],
                        clause_id=a.clause_id if a.clause_id == b.clause_id else None,
                        overlap_start=ov_start,
                        overlap_end=max(ov_start, ov_end),
                        reason=(
                            f"Proposed edits for {a.finding_id} and {b.finding_id} overlap "
                            f"at source offsets {ov_start}-{max(ov_start, ov_end)}."
                        ),
                    )
                )

    return edits, conflicts


def reconstruct_revised_text(
    original_text: str,
    edits: List[ProposedEdit],
) -> Tuple[str, List[EditConflict]]:
    """Apply ONLY accepted, non-overlapping edits in descending source offset order.

    Always reconstructs from immutable original_text. Never mutates source text.
    """
    accepted = [e for e in edits if e.decision_status == HumanDecision.ACCEPTED]
    active_conflicts: List[EditConflict] = []
    blocked_ids: set[str] = set()

    for i in range(len(accepted)):
        for j in range(i + 1, len(accepted)):
            a, b = accepted[i], accepted[j]
            if _spans_overlap(a, b):
                blocked_ids.add(a.edit_id)
                blocked_ids.add(b.edit_id)
                active_conflicts.append(
                    EditConflict(
                        conflict_id=f"conf-{a.finding_id.lower()}-{b.finding_id.lower()}",
                        edit_ids=[a.edit_id, b.edit_id],
                        finding_ids=[a.finding_id, b.finding_id],
                        clause_id=a.clause_id if a.clause_id == b.clause_id else None,
                        overlap_start=max(a.original_start, b.original_start),
                        overlap_end=max(
                            max(a.original_start, b.original_start),
                            min(a.original_end, b.original_end),
                        ),
                        reason=(
                            f"Cannot apply both accepted edits ({a.finding_id}, {b.finding_id}) "
                            "because their source spans overlap."
                        ),
                    )
                )

    safe_accepted = [e for e in accepted if e.edit_id not in blocked_ids]
    # Apply strictly in descending offset order so earlier offsets never shift.
    safe_accepted.sort(key=lambda e: (e.original_start, e.original_end), reverse=True)

    revised = original_text
    for edit in safe_accepted:
        if 0 <= edit.original_start <= edit.original_end <= len(revised):
            revised = revised[: edit.original_start] + edit.replacement_text + revised[edit.original_end :]

    return revised, active_conflicts


def apply_human_decision(
    review: ReviewResult,
    finding_id: str,
    payload: HumanDecisionUpdateRequest,
) -> Finding:
    """Apply a human-in-the-loop decision with strict backend enforcement."""
    # Reject stale document version edits.
    if payload.document_hash and review.document_hash and payload.document_hash != review.document_hash:
        raise RedlineConflictError(
            "STALE_DOCUMENT_HASH",
            "Edit targets a stale document hash and cannot be applied.",
            {"expected_hash": review.document_hash, "provided_hash": payload.document_hash},
        )

    finding = next((f for f in review.findings if f.id == finding_id), None)
    if finding is None:
        raise LookupError(f"Finding '{finding_id}' not found in review '{review.review_id}'.")

    action = payload.resolved_action()
    prev_decision = finding.human_decision
    original_text = review.original_text or ""

    rules_by_id: Dict[str, PlaybookRule] = {}
    if review.playbook_snapshot:
        rules_by_id = {r.id.upper(): r for r in review.playbook_snapshot.rules}
    rule = rules_by_id.get((finding.rule_id or "").upper())

    clause = next((c for c in review.clauses if c.id == finding.clause_id), None)
    parties = review.extraction.parties if review.extraction else None

    edit_meta: Dict = {}

    if action == DecisionAction.ACCEPT:
        # Idempotent repeated acceptance.
        if finding.human_decision == HumanDecision.ACCEPTED:
            return finding

        candidate_rep = finding.reviewer_edited_replacement or finding.suggested_replacement
        if not candidate_rep or not candidate_rep.strip():
            raise RedlineConflictError(
                "NO_REPLACEMENT_AVAILABLE",
                f"Finding '{finding_id}' has no replacement language to accept.",
            )

        # Enforce mandatory escalation on backend unless explicitly confirmed with reviewer notes.
        if finding.mandatory_escalation and not payload.confirm_escalation_override:
            raise RedlineConflictError(
                "MANDATORY_ESCALATION_REQUIRED",
                (
                    f"Finding '{finding_id}' requires mandatory human escalation before acceptance. "
                    "Escalate or pass confirm_escalation_override=true with reviewer_notes after approval."
                ),
                {"human_review_reasons": finding.human_review_reasons},
            )
        if finding.mandatory_escalation and payload.confirm_escalation_override:
            if not (payload.reviewer_notes and payload.reviewer_notes.strip()):
                raise RedlineConflictError(
                    "ESCALATION_OVERRIDE_NOTES_REQUIRED",
                    (
                        f"Overriding mandatory escalation on '{finding_id}' requires non-empty "
                        "reviewer_notes explaining the rationale. Prototype overrides do not "
                        "constitute authenticated organizational approval."
                    ),
                    {"finding_id": finding_id, "field": "reviewer_notes"},
                )

        # Validate replacement before accepting.
        val_report = validate_redline(
            finding,
            original_text,
            rule=rule,
            clause_start=clause.start_offset if clause else None,
            clause_end=clause.end_offset if clause else None,
            parties=parties,
            replacement_override=candidate_rep,
        )
        finding.redline_validation = val_report
        finding.replacement_validation_status = val_report.status
        finding.replacement_verified = val_report.status == ReplacementValidationStatus.VERIFIED

        if val_report.status == ReplacementValidationStatus.INVALID:
            raise RedlineConflictError(
                "INVALID_REPLACEMENT",
                f"Replacement for '{finding_id}' failed validation and cannot be accepted.",
                {"remaining_issues": val_report.remaining_issues},
            )

        if val_report.target_start is None or val_report.target_end is None:
            raise RedlineConflictError(
                "UNVERIFIED_SOURCE_TARGET",
                f"Replacement for '{finding_id}' lacks a verified immutable source span.",
            )

        finding.target_start = val_report.target_start
        finding.target_end = val_report.target_end

        # Rebuild current edit list to check overlap against already ACCEPTED edits.
        temp_edits, _ = build_proposed_edits(review)
        candidate_edit = ProposedEdit(
            edit_id=finding.edit_id or f"edit-{finding.id.lower()}",
            finding_id=finding.id,
            clause_id=finding.clause_id,
            original_start=val_report.target_start,
            original_end=val_report.target_end,
            original_text=original_text[val_report.target_start : val_report.target_end],
            replacement_text=candidate_rep.strip(),
            document_hash=review.document_hash or "",
            verification_status=val_report.status,
            decision_status=HumanDecision.ACCEPTED,
            is_insertion=(val_report.target_start == val_report.target_end),
        )
        overlapping_accepted = [
            e for e in temp_edits
            if e.finding_id != finding.id
            and e.decision_status == HumanDecision.ACCEPTED
            and _spans_overlap(candidate_edit, e)
        ]
        if overlapping_accepted:
            raise RedlineConflictError(
                "OVERLAPPING_EDIT_CONFLICT",
                (
                    f"Cannot accept edit for '{finding_id}' because it overlaps with already "
                    f"accepted edit(s): {[e.finding_id for e in overlapping_accepted]}."
                ),
                {
                    "conflicting_finding_ids": [e.finding_id for e in overlapping_accepted],
                    "conflicting_edit_ids": [e.edit_id for e in overlapping_accepted],
                },
            )

        finding.suggested_replacement = candidate_rep.strip()
        finding.human_decision = HumanDecision.ACCEPTED
        # CRITICAL: Accepted suggestion does NOT automatically imply validated resolution!
        finding.post_edit_resolved = (
            val_report.status == ReplacementValidationStatus.VERIFIED
            and val_report.post_edit_numeric_result == "PASS"
        )
        edit_meta = {
            "target_start": finding.target_start,
            "target_end": finding.target_end,
            "validation_status": val_report.status.value,
            "post_edit_resolved": finding.post_edit_resolved,
            "escalation_override": bool(finding.mandatory_escalation and payload.confirm_escalation_override),
        }

    elif action == DecisionAction.REJECT:
        finding.human_decision = HumanDecision.REJECTED
        finding.post_edit_resolved = False
        edit_meta = {"preserved_original_text": True}

    elif action == DecisionAction.EDIT:
        new_text = (payload.resolved_replacement_text() or "").strip()
        if not new_text:
            raise RedlineConflictError(
                "EMPTY_REPLACEMENT_TEXT",
                "EDIT action requires non-empty 'replacement_text'.",
            )
        # Preserve original AI suggestion separately.
        if finding.original_ai_replacement is None and finding.suggested_replacement is not None:
            finding.original_ai_replacement = finding.suggested_replacement

        val_report = validate_redline(
            finding,
            original_text,
            rule=rule,
            clause_start=clause.start_offset if clause else None,
            clause_end=clause.end_offset if clause else None,
            parties=parties,
            replacement_override=new_text,
        )
        finding.reviewer_edited_replacement = new_text
        finding.suggested_replacement = new_text
        finding.redline_validation = val_report
        finding.replacement_validation_status = val_report.status
        finding.replacement_verified = val_report.status == ReplacementValidationStatus.VERIFIED
        if val_report.target_start is not None:
            finding.target_start = val_report.target_start
            finding.target_end = val_report.target_end
        # Keep edited replacement awaiting explicit acceptance; never bypass escalation.
        finding.human_decision = HumanDecision.EDITED
        finding.post_edit_resolved = False
        apply_uncertainty_gates(finding, rule=rule)
        edit_meta = {
            "validation_status": val_report.status.value,
            "remaining_issues": val_report.remaining_issues,
            "awaiting_explicit_acceptance": True,
        }

    elif action == DecisionAction.ESCALATE:
        finding.human_decision = HumanDecision.ESCALATED
        finding.requires_human_review = True
        finding.post_edit_resolved = False
        if payload.reviewer_notes and payload.reviewer_notes not in finding.human_review_reasons:
            finding.human_review_reasons.append(payload.reviewer_notes)
        edit_meta = {"contract_text_altered": False}

    elif action == DecisionAction.RESET:
        finding.human_decision = HumanDecision.PENDING
        finding.post_edit_resolved = False
        if finding.original_ai_replacement is not None:
            finding.suggested_replacement = finding.original_ai_replacement
            finding.reviewer_edited_replacement = None
        edit_meta = {"reset_to_pending": True}

    if payload.reviewer_notes is not None:
        finding.reviewer_notes = payload.reviewer_notes

    # Record audit trail event.
    review.decision_audit_log.append(
        DecisionAuditEvent(
            event_id=f"aud-{uuid.uuid4().hex[:10]}",
            finding_id=finding.id,
            previous_decision=prev_decision,
            new_decision=finding.human_decision,
            action=action,
            timestamp=_utc_now(),
            reviewer_notes=payload.reviewer_notes,
            edit_metadata=edit_meta,
        )
    )

    # Reconstruct revised text from immutable original + accepted non-overlapping edits.
    edits, conflicts = build_proposed_edits(review)
    revised_text, _active_conflicts = reconstruct_revised_text(original_text, edits)
    review.proposed_edits = edits
    review.edit_conflicts = conflicts
    review.revised_text = revised_text
    review.document_version += 1

    return finding


def build_review_preview(review: ReviewResult) -> ReviewPreviewResponse:
    """Build immutable-source vs reconstructed revised preview payload."""
    original = review.original_text or ""
    edits, conflicts = build_proposed_edits(review)
    revised, _ = reconstruct_revised_text(original, edits)
    review.proposed_edits = edits
    review.edit_conflicts = conflicts
    review.revised_text = revised

    accepted = [e for e in edits if e.decision_status == HumanDecision.ACCEPTED]
    rejected = [e for e in edits if e.decision_status == HumanDecision.REJECTED]
    pending = [e for e in edits if e.decision_status in {HumanDecision.PENDING, HumanDecision.EDITED}]
    escalated = [
        f.id
        for f in review.findings
        if f.human_decision == HumanDecision.ESCALATED
        or (f.mandatory_escalation and f.human_decision != HumanDecision.ACCEPTED)
    ]

    is_draft = bool(
        review.status.value != "COMPLETED"
        or review.summary.unresolved_rules > 0
        or review.summary.unresolved_deviations > 0
        or review.summary.incomplete_checks > 0
        or len(escalated) > 0
        or len(conflicts) > 0
    )

    return ReviewPreviewResponse(
        review_id=review.review_id,
        document_id=review.document_id,
        document_hash=review.document_hash,
        document_version=review.document_version,
        is_draft=is_draft,
        original_text=original,
        revised_text=revised,
        accepted_edits=accepted,
        pending_edits=pending,
        rejected_edits=rejected,
        conflicts=conflicts,
        escalated_findings=escalated,
        summary=review.summary,
        generated_at=_utc_now(),
    )
