"""Deterministic unit tests for parser, lookup, evaluator, evidence, coverage, and uncertainty."""

from copy import deepcopy
from io import BytesIO

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from pypdf import PdfWriter
import pytest

from app.config import get_settings
from app.main import create_app
from app.models.contract import ExtractedObligation
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    Severity,
)
from app.services.playbook_service import load_default_playbook
from app.tools.document_parser import (
    DocumentParseError,
    parse_text_document,
    parse_uploaded_file,
)
from app.tools.evidence_validator import verify_source_quote
from app.tools.playbook_lookup import lookup_playbook_rules
from app.tools.policy_coverage import check_policy_coverage
from app.tools.rule_evaluator import evaluate_numeric_constraints
from app.tools.uncertainty_engine import apply_uncertainty_gates


def _default_playbook():
    return load_default_playbook(get_settings().default_playbook_path)


def test_text_parsing_and_numbered_section_variants() -> None:
    text = (
        "MASTER SUPPLY AGREEMENT\n\n"
        "Between Acme Corp (Buyer) and Beta Logistics Ltd (Supplier).\n\n"
        "Section 1. Term and Renewal\n"
        "Initial fee is $100.00 per month with 2.5% adjustment on 12.30.2026.\n\n"
        "4.1 Payment Obligations\n"
        "Buyer pays within forty-five (45) days.\n\n"
        "ARTICLE V - Liability\n"
        "Supplier liability shall not exceed 6 months of fees paid.\n"
    )
    result = parse_text_document(text)
    assert result.title == "MASTER SUPPLY AGREEMENT"
    assert result.character_count == len(text)
    section_nums = [s.section_number for s in result.parsed_sections if s.section_number]
    assert section_nums == ["Section 1", "4.1", "ARTICLE V"]
    # Currency, decimals, and dates must NOT be split into false sections.
    assert len(section_nums) == 3
    # Verify exact offsets slice back to original_text.
    for sec in result.parsed_sections:
        assert result.extracted_text[sec.start_offset : sec.end_offset] == sec.original_text


def test_empty_contract_and_unsupported_upload_rejected() -> None:
    with pytest.raises(DocumentParseError) as exc_empty:
        parse_text_document("   \n\t  ")
    assert exc_empty.value.code == "EMPTY_CONTRACT"

    with pytest.raises(DocumentParseError) as exc_ext:
        parse_uploaded_file("contract.exe", b"binary")
    assert exc_ext.value.code == "UNSUPPORTED_FORMAT"
    assert exc_ext.value.status_code == 415

    client = TestClient(create_app())
    resp = client.post(
        "/api/documents/upload",
        files={"file": ("malware.bin", b"1234", "application/octet-stream")},
    )
    assert resp.status_code == 415


def test_pdf_ocr_required_and_docx_table_parsing() -> None:
    # Blank PDF (no text) must raise OCR_REQUIRED.
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    pdf_buf = BytesIO()
    writer.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    with pytest.raises(DocumentParseError) as exc_ocr:
        parse_uploaded_file("scanned.pdf", pdf_bytes)
    assert exc_ocr.value.code == "OCR_REQUIRED"

    # DOCX with paragraph and table content.
    doc = DocxDocument()
    doc.add_paragraph("SERVICE CONTRACT")
    doc.add_paragraph("1. Fees. Payment due in 30 days.")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Term"
    table.rows[0].cells[1].text = "12 months"
    buf = BytesIO()
    doc.save(buf)

    parsed = parse_uploaded_file("agreement.docx", buf.getvalue())
    assert parsed.source_type.value == "docx"
    assert "Term | 12 months" in parsed.extracted_text
    assert any("table" in w.lower() for w in parsed.extraction_warnings)


def test_playbook_lookup_and_disabled_policy_handling() -> None:
    pb = deepcopy(_default_playbook())
    pb.rules[1].enabled = False  # Disable R002

    res = lookup_playbook_rules(pb, rule_ids=["R001", "R002"])
    assert res["status"] == "MATCHED"
    assert res["matched_rule_ids"] == ["R001"]
    assert res["disabled_rule_ids"] == ["R002"]

    none_res = lookup_playbook_rules(pb, categories=["force majeure"])
    assert none_res["status"] == "NO_RULE"
    assert none_res["matched_count"] == 0


