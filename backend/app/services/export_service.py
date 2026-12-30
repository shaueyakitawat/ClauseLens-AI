"""Document export service supporting valid DOCX, JSON, and Markdown outputs.

Note: Accepted changes are cleanly applied directly into the exported agreement text.
Visual differences in the appendix are NOT Microsoft Word OOXML tracked changes.
"""

from datetime import datetime, timezone
from io import BytesIO
import json
import re
from typing import Tuple

from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor

from app.models.finding import FindingStatus, HumanDecision
from app.models.review import ExportRequest, ReviewResult
from app.services.redline_service import build_proposed_edits, reconstruct_revised_text


def _safe_filename(title: str, review_id: str, ext: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", title.strip()).strip("_").lower()[:40] or "contract"
    return f"{slug}_{review_id}.{ext}"


def _is_draft(review: ReviewResult) -> bool:
    return bool(
        review.status.value != "COMPLETED"
        or review.summary.unresolved_rules > 0
        or review.summary.unresolved_deviations > 0
        or review.summary.incomplete_checks > 0
        or review.summary.mandatory_escalations > review.summary.accepted_suggestions
        or review.summary.conflicting_edits > 0
    )


def export_review_json(review: ReviewResult, request: ExportRequest) -> Tuple[bytes, str, str]:
    """Export sanitized JSON review report (never exposes secrets or local paths)."""
    findings = review.findings
    if request.include_accepted_only:
        findings = [f for f in findings if f.human_decision == HumanDecision.ACCEPTED]

    payload = {
        "review_id": review.review_id,
        "document_id": review.document_id,
        "document_hash": review.document_hash,
        "document_version": review.document_version,
        "title": review.contract_metadata.get("title", "Contract Agreement"),
        "playbook_version": review.playbook_version,
        "status": review.status.value,
        "is_draft": _is_draft(review),
        "disclaimer": (
            "ClauseLens AI evaluation prototype. This report does not constitute legal "
            "advice or complete legal approval."
        ),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "summary": review.summary.model_dump(mode="json"),
        "policy_coverage": review.policy_coverage.model_dump(mode="json")
        if review.policy_coverage
        else None,
        "constraint_reconciliation": review.constraint_reconciliation,
        "findings": [f.model_dump(mode="json") for f in findings],
        "proposed_edits": [e.model_dump(mode="json") for e in review.proposed_edits],
        "edit_conflicts": [c.model_dump(mode="json") for c in review.edit_conflicts],
        "decision_audit_log": [a.model_dump(mode="json") for a in review.decision_audit_log],
        "usage_metadata": review.usage_metadata.model_dump(mode="json")
        if review.usage_metadata
        else None,
    }
    if request.include_trace:
        payload["execution_trace"] = [
            e.model_dump(mode="json") for e in review.execution_trace
        ]

    title = str(review.contract_metadata.get("title") or "contract")
    filename = _safe_filename(title, review.review_id, "json")
    return (
        json.dumps(payload, indent=2).encode("utf-8"),
        "application/json",
        filename,
    )


def export_review_docx(review: ReviewResult, request: ExportRequest) -> Tuple[bytes, str, str]:
    """Generate a valid, re-openable DOCX containing accepted edits + review appendix."""
    title = str(review.contract_metadata.get("title") or "Reviewed Contract Agreement")
    is_draft = _is_draft(review)

    original = review.original_text or ""
    edits, conflicts = build_proposed_edits(review)
    revised_text, _ = reconstruct_revised_text(original, edits)

    doc = DocxDocument()

    # Base typography
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    # Header / Draft Banner
    banner_p = doc.add_paragraph()
    banner_run = banner_p.add_run(
        "DRAFT — PENDING HUMAN / LEGAL REVIEW"
        if is_draft
        else "REVIEWED AGREEMENT (EVALUATION PROTOTYPE — NOT LEGAL ADVICE)"
    )
    banner_run.bold = True
    banner_run.font.size = Pt(9.5)
    banner_run.font.color.rgb = RGBColor(0x9A, 0x34, 0x12) if is_draft else RGBColor(0x1E, 0x40, 0xAF)

    heading = doc.add_heading(title, level=1)
    heading.paragraph_format.space_after = Pt(6)

    meta_p = doc.add_paragraph()
    meta_p.paragraph_format.space_after = Pt(10)
    meta_run = meta_p.add_run(
        f"Review ID: {review.review_id}  |  Playbook v{review.playbook_version}  |  "
        f"Document Version: {review.document_version}  |  "
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
    )
    meta_run.font.size = Pt(8.5)
    meta_run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    note_p = doc.add_paragraph()
    note_p.paragraph_format.space_after = Pt(12)
    note_run = note_p.add_run(
        "Note: Only explicitly accepted, non-overlapping edits are applied to the agreement text below. "
        "This document does not use Microsoft Word OOXML tracked changes and does not constitute legal advice "
        "or complete legal approval."
    )
    note_run.italic = True
    note_run.font.size = Pt(8.5)
    note_run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # Agreement Body (preserves section headings)
    doc.add_heading("Agreement Text (With Accepted Changes Applied)", level=2)
    section_heading_re = re.compile(r"^(?:\d+(?:\.\d+)*\.?|Section\s+\d+|ARTICLE\s+[IVXLCDM\d]+)\s+[A-Z]", re.IGNORECASE)
    for block in revised_text.split("\n\n"):
        cleaned = block.strip()
        if not cleaned:
            continue
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.line_spacing = 1.15
        if section_heading_re.match(cleaned):
            # Bold the heading up to the first period when inline (e.g., "1. Term and Termination.")
            dot_idx = cleaned.find(".", cleaned.find(" "))
            if 0 < dot_idx < 70:
                h_run = p.add_run(cleaned[: dot_idx + 1])
                h_run.bold = True
                p.add_run(cleaned[dot_idx + 1 :])
            else:
                p.add_run(cleaned)
        else:
            p.add_run(cleaned)

    # Separated Review Appendix
    doc.add_page_break()
    doc.add_heading("ClauseLens AI — Review Appendix", level=1)

    cov_p = doc.add_paragraph()
    cov_p.add_run(
        f"Playbook Version: v{review.playbook_version}  |  "
        f"Status: {review.status.value}  |  "
        f"Accepted Changes: {review.summary.accepted_suggestions}  |  "
        f"Rejected: {review.summary.rejected_suggestions}  |  "
        f"Pending/Escalated: {review.summary.human_review_required}  |  "
        f"Conflicts: {len(conflicts)}"
    ).font.size = Pt(9.5)

    def _add_finding_section(section_title: str, items) -> None:
        doc.add_heading(section_title, level=2)
        if not items:
            doc.add_paragraph("None.").paragraph_format.space_after = Pt(6)
            return
        for f in items:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(6)
            header = p.add_run(
                f"{f.id} [{f.rule_id or 'ADVISORY'}] {f.title} "
                f"(Status: {f.finding_status.value}, Severity: {f.severity.value}, "
                f"Confidence: {f.confidence_level.value}, Decision: {f.human_decision.value})\n"
            )
            header.bold = True
            header.font.size = Pt(9.5)
            body = p.add_run(f"Explanation: {f.explanation}\n")
            body.font.size = Pt(9.0)
            if f.human_decision == HumanDecision.ACCEPTED and f.suggested_replacement:
                rep_r = p.add_run(f"Applied Replacement: {f.suggested_replacement}\n")
                rep_r.font.size = Pt(9.0)
                rep_r.font.color.rgb = RGBColor(0x06, 0x5F, 0x46)
            if f.reviewer_notes:
                notes_r = p.add_run(f"Reviewer Notes: {f.reviewer_notes}\n")
                notes_r.font.size = Pt(8.5)
                notes_r.italic = True

    accepted_items = [f for f in review.findings if f.human_decision == HumanDecision.ACCEPTED]
    rejected_items = [f for f in review.findings if f.human_decision == HumanDecision.REJECTED]
    escalated_items = [
        f for f in review.findings
        if f.human_decision == HumanDecision.ESCALATED
        or (f.mandatory_escalation and f.human_decision not in {HumanDecision.ACCEPTED, HumanDecision.REJECTED})
    ]
    outstanding_items = [
        f for f in review.findings
        if not f.is_advisory
        and f.finding_status != FindingStatus.COMPLIANT
        and f.human_decision in {HumanDecision.PENDING, HumanDecision.EDITED}
    ]
    advisory_items = [
        f for f in review.findings
        if f.is_advisory or f.finding_status == FindingStatus.OUTSIDE_PLAYBOOK
    ]

    _add_finding_section("Accepted Changes", accepted_items)
    if not request.include_accepted_only:
        _add_finding_section("Outstanding Human-Review Items", outstanding_items)
        _add_finding_section("Escalated Issues", escalated_items)
        _add_finding_section("Rejected Suggestions (Original Text Preserved)", rejected_items)
        _add_finding_section("Advisory Observations (Outside Playbook)", advisory_items)

    buf = BytesIO()
    doc.save(buf)
    filename = _safe_filename(title, review.review_id, "docx")
    return (
        buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename,
    )


def export_review_markdown(review: ReviewResult, request: ExportRequest) -> Tuple[bytes, str, str]:
    """Export readable Markdown summary report."""
    title = str(review.contract_metadata.get("title") or "Contract Review")
    lines = [
        f"# {title} — ClauseLens AI Review",
        "",
        f"- **Review ID:** `{review.review_id}`",
        f"- **Playbook Version:** `{review.playbook_version}`",
        f"- **Status:** `{review.status.value}`",
        f"- **Draft:** `{'Yes' if _is_draft(review) else 'No'}`",
        "",
        "> Evaluation prototype — does not constitute legal advice or legal approval.",
        "",
        "## Findings",
        "",
    ]
    findings = review.findings
    if request.include_accepted_only:
        findings = [f for f in findings if f.human_decision == HumanDecision.ACCEPTED]
    for f in findings:
        lines.extend(
            [
                f"### {f.id}: {f.title} (`{f.rule_id or 'ADVISORY'}`)",
                f"- **Status:** {f.finding_status.value} | **Severity:** {f.severity.value} | **Confidence:** {f.confidence_level.value} | **Decision:** {f.human_decision.value}",
                f"- **Explanation:** {f.explanation}",
            ]
        )
        if f.suggested_replacement:
            lines.append(f"- **Suggested Replacement:** {f.suggested_replacement}")
        lines.append("")

    filename = _safe_filename(title, review.review_id, "md")
    return "\n".join(lines).encode("utf-8"), "text/markdown", filename


def export_review(review: ReviewResult, request: ExportRequest) -> Tuple[bytes, str, str]:
    """Dispatch review export to DOCX, JSON, or Markdown."""
    if request.format == "docx":
        return export_review_docx(review, request)
    if request.format == "markdown":
        return export_review_markdown(review, request)
    return export_review_json(review, request)
