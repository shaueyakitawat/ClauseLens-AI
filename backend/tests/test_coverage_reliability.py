"""Deterministic coverage reconciliation & recovery reliability regression tests.

Covers all 12 scenarios without calling the live Gemini API.
"""

import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

from app.config import Settings, get_settings
from app.models.contract import (
    ContractClause,
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
)
from app.models.finding import (
    ConfidenceLevel,
    DecisionCategory,
    Finding,
    FindingStatus,
    Severity,
)
from app.models.review import ReviewRequest, ReviewStatus
from app.services.llm_service import GeminiService, LLMCallMetadata, LLMErrorCode, LLMServiceError, ToolSessionResult
from app.services.playbook_service import load_default_playbook
from app.services.reconciliation_service import (
    find_candidate_evidence_for_rule,
    find_omitted_policies,
    reconcile_policy_outcomes,
    sanitize_not_applicable_rules,
)
from app.services.review_service import execute_review_pipeline, prepare_review_session
from app.services.session_store import InMemorySessionStore
from app.tools.policy_coverage import check_policy_coverage


def _pb():
    return load_default_playbook(get_settings().default_playbook_path)


REORDERED_CONTRACT = """COMMERCIAL SERVICES CONTRACT

Entered into between Alpha Retail Corp ("Client") and Beta Cloud Pvt Ltd ("Provider").

1. Governing Law. Governed by the laws of Provider's headquarters.
2. Payment Terms. Client pays all invoices within 45 days of receipt.
3. Limitation of Liability. Provider's total liability shall not exceed 6 months of fees paid. In no event shall Provider be liable for indirect or consequential damages.
4. Confidentiality. Both parties maintain confidentiality using reasonable care.
"""