def test_numeric_evaluator_thresholds_boundaries_units_and_missing() -> None:
    pb = _default_playbook()
    obligations = {
        "O_MIN_FAIL": ExtractedObligation(
            obligation_id="O_MIN_FAIL",
            clause_id="C1",
            category="Payment Terms",
            action="Pay invoices",
            value=15,
            unit="days",
            evidence_verified=True,
        ),
        "O_MIN_EXACT": ExtractedObligation(
            obligation_id="O_MIN_EXACT",
            clause_id="C1",
            category="Payment Terms",
            action="Pay invoices",
            value=30,
            unit="days",
            evidence_verified=True,
        ),
        "O_MAX_PASS": ExtractedObligation(
            obligation_id="O_MAX_PASS",
            clause_id="C2",
            category="Limitation of Liability",
            action="Cap liability",
            value=3,
            unit="months",
            evidence_verified=True,
        ),
        "O_MAX_EXACT": ExtractedObligation(
            obligation_id="O_MAX_EXACT",
            clause_id="C2",
            category="Limitation of Liability",
            action="Cap liability",
            value=12,
            unit="months",
            evidence_verified=True,
        ),
        "O_MAX_FAIL": ExtractedObligation(
            obligation_id="O_MAX_FAIL",
            clause_id="C2",
            category="Limitation of Liability",
            action="Cap liability",
            value=24,
            unit="months",
            evidence_verified=True,
        ),
        "O_BAD_UNIT": ExtractedObligation(
            obligation_id="O_BAD_UNIT",
            clause_id="C1",
            category="Payment Terms",
            action="Pay invoices",
            value=30,
            unit="business_days",
            evidence_verified=True,
        ),
        "O_MISSING": ExtractedObligation(
            obligation_id="O_MISSING",
            clause_id="C1",
            category="Termination for Convenience",
            action="Terminate on notice",
            value=None,
            unit=None,
            evidence_verified=True,
        ),
        "O_CONFLICT": ExtractedObligation(
            obligation_id="O_CONFLICT",
            clause_id="C1",
            category="Payment Terms",
            action="Pay invoices",
            value=30,
            unit="days",
            evidence_verified=True,
            numeric_conflict=True,
            numeric_conflict_detail="States 'thirty (15) days'.",
        ),
    }

    batch = evaluate_numeric_constraints(
        pb,
        obligations,
        [
            {"obligation_id": "O_MIN_FAIL", "rule_id": "R006"},
            {"obligation_id": "O_MIN_EXACT", "rule_id": "R006"},
            {"obligation_id": "O_MAX_PASS", "rule_id": "R001"},
            {"obligation_id": "O_MAX_EXACT", "rule_id": "R001"},
            {"obligation_id": "O_MAX_FAIL", "rule_id": "R001"},
            {"obligation_id": "O_BAD_UNIT", "rule_id": "R006"},
            {"obligation_id": "O_MISSING", "rule_id": "R002"},
            {"obligation_id": "O_CONFLICT", "rule_id": "R006"},
        ],
    )
    by_ob = {r["obligation_id"]: r["comparison_result"] for r in batch["results"]}
    assert by_ob["O_MIN_FAIL"] == "FAIL"
    assert by_ob["O_MIN_EXACT"] == "PASS"  # Exact boundary
    assert by_ob["O_MAX_PASS"] == "PASS"  # 3 <= 12
    assert by_ob["O_MAX_EXACT"] == "PASS"  # Exact boundary 12 <= 12
    assert by_ob["O_MAX_FAIL"] == "FAIL"  # 24 > 12
    assert by_ob["O_BAD_UNIT"] == "INCOMPATIBLE_UNIT"  # No silent business/calendar conversion
    assert by_ob["O_MISSING"] == "MISSING_VALUE"
    assert by_ob["O_CONFLICT"] == "CONFLICT"

    bad_cid = evaluate_numeric_constraints(
        pb,
        obligations,
        [{"obligation_id": "O_MIN_FAIL", "rule_id": "R006", "constraint_id": "C002"}],
    )
    assert bad_cid["results"][0]["comparison_result"] == "NO_CONSTRAINT"
    assert bad_cid["results"][0]["available_constraint_ids"] == ["R006_C1"]


