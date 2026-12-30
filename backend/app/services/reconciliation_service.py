"""Policy reconciliation & deterministic coverage recovery engine.

Guarantees every enabled playbook rule and constraint receives an explicit disposition
independent of primary Gemini output completeness:
- Rejects false `NOT_APPLICABLE` claims whenever contract evidence or numeric evaluations exist.
- Matches omitted rules against verified extracted obligations and original contract sections.
- Preserves numerical PASS independently from party-scope / exclusion semantic uncertainty.
- Creates transparent INCOMPLETE records when evaluation fails (never fabricates compliance).
"""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.models.contract import (
    ContractClause,
    ContractExtraction,
    ExtractedClause,
    ExtractedObligation,
)
from app.models.finding import (
    ConfidenceLevel,
    ConstraintEvaluationState,
    Finding,
    FindingStatus,
    Severity,
    ValidationCheckResult,
)
from app.models.playbook import ConstraintOperator, Playbook, PlaybookRule, RuleConstraint
from app.tools.rule_evaluator import (
    canonicalize_unit,
    check_obligation_compatibility,
    evaluate_single_constraint,
)

_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "under", "from", "must", "shall",
    "should", "not", "all", "any", "are", "was", "were", "has", "have", "been",
    "may", "can", "will", "its", "their", "other", "more", "than", "least", "most",
    "term", "terms", "agreement", "contract", "clause", "section", "policy", "rule",
    "applicable", "where", "unless", "party", "parties", "need", "needs", "requires",
    "required", "anything", "longer", "shorter", "exceed", "remains", "include",
    "includes", "before", "without", "automatically", "mutually", "only", "both",
    "each", "either", "within", "such", "into", "upon",
}


def _keywords(text: str) -> Set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z]{3,}", text.lower())
        if tok not in _STOPWORDS
    }


def _rule_keywords(rule: PlaybookRule, constraint: Optional[RuleConstraint] = None) -> Set[str]:
    parts = [rule.category]
    if constraint and constraint.metric:
        parts.append(constraint.metric.replace("_", " "))
    if constraint and constraint.description:
        parts.append(constraint.description)
    if not constraint:
        for c in rule.constraints:
            if c.metric:
                parts.append(c.metric.replace("_", " "))
    tokens = _keywords(" ".join(parts))
    # Also include distinct non-stopword nouns from rule text (avoiding generic verbs).
    tokens |= {
        t
        for t in _keywords(rule.original_rule_text)
        if t in {
            "liability", "cap", "fees", "termination", "convenience", "notice",
            "renewal", "penalty", "cancellable", "data", "ownership", "property",
            "indemnification", "indemnify", "mutual", "payment", "net", "invoice",
            "governing", "law", "jurisdiction", "courts", "confidentiality",
        }
    }
    return tokens