def _reordered_extraction(doc_id: str) -> ContractExtraction:
    return ContractExtraction(
        document_id=doc_id,
        title="Commercial Services Contract",
        parties=[
            ExtractedParty(name="Alpha Retail Corp", role="Client"),
            ExtractedParty(name="Beta Cloud Pvt Ltd", role="Provider"),
        ],
        clauses=[
            ExtractedClause(
                clause_id="C001",
                section_number="1",
                heading="Governing Law",
                category="Governing Law",
                original_text="1. Governing Law. Governed by the laws of Provider's headquarters.",
                start_offset=REORDERED_CONTRACT.index("1. Governing Law."),
                end_offset=REORDERED_CONTRACT.index("\n2. Payment Terms."),
                obligations=[
                    ExtractedObligation(
                        obligation_id="O_LAW",
                        clause_id="C001",
                        category="Governing Law",
                        obligation_type="governing_law",
                        subject_party="Both parties",
                        action="Apply Provider headquarters law",
                        source_quote="Governed by the laws of Provider's headquarters.",
                        source_start=REORDERED_CONTRACT.index("Governed by the laws"),
                        source_end=REORDERED_CONTRACT.index("Governed by the laws") + len("Governed by the laws of Provider's headquarters."),
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C002",
                section_number="2",
                heading="Payment Terms",
                category="Payment Terms",
                original_text="2. Payment Terms. Client pays all invoices within 45 days of receipt.",
                start_offset=REORDERED_CONTRACT.index("2. Payment Terms."),
                end_offset=REORDERED_CONTRACT.index("\n3. Limitation of Liability."),
                obligations=[
                    ExtractedObligation(
                        obligation_id="O_PAY",
                        clause_id="C002",
                        category="Payment Terms",
                        obligation_type="payment_terms",
                        subject_party="Alpha Retail Corp",
                        action="Pay invoices",
                        value=45,
                        unit="days",
                        source_quote="Client pays all invoices within 45 days of receipt.",
                        source_start=REORDERED_CONTRACT.index("Client pays"),
                        source_end=REORDERED_CONTRACT.index("Client pays") + len("Client pays all invoices within 45 days of receipt."),
                        evidence_verified=True,
                    )
                ],
            ),
            ExtractedClause(
                clause_id="C003",
                section_number="3",
                heading="Limitation of Liability",
                category="Limitation of Liability",
                original_text="3. Limitation of Liability. Provider's total liability shall not exceed 6 months of fees paid. In no event shall Provider be liable for indirect or consequential damages.",
                start_offset=REORDERED_CONTRACT.index("3. Limitation of Liability."),
                end_offset=REORDERED_CONTRACT.index("\n4. Confidentiality."),
                obligations=[
                    ExtractedObligation(
                        obligation_id="O_LIAB",
                        clause_id="C003",
                        category="Limitation of Liability",
                        obligation_type="liability_cap",
                        subject_party="Beta Cloud Pvt Ltd",
                        beneficiary_party="Alpha Retail Corp",
                        action="Cap total liability",
                        value=6,
                        unit="months",
                        comparison_context="liability_cap_fees_period",
                        source_quote="Provider's total liability shall not exceed 6 months of fees paid.",
                        source_start=REORDERED_CONTRACT.index("Provider's total liability"),
                        source_end=REORDERED_CONTRACT.index("Provider's total liability") + len("Provider's total liability shall not exceed 6 months of fees paid."),
                        evidence_verified=True,
                    ),
                    ExtractedObligation(
                        obligation_id="O_EXCL",
                        clause_id="C003",
                        category="Limitation of Liability",
                        obligation_type="consequential_damages_exclusion",
                        subject_party="Beta Cloud Pvt Ltd",
                        action="Exclude indirect or consequential damages",
                        source_quote="In no event shall Provider be liable for indirect or consequential damages.",
                        evidence_verified=True,
                    ),
                ],
            ),
        ],
    )


def test_false_not_applicable_rejected_when_evidence_or_eval_exists() -> None:
    pb = _pb()
    ext = _reordered_extraction("doc-1")
    validated, rejected = sanitize_not_applicable_rules(
        playbook=pb,
        claimed_na_ids={"R001", "R003"},  # R001 HAS liability evidence; R003 (auto-renewal) truly absent!
        numeric_evaluations=[{"rule_id": "R001", "constraint_id": "R001_C1", "comparison_result": "PASS"}],
        extraction=ext,
    )
    assert "R001" in rejected
    assert "R001" not in validated
    assert "R003" in validated


def test_gemini_omitting_one_active_policy_recovers_deterministically() -> None:
    pb = _pb()
    ext = _reordered_extraction("doc-1")
    findings, rows = reconcile_policy_outcomes(
        playbook=pb,
        extraction=ext,
        findings=[],
        numeric_evaluations=[
            {"rule_id": "R001", "constraint_id": "R001_C1", "obligation_id": "O_LIAB", "comparison_result": "PASS", "actual_value": 6, "actual_unit": "months", "required_value": 12, "required_unit": "months", "operator": "lte", "explanation": "6 <= 12."}
        ],
        not_applicable_rule_ids={"R001"},  # False NA!
    )
    r001 = next(f for f in findings if f.rule_id == "R001")
    assert r001.numeric_outcome == "PASS"
    assert r001.semantic_outcome == "AMBIGUOUS"
    assert r001.finding_status == FindingStatus.HUMAN_REVIEW
    assert "exclusion/exception" in r001.explanation.lower() or len(r001.unresolved_questions) >= 1
    assert any(r["rule_id"] == "R001" and r["evaluation_state"] != "NOT_APPLICABLE" for r in rows)


def test_gemini_omitting_several_policies_and_returning_no_findings() -> None:
    pb = _pb()
    ext = _reordered_extraction("doc-1")
    # Zero findings & zero numeric evals passed -> engine recovers R001 & R006 deterministically,
    # and marks remaining semantic/absent rules transparently as INCOMPLETE!
    findings, rows = reconcile_policy_outcomes(
        playbook=pb,
        extraction=ext,
        findings=[],
        numeric_evaluations=[],
        not_applicable_rule_ids=set(),
    )
    assert len(rows) == 8  # All 8 constraints across 7 rules accounted for!
    r001 = next(f for f in findings if f.rule_id == "R001")
    r006 = next(f for f in findings if f.rule_id == "R006")
    assert r001.numeric_outcome == "PASS"
    assert r006.numeric_outcome == "PASS"  # 45 days >= 30 days
    incomplete_rules = {f.rule_id for f in findings if f.finding_status == FindingStatus.INCOMPLETE}
    assert "R004" in incomplete_rules
    assert "R005" in incomplete_rules
    assert "R007" in incomplete_rules
    # Never fabricate compliance on incomplete rules!
    cov = check_policy_coverage(pb, findings=findings)
    assert "R004" in cov.partially_evaluated_rules


def test_existing_extraction_recovers_with_reordered_clauses_and_modified_values() -> None:
    pb = deepcopy(_pb())
    r006 = next(r for r in pb.rules if r.id == "R006")
    r006.constraints[0].value = 60  # Modified threshold: 45 < 60 -> FAIL!
    ext = _reordered_extraction("doc-1")
    findings, _ = reconcile_policy_outcomes(
        playbook=pb,
        extraction=ext,
        findings=[],
        numeric_evaluations=[],
        not_applicable_rule_ids={"R003"},
    )
    r006_f = next(f for f in findings if f.rule_id == "R006")
    assert r006_f.section_number == "2"  # Reordered section number preserved!
    assert r006_f.numeric_outcome == "FAIL"
    assert r006_f.finding_status == FindingStatus.DEVIATION


def test_conditional_rule_truly_absent_remains_not_applicable() -> None:
    pb = _pb()
    ext = _reordered_extraction("doc-1")  # No auto-renewal anywhere
    findings, rows = reconcile_policy_outcomes(
        playbook=pb,
        extraction=ext,
        findings=[],
        numeric_evaluations=[],
        not_applicable_rule_ids={"R003"},
    )
    r003_rows = [r for r in rows if r["rule_id"] == "R003"]
    assert all(r["evaluation_state"] == "NOT_APPLICABLE" for r in r003_rows)
    cov = check_policy_coverage(pb, findings=findings, not_applicable_rule_ids={"R003"})
    assert "R003" in cov.not_applicable_rules


def test_contract_lacking_required_clause_tracked_as_missing_clause() -> None:
    pb = _pb()
    missing_f = Finding(
        id="F1",
        rule_id="R005",
        constraint_id="R005_C1",
        category="Indemnification",
        title="Indemnification omitted",
        explanation="No indemnification clause present.",
        severity=Severity.HIGH,
        finding_status=FindingStatus.MISSING_CLAUSE,
        confidence_level=ConfidenceLevel.MEDIUM,
    )
    cov = check_policy_coverage(pb, findings=[missing_f])
    assert "R005" in cov.potentially_missing_clauses
    item = next(i for i in cov.items if i.rule_id == "R005")
    assert item.coverage_state == "MISSING_CLAUSE"


def test_find_omitted_policies_and_duplicate_model_findings_deduped() -> None:
    pb = _pb()
    f1 = Finding(
        id="F1", rule_id="R001", constraint_id="R001_C1", obligation_id="O1",
        category="Limitation of Liability", title="t1", explanation="e",
        evidence_start=10, evidence_end=40, severity=Severity.LOW,
        finding_status=FindingStatus.HUMAN_REVIEW, confidence_level=ConfidenceLevel.MEDIUM,
    )
    omitted = find_omitted_policies(playbook=pb, findings=[f1], validated_na_ids={"R003"})
    omitted_ids = {r.id for r in omitted}
    assert "R001" not in omitted_ids
    assert "R003" not in omitted_ids
    assert "R002" in omitted_ids

    # Verify duplicate model findings collapse cleanly inside pipeline deduplicator
    from app.services.review_service import _deduplicate_findings
    f_dup = f1.model_copy(update={"id": "F2"})
    assert len(_deduplicate_findings([f1, f_dup])) == 1


def test_pipeline_targeted_recovery_succeeds_and_fails_gracefully(monkeypatch) -> None:
    store = InMemorySessionStore()
    settings = Settings(_env_file=None, llm_provider="gemini", llm_api_key="dummy-key", llm_model="gemini-2.5-flash")
    llm = GeminiService(settings)
    ext = _reordered_extraction("doc-rec")

    # Mock primary extraction + tool calling + primary semantic review (returning ZERO findings + false NA on R001)
    import app.services.review_service as rs
    monkeypatch.setattr(rs, "extract_contract_facts", AsyncMock(return_value=(ext, LLMCallMetadata())))
    from app.agents.orchestrator import OrchestrationArtifacts
    monkeypatch.setattr(rs, "run_orchestration_session", AsyncMock(return_value=OrchestrationArtifacts()))
    monkeypatch.setattr(
        rs,
        "generate_semantic_findings",
        AsyncMock(return_value=([], {"R001", "R003"}, LLMCallMetadata())),
    )

    # Case A: Targeted recovery succeeds for R007
    rec_finding = Finding(
        id="REC01",
        clause_id="C001",
        section_number="1",
        rule_id="R007",
        constraint_id="R007_C1",
        obligation_id="O_LAW",
        category="Governing Law and Jurisdiction",
        title="Provider home jurisdiction",
        source_quote="Governed by the laws of Provider's headquarters.",
        evidence_verified=True,
        conclusion_source="GEMINI_TARGETED_RECOVERY",
        explanation="Selects provider home law.",
        severity=Severity.MEDIUM,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    monkeypatch.setattr(
        rs,
        "recover_omitted_policies",
        AsyncMock(return_value=([rec_finding], set(), LLMCallMetadata())),
    )

    req = ReviewRequest(contract_text=REORDERED_CONTRACT)
    rev, doc, pb = prepare_review_session(request=req, session_store=store, settings=settings)
    res_ok = asyncio.run(
        execute_review_pipeline(
            review_id=rev.review_id, document=doc, playbook=pb,
            request=req, session_store=store, llm_service=llm, settings=settings,
        )
    )
    # R001 false NA rejected; R007 recovered; R004/R005 transparently INCOMPLETE -> status PARTIAL!
    assert any(e.step_name == "reject_invalid_not_applicable" for e in res_ok.execution_trace)
    assert any(f.rule_id == "R001" and f.numeric_outcome == "PASS" and f.finding_status == FindingStatus.HUMAN_REVIEW for f in res_ok.findings)
    assert any(f.rule_id == "R007" and f.conclusion_source == "GEMINI_TARGETED_RECOVERY" for f in res_ok.findings)
    assert res_ok.status == ReviewStatus.PARTIAL

    # Case B: Targeted recovery throws LLMServiceError -> transparent INCOMPLETE records created (never silent compliance!)
    monkeypatch.setattr(
        rs,
        "recover_omitted_policies",
        AsyncMock(side_effect=LLMServiceError(LLMErrorCode.TIMEOUT, "Timed out")),
    )
    rev2, doc2, pb2 = prepare_review_session(request=req, session_store=store, settings=settings)
    res_fail = asyncio.run(
        execute_review_pipeline(
            review_id=rev2.review_id, document=doc2, playbook=pb2,
            request=req, session_store=store, llm_service=llm, settings=settings,
        )
    )
    assert res_fail.status == ReviewStatus.PARTIAL
    assert any(f.rule_id == "R007" and f.finding_status == FindingStatus.INCOMPLETE for f in res_fail.findings)
    assert all(f.finding_status != FindingStatus.COMPLIANT for f in res_fail.findings if f.rule_id == "R007")


def test_find_candidate_evidence_matches_reordered_liability_heading() -> None:
    pb = _pb()
    r001 = next(r for r in pb.rules if r.id == "R001")
    ext = _reordered_extraction("doc-x")
    ob, ec, _, notes = find_candidate_evidence_for_rule(
        rule=r001,
        constraint=r001.constraints[0],
        extraction=ext,
    )
    assert ob is not None and ob.obligation_id == "O_LIAB"
    assert ec is not None and ec.section_number == "3"
    assert any("exclusion" in n.lower() for n in notes)