def test_modified_playbook_threshold_changes_evaluation() -> None:
    pb = deepcopy(_default_playbook())
    ob = {
        "O1": ExtractedObligation(
            obligation_id="O1",
            clause_id="C1",
            category="Payment Terms",
            action="Pay invoices",
            value=45,
            unit="days",
            evidence_verified=True,
        )
    }
    res_30 = evaluate_numeric_constraints(pb, ob, [{"obligation_id": "O1", "rule_id": "R006"}])
    assert res_30["results"][0]["comparison_result"] == "PASS"

    # Tighten threshold to Net 60 dynamically.
    r006 = next(r for r in pb.rules if r.id == "R006")
    r006.constraints[0].value = 60
    res_60 = evaluate_numeric_constraints(pb, ob, [{"obligation_id": "O1", "rule_id": "R006"}])
    assert res_60["results"][0]["comparison_result"] == "FAIL"


def test_source_quote_verification_and_fabrication_rejection() -> None:
    doc = "1. Payment. Client shall settle invoices within forty-five (45) days of receipt."
    good = verify_source_quote(doc, "settle invoices within forty-five (45) days")
    assert good["verified"] is True
    assert doc[good["source_start"] : good["source_end"]] == "settle invoices within forty-five (45) days"

    fake = verify_source_quote(doc, "Client shall pay within 90 days of invoice approval.")
    assert fake["verified"] is False
    assert fake["source_start"] is None
    assert fake["source_end"] is None


def test_policy_coverage_conditional_and_missing_clauses() -> None:
    pb = _default_playbook()
    findings = [
        Finding(
            id="F001",
            rule_id="R001",
            constraint_id="R001_C1",
            category="Limitation of Liability",
            title="Liability cap within limit",
            explanation="Meets maximum.",
            severity=Severity.INFORMATIONAL,
            finding_status=FindingStatus.COMPLIANT,
            confidence_level=ConfidenceLevel.HIGH,
            evidence_verified=True,
        ),
        Finding(
            id="F002",
            rule_id="R005",
            constraint_id="R005_C1",
            category="Indemnification",
            title="Indemnification clause absent",
            explanation="Missing required mutual indemnification clause.",
            severity=Severity.HIGH,
            finding_status=FindingStatus.MISSING_CLAUSE,
            confidence_level=ConfidenceLevel.MEDIUM,
        ),
    ]
    report = check_policy_coverage(
        pb,
        findings=findings,
        not_applicable_rule_ids={"R003"},  # Contract has no auto-renewal -> NOT_APPLICABLE
    )
    assert "R001" in report.evaluated_rules
    assert "R005" in report.potentially_missing_clauses
    assert "R003" in report.not_applicable_rules
    assert "R002" in report.unevaluated_rules


def test_uncertainty_gates_contradiction_and_escalation() -> None:
    pb = _default_playbook()
    r006 = next(r for r in pb.rules if r.id == "R006")
    finding = Finding(
        id="F1",
        rule_id="R006",
        constraint_id="R006_C1",
        category="Payment Terms",
        title="Conflicting payment clause",
        explanation="Says thirty (15) days.",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
        evidence_verified=True,
        suggested_replacement="Client shall pay within 30 days.",
    )
    gated = apply_uncertainty_gates(
        finding,
        rule=r006,
        has_numeric_conflict=True,
        contradicts_deterministic=True,
    )
    assert gated.confidence_level == ConfidenceLevel.LOW
    assert gated.finding_reliable is False
    assert gated.suggested_action_permitted is False
    assert gated.human_approval_mandatory is True