def find_candidate_evidence_for_rule(
    *,
    rule: PlaybookRule,
    constraint: Optional[RuleConstraint],
    extraction: Optional[ContractExtraction],
    clauses: Optional[List[ContractClause]] = None,
) -> Tuple[Optional[ExtractedObligation], Optional[ExtractedClause], Optional[ContractClause], List[str]]:
    """Generically locate relevant obligations/clauses for a rule (no hardcoded names/IDs)."""
    rk = _rule_keywords(rule, constraint)
    if not rk:
        return None, None, None, []

    best_ob: Optional[ExtractedObligation] = None
    best_ob_score = 0
    best_ext_clause: Optional[ExtractedClause] = None
    notes: List[str] = []

    req_unit = canonicalize_unit(constraint.unit) if constraint else None
    is_numeric_constraint = bool(
        constraint
        and constraint.operator in {ConstraintOperator.GTE, ConstraintOperator.LTE, ConstraintOperator.EQ}
    )

    if extraction is not None:
        for ec in extraction.clauses:
            ec_tokens = _keywords(f"{ec.heading} {ec.category}")
            for ob in ec.obligations:
                # Never pick an obligation explicitly disallowed for this constraint!
                if constraint is not None:
                    compat = check_obligation_compatibility(ob, rule, constraint)
                    if not compat["compatible"] and constraint.applicable_obligation_types:
                        continue
                ob_tokens = _keywords(
                    f"{ob.category} {ob.obligation_type} {ob.comparison_context or ''} {ob.action}"
                )
                overlap = rk & (ob_tokens | ec_tokens)
                score = len(overlap) * 2
                # Strong boost for exact canonical obligation_type compatibility
                if constraint is not None and constraint.applicable_obligation_types:
                    score += 8
                # Strong boost for direct obligation_type/comparison_context match
                direct_overlap = rk & _keywords(f"{ob.obligation_type} {ob.comparison_context or ''}")
                score += len(direct_overlap) * 3
                # Strong boost when numeric operator matches numeric value & compatible unit
                if is_numeric_constraint and isinstance(ob.value, (int, float)) and not isinstance(ob.value, bool):
                    score += 2
                    if req_unit and canonicalize_unit(ob.unit) == req_unit:
                        score += 4
                # Avoid matching unrelated general clause headers only when zero obligation overlap
                if not (constraint and constraint.applicable_obligation_types) and not (rk & ob_tokens) and len(overlap) < 2:
                    continue
                if score > best_ob_score:
                    best_ob_score = score
                    best_ob = ob
                    best_ext_clause = ec

        if best_ext_clause is None:
            best_ec_score = 0
            for ec in extraction.clauses:
                ec_tokens = _keywords(f"{ec.heading} {ec.category} {ec.original_text}")
                overlap = rk & ec_tokens
                if len(overlap) > best_ec_score and (
                    (rk & _keywords(f"{ec.heading} {ec.category}")) or len(overlap) >= 2
                ):
                    best_ec_score = len(overlap)
                    best_ext_clause = ec

    best_doc_clause: Optional[ContractClause] = None
    if clauses:
        if best_ext_clause is not None:
            best_doc_clause = next((c for c in clauses if c.id == best_ext_clause.clause_id), None)
        if best_doc_clause is None:
            best_c_score = 0
            for c in clauses:
                c_tokens = _keywords(f"{c.title} {c.original_text}")
                heading_hit = bool(rk & _keywords(c.title))
                overlap_count = len(rk & c_tokens)
                if (heading_hit or overlap_count >= 2) and overlap_count > best_c_score:
                    best_c_score = overlap_count
                    best_doc_clause = c

    # Capture companion exclusions/exceptions inside the matched clause.
    if best_ext_clause is not None:
        for ob in best_ext_clause.obligations:
            if ob is best_ob:
                continue
            ot = f"{ob.obligation_type} {ob.action}".lower()
            if any(w in ot for w in ("exclusion", "exclude", "exception", "disclaimer", "indirect", "consequential")):
                notes.append(
                    f"Related clause also contains an exclusion/exception obligation: '{ob.action}'."
                )
        if best_ob and best_ob.exceptions:
            notes.append(f"Obligation lists exception(s): {', '.join(best_ob.exceptions)}.")

    return best_ob, best_ext_clause, best_doc_clause, notes


def _infer_party_scope_note(
    obligation: Optional[ExtractedObligation],
    rule: PlaybookRule,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Inspect whether party scope is clear, unilateral, or unspecified by the policy."""
    rule_text_lower = rule.original_rule_text.lower()
    mentions_mutual = any(tok in rule_text_lower for tok in ("mutual", "both parties", "each party"))
    mentions_specific_party = any(
        tok in rule_text_lower for tok in ("customer", "vendor", "supplier", "buyer", "zycus")
    )

    if obligation is None:
        return True, None, "No extracted obligation linked to determine affected party."

    subject = (obligation.subject_party or "").strip() or None
    beneficiary = (obligation.beneficiary_party or "").strip() or None

    if subject and any(w in subject.lower() for w in ("both", "each", "mutual")):
        return False, "Mutual (both parties)", "Obligation applies mutually to both parties."

    if not mentions_specific_party and not mentions_mutual and subject:
        return (
            True,
            subject,
            (
                f"Playbook rule {rule.id} does not specify whose obligation is governed, "
                f"while the extracted clause applies specifically to '{subject}'."
            ),
        )

    if mentions_mutual and subject:
        return (
            True,
            subject,
            f"Playbook rule {rule.id} expects mutual scope, while obligation applies to '{subject}'.",
        )

    return False, subject or beneficiary, None


def _map_numeric_to_state(comp_result: Optional[str]) -> str:
    mapping = {
        "PASS": ConstraintEvaluationState.PASS.value,
        "FAIL": ConstraintEvaluationState.FAIL.value,
        "CONFLICT": ConstraintEvaluationState.AMBIGUOUS.value,
        "MISSING_VALUE": ConstraintEvaluationState.MISSING_REQUIRED_INFORMATION.value,
        "INCOMPATIBLE_UNIT": ConstraintEvaluationState.AMBIGUOUS.value,
        "INCOMPATIBLE_SCOPE": ConstraintEvaluationState.AMBIGUOUS.value,
        "OBLIGATION_MISMATCH": ConstraintEvaluationState.AMBIGUOUS.value,
        "SEMANTIC_REVIEW_REQUIRED": ConstraintEvaluationState.AMBIGUOUS.value,
    }
    return mapping.get(comp_result or "", ConstraintEvaluationState.INCOMPLETE.value)


def sanitize_not_applicable_rules(
    *,
    playbook: Playbook,
    claimed_na_ids: Set[str],
    numeric_evaluations: List[Dict[str, Any]],
    extraction: Optional[ContractExtraction],
    clauses: Optional[List[ContractClause]] = None,
) -> Tuple[Set[str], List[str]]:
    """Reject false NOT_APPLICABLE claims whenever evidence or evaluations exist.

    Returns: (validated_na_ids, rejected_na_ids)
    """
    validated: Set[str] = set()
    rejected: List[str] = []
    rules_by_id = {r.id.upper(): r for r in playbook.rules if r.enabled}
    eval_rule_ids = {
        (ev.get("rule_id") or "").upper()
        for ev in numeric_evaluations
        if ev.get("comparison_result") not in ("NO_RULE", "NO_CONSTRAINT", None)
    }

    for raw_rid in sorted({x.upper() for x in claimed_na_ids if x}):
        rule = rules_by_id.get(raw_rid)
        if rule is None:
            continue
        # If deterministic numeric evaluation ran -> NEVER not-applicable!
        if raw_rid in eval_rule_ids:
            rejected.append(rule.id)
            continue
        # If matching extracted obligation or section heading exists -> NEVER not-applicable!
        ob, ec, doc_c, _ = find_candidate_evidence_for_rule(
            rule=rule,
            constraint=None,
            extraction=extraction,
            clauses=clauses,
        )
        if ob is not None or ec is not None or doc_c is not None:
            rejected.append(rule.id)
            continue
        validated.add(raw_rid)

    return validated, rejected


def find_omitted_policies(
    *,
    playbook: Playbook,
    findings: List[Finding],
    validated_na_ids: Set[str],
) -> List[PlaybookRule]:
    """Return enabled playbook rules missing findings for at least one constraint."""
    covered: Dict[str, Set[str]] = {}
    for f in findings:
        if f.rule_id and not f.is_advisory:
            rid = f.rule_id.upper()
            cid = (f.constraint_id or f"{rid}_C1").upper()
            covered.setdefault(rid, set()).add(cid)

    omitted: List[PlaybookRule] = []
    for rule in playbook.rules:
        if not rule.enabled:
            continue
        rid = rule.id.upper()
        if rid in validated_na_ids:
            continue
        all_cids = {f"{rule.id}_C{idx + 1}".upper() for idx in range(len(rule.constraints))}
        if not all_cids.issubset(covered.get(rid, set())):
            omitted.append(rule)
    return omitted


def reconcile_policy_outcomes(
    *,
    playbook: Playbook,
    extraction: Optional[ContractExtraction],
    findings: List[Finding],
    numeric_evaluations: List[Dict[str, Any]],
    not_applicable_rule_ids: Set[str],
    clauses: Optional[List[ContractClause]] = None,
    processing_failed: bool = False,
) -> Tuple[List[Finding], List[Dict[str, Any]]]:
    """Ensure every active playbook constraint has an explicit, truthful disposition."""
    na_ids, _rejected_na = sanitize_not_applicable_rules(
        playbook=playbook,
        claimed_na_ids=not_applicable_rule_ids,
        numeric_evaluations=numeric_evaluations,
        extraction=extraction,
        clauses=clauses,
    )

    obs_by_id: Dict[str, ExtractedObligation] = {}
    clauses_by_id: Dict[str, ExtractedClause] = {}
    if extraction is not None:
        for clause in extraction.clauses:
            clauses_by_id[clause.clause_id] = clause
            for ob in clause.obligations:
                obs_by_id[ob.obligation_id] = ob

    findings_by_constraint: Dict[Tuple[str, str], List[Finding]] = {}
    for f in findings:
        if f.rule_id and not f.is_advisory:
            cid = (f.constraint_id or f"{f.rule_id.upper()}_C1").upper()
            findings_by_constraint.setdefault((f.rule_id.upper(), cid), []).append(f)

    evals_by_constraint: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for ev in numeric_evaluations:
        rid = (ev.get("rule_id") or "").upper()
        cid = (ev.get("constraint_id") or "").upper()
        if rid and cid and ev.get("comparison_result") not in ("NO_RULE", "NO_CONSTRAINT"):
            bucket = evals_by_constraint.setdefault((rid, cid), [])
            # Prefer resolved/recovered evaluations ahead of unresolved mismatches.
            if ev.get("comparison_result") in ("PASS", "FAIL", "CONFLICT") or ev.get("mapping_corrected"):
                bucket.insert(0, ev)
            else:
                bucket.append(ev)

    reconciled_findings: List[Finding] = list(findings)
    reconciliation_rows: List[Dict[str, Any]] = []
    next_idx = len(reconciled_findings) + 1
    rules_by_id: Dict[str, PlaybookRule] = {r.id.upper(): r for r in playbook.rules}

    # Annotate existing findings & enforce party-scope/exclusion check even on explicit PASS!
    for f in reconciled_findings:
        if f.is_advisory or f.finding_status == FindingStatus.OUTSIDE_PLAYBOOK:
            f.semantic_outcome = "ADVISORY_OBSERVATION"
            continue
        ob = obs_by_id.get(f.obligation_id or "")
        rule = rules_by_id.get((f.rule_id or "").upper())
        if ob and not f.affected_party:
            f.affected_party = ob.subject_party or ob.beneficiary_party
        if f.numeric_evaluation and not f.numeric_outcome:
            f.numeric_outcome = _map_numeric_to_state(f.numeric_evaluation.get("comparison_result"))
        if not f.semantic_outcome:
            status_map = {
                FindingStatus.COMPLIANT: ConstraintEvaluationState.PASS.value,
                FindingStatus.DEVIATION: ConstraintEvaluationState.FAIL.value,
                FindingStatus.HUMAN_REVIEW: ConstraintEvaluationState.AMBIGUOUS.value,
                FindingStatus.MISSING_CLAUSE: ConstraintEvaluationState.MISSING_REQUIRED_INFORMATION.value,
                FindingStatus.INCOMPLETE: ConstraintEvaluationState.INCOMPLETE.value,
            }
            f.semantic_outcome = status_map.get(f.finding_status, ConstraintEvaluationState.AMBIGUOUS.value)

        if f.finding_status == FindingStatus.COMPLIANT and rule is not None:
            if ob is None:
                ob, _ec, _dc, _notes = find_candidate_evidence_for_rule(
                    rule=rule,
                    constraint=rule.constraints[0] if rule.constraints else None,
                    extraction=extraction,
                    clauses=clauses,
                )
            if ob is not None:
                unresolved_party, affected_party, party_note = _infer_party_scope_note(ob, rule)
                if unresolved_party and party_note:
                    f.affected_party = affected_party or f.affected_party
                    f.semantic_outcome = ConstraintEvaluationState.AMBIGUOUS.value
                    f.finding_status = FindingStatus.HUMAN_REVIEW
                    if party_note not in f.confidence_reasons:
                        f.confidence_reasons.append(party_note)
                    if party_note not in f.unresolved_questions:
                        f.unresolved_questions.append(party_note)
                    if party_note not in f.human_review_reasons:
                        f.human_review_reasons.append(party_note)
                    f.validation_results.append(
                        ValidationCheckResult(
                            check_name="party_scope_validation",
                            passed=False,
                            message=party_note,
                        )
                    )

    # Ensure every active rule & constraint has an explicit outcome.
    for rule in playbook.rules:
        if not rule.enabled:
            continue
        rid = rule.id.upper()

        for c_idx, constraint in enumerate(rule.constraints):
            cid = f"{rule.id}_C{c_idx + 1}"
            key = (rid, cid.upper())
            matched_findings = findings_by_constraint.get(key, [])
            matched_evals = evals_by_constraint.get(key, [])

            if rid in na_ids and not matched_findings:
                reconciliation_rows.append(
                    {
                        "rule_id": rule.id,
                        "constraint_id": cid,
                        "category": rule.category,
                        "evaluation_state": ConstraintEvaluationState.NOT_APPLICABLE.value,
                        "numeric_outcome": None,
                        "semantic_outcome": ConstraintEvaluationState.NOT_APPLICABLE.value,
                        "conclusion_source": "BACKEND_RECONCILED_DETERMINISTIC",
                        "finding_ids": [],
                        "note": "Conditional rule confirmed not applicable (no matching evidence in contract).",
                    }
                )
                continue

            if matched_findings:
                num_out = next((f.numeric_outcome for f in matched_findings if f.numeric_outcome), None)
                sem_out = matched_findings[0].semantic_outcome
                reconciliation_rows.append(
                    {
                        "rule_id": rule.id,
                        "constraint_id": cid,
                        "category": rule.category,
                        "evaluation_state": sem_out or num_out or ConstraintEvaluationState.AMBIGUOUS.value,
                        "numeric_outcome": num_out,
                        "semantic_outcome": sem_out,
                        "conclusion_source": matched_findings[0].conclusion_source,
                        "finding_ids": [f.id for f in matched_findings],
                        "note": "Reconciled with semantic/recovered finding.",
                    }
                )
                continue

            # No semantic finding exists — search existing verified extraction & run deterministic check!
            cand_ob, cand_ec, cand_dc, companion_notes = find_candidate_evidence_for_rule(
                rule=rule,
                constraint=constraint,
                extraction=extraction,
                clauses=clauses,
            )

            ev = matched_evals[0] if matched_evals else None
            if (
                ev is None
                and cand_ob is not None
                and constraint.operator in {ConstraintOperator.GTE, ConstraintOperator.LTE, ConstraintOperator.EQ, ConstraintOperator.REQUIRED}
                and not processing_failed
            ):
                ev = evaluate_single_constraint(
                    obligation=cand_ob,
                    rule=rule,
                    constraint=constraint,
                    constraint_id=cid,
                )
                numeric_evaluations.append(ev)

            if ev is not None:
                comp = ev.get("comparison_result")
                num_state = _map_numeric_to_state(comp)
                ob = obs_by_id.get(ev.get("obligation_id") or "") or cand_ob
                ec = clauses_by_id.get(ob.clause_id) if ob else cand_ec
                unresolved_party, affected_party, party_note = _infer_party_scope_note(ob, rule)

                if comp == "PASS":
                    if unresolved_party or companion_notes or not (ob and ob.evidence_verified):
                        f_status = FindingStatus.HUMAN_REVIEW
                        sem_state = ConstraintEvaluationState.AMBIGUOUS.value
                        sev = Severity.LOW if unresolved_party else Severity.MEDIUM
                        source = "BACKEND_RECONCILED_REVIEW"
                        title = f"{rule.category}: Numeric Check Passed — Scope Requires Review"
                        extra = " ".join([n for n in [party_note, *companion_notes] if n])
                        explanation = (
                            f"Deterministic tool confirmed literal numeric compliance ({ev.get('explanation')}). "
                            f"{extra or 'Verify party scope, exceptions, and commercial context.'}"
                        )
                    else:
                        f_status = FindingStatus.COMPLIANT
                        sem_state = ConstraintEvaluationState.PASS.value
                        sev = Severity.INFORMATIONAL
                        source = "BACKEND_RECONCILED_DETERMINISTIC"
                        title = f"{rule.category}: Requirement Satisfied (Backend Reconciled)"
                        explanation = (
                            f"Deterministic tool verified: {ev.get('explanation')} "
                            "Reconciled by backend from verified extracted evidence."
                        )
                elif comp == "FAIL":
                    f_status = FindingStatus.DEVIATION
                    sem_state = ConstraintEvaluationState.FAIL.value
                    sev = Severity.HIGH
                    source = "BACKEND_RECONCILED_DETERMINISTIC"
                    title = f"{rule.category}: Policy Deviation (Backend Reconciled)"
                    explanation = (
                        f"Deterministic tool identified a policy deviation: {ev.get('explanation')} "
                        "Reconciled by backend from verified extracted evidence."
                    )
                else:
                    f_status = FindingStatus.HUMAN_REVIEW
                    sem_state = num_state
                    sev = Severity.MEDIUM
                    source = "BACKEND_RECONCILED_REVIEW"
                    title = f"{rule.category}: Unresolved Constraint Requires Human Review"
                    explanation = ev.get("explanation") or "Deterministic check requires human interpretation."

                val_checks = [
                    ValidationCheckResult(
                        check_name="policy_reconciliation",
                        passed=(comp in ("PASS", "FAIL") and not unresolved_party),
                        message=f"Reconciled by backend from deterministic evaluation ({comp}); source={source}.",
                    )
                ]
                if unresolved_party and party_note:
                    val_checks.append(
                        ValidationCheckResult(
                            check_name="party_scope_validation",
                            passed=False,
                            message=party_note,
                        )
                    )

                new_finding = Finding(
                    id=f"F{next_idx:03d}",
                    clause_id=(ec.clause_id if ec else (cand_dc.id if cand_dc else (ob.clause_id if ob else None))),
                    section_number=(ec.section_number if ec else (cand_dc.section_number if cand_dc else None)),
                    rule_id=rule.id,
                    constraint_id=cid,
                    obligation_id=ob.obligation_id if ob else None,
                    category=rule.category,
                    title=title,
                    original_text=(ec.original_text if ec else (cand_dc.original_text if cand_dc else None)),
                    source_quote=ob.source_quote if ob else None,
                    evidence_start=ob.source_start if ob else None,
                    evidence_end=ob.source_end if ob else None,
                    evidence_verified=bool(ob.evidence_verified) if ob else False,
                    extracted_values={
                        "value": ev.get("actual_value"),
                        "unit": ev.get("actual_unit"),
                    }
                    if ev.get("actual_value") is not None
                    else {},
                    expected_values={
                        "value": ev.get("required_value"),
                        "unit": ev.get("required_unit"),
                        "operator": ev.get("operator"),
                    },
                    numeric_evaluation=ev,
                    numeric_outcome=num_state,
                    semantic_outcome=sem_state,
                    affected_party=affected_party,
                    conclusion_source=source,
                    explanation=explanation,
                    severity=sev,
                    finding_status=f_status,
                    confidence_level=ConfidenceLevel.UNDETERMINED,
                    confidence_reasons=[n for n in [party_note, *companion_notes] if n],
                    unresolved_questions=[n for n in [party_note, *companion_notes] if n],
                    validation_results=val_checks,
                )
                next_idx += 1
                reconciled_findings.append(new_finding)
                reconciliation_rows.append(
                    {
                        "rule_id": rule.id,
                        "constraint_id": cid,
                        "category": rule.category,
                        "evaluation_state": sem_state,
                        "numeric_outcome": num_state,
                        "semantic_outcome": sem_state,
                        "conclusion_source": source,
                        "finding_ids": [new_finding.id],
                        "note": party_note or "Backend-reconciled from verified extraction & deterministic evaluation.",
                    }
                )
                continue

            # Step F: Recovery could not complete — create transparent INCOMPLETE record!
            has_evidence = bool(cand_ob or cand_ec or cand_dc)
            state = ConstraintEvaluationState.INCOMPLETE.value
            inc_finding = Finding(
                id=f"F{next_idx:03d}",
                clause_id=(cand_ec.clause_id if cand_ec else (cand_dc.id if cand_dc else None)),
                section_number=(cand_ec.section_number if cand_ec else (cand_dc.section_number if cand_dc else None)),
                rule_id=rule.id,
                constraint_id=cid,
                obligation_id=cand_ob.obligation_id if cand_ob else None,
                category=rule.category,
                title=f"{rule.category}: Incomplete Evaluation — Manual Review Required",
                original_text=(cand_ec.original_text if cand_ec else (cand_dc.original_text if cand_dc else None)),
                source_quote=cand_ob.source_quote if cand_ob else None,
                evidence_start=cand_ob.source_start if cand_ob else None,
                evidence_end=cand_ob.source_end if cand_ob else None,
                evidence_verified=bool(cand_ob.evidence_verified) if cand_ob else None,
                numeric_outcome=None,
                semantic_outcome=state,
                conclusion_source="COVERAGE_RECOVERY_INCOMPLETE",
                explanation=(
                    f"Active policy {rule.id} ({cid}) did not receive a completed evaluation "
                    f"{'despite potentially relevant contract text' if has_evidence else 'and no applicable obligation was verified'}. "
                    "Do not treat this rule as compliant; manual reviewer assessment is required."
                ),
                severity=Severity.MEDIUM,
                finding_status=FindingStatus.INCOMPLETE,
                confidence_level=ConfidenceLevel.UNDETERMINED,
                confidence_reasons=["Targeted recovery could not produce a verified evaluation."],
                unresolved_questions=[f"Manually review contract against playbook rule {rule.id}: {rule.original_rule_text}"],
                validation_results=[
                    ValidationCheckResult(
                        check_name="coverage_recovery",
                        passed=False,
                        message="Evaluation remained incomplete after deterministic and targeted recovery checks.",
                    )
                ],
            )
            next_idx += 1
            reconciled_findings.append(inc_finding)
            reconciliation_rows.append(
                {
                    "rule_id": rule.id,
                    "constraint_id": cid,
                    "category": rule.category,
                    "evaluation_state": state,
                    "numeric_outcome": None,
                    "semantic_outcome": state,
                    "conclusion_source": "COVERAGE_RECOVERY_INCOMPLETE",
                    "finding_ids": [inc_finding.id],
                    "note": "Incomplete evaluation recorded transparently for human review.",
                }
            )

    return reconciled_findings, reconciliation_rows
