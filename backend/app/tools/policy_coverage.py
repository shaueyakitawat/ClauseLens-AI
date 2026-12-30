"""Policy coverage accounting tool separating evaluation coverage from business resolution."""

from typing import Any, Dict, List, Optional, Set

from app.models.finding import Finding, FindingStatus, HumanDecision
from app.models.playbook import Playbook
from app.models.review import PolicyCoverageReport, RuleCoverageItem


def _compute_business_resolution(
    rule_findings: List[Finding],
    coverage_state: str,
) -> str:
    if coverage_state == "NOT_APPLICABLE":
        return "NOT_APPLICABLE"
    if not rule_findings:
        return "UNRESOLVED"
    if any(f.human_decision == HumanDecision.ESCALATED for f in rule_findings):
        return "ESCALATED"
    if all(
        f.finding_status == FindingStatus.COMPLIANT
        or f.post_edit_resolved
        for f in rule_findings
    ):
        return "RESOLVED"
    return "UNRESOLVED"


def check_policy_coverage(
    playbook: Playbook,
    *,
    findings: Optional[List[Finding]] = None,
    evaluated_constraints_map: Optional[Dict[str, List[str]]] = None,
    not_applicable_rule_ids: Optional[Set[str]] = None,
) -> PolicyCoverageReport:
    """Compute exact policy coverage & business resolution across enabled rules."""
    findings = findings or []
    evaluated_constraints_map = evaluated_constraints_map or {}
    not_applicable = {rid.upper() for rid in (not_applicable_rule_ids or set())}

    findings_by_rule: Dict[str, List[Finding]] = {}
    for finding in findings:
        if finding.rule_id and not finding.is_advisory:
            findings_by_rule.setdefault(finding.rule_id.upper(), []).append(finding)

    active_rules = [r for r in playbook.rules if r.enabled]
    items: List[RuleCoverageItem] = []

    evaluated_rules: List[str] = []
    partial_rules: List[str] = []
    unevaluated_rules: List[str] = []
    missing_clauses: List[str] = []
    na_rules: List[str] = []
    unresolved_constraints: List[Dict[str, Any]] = []

    for rule in active_rules:
        rid = rule.id.upper()
        all_cids = [f"{rule.id}_C{idx + 1}" for idx in range(len(rule.constraints))]
        rule_findings = findings_by_rule.get(rid, [])

        ev_cids = set(evaluated_constraints_map.get(rid, []))
        for f in rule_findings:
            if f.constraint_id:
                ev_cids.add(f.constraint_id)
            elif len(all_cids) == 1:
                ev_cids.add(all_cids[0])

        unresolved = [cid for cid in all_cids if cid not in ev_cids]

        dominant_status: Optional[FindingStatus] = None
        if rule_findings:
            statuses = {f.finding_status for f in rule_findings}
            for priority in (
                FindingStatus.DEVIATION,
                FindingStatus.MISSING_CLAUSE,
                FindingStatus.HUMAN_REVIEW,
                FindingStatus.INCOMPLETE,
                FindingStatus.COMPLIANT,
            ):
                if priority in statuses:
                    dominant_status = priority
                    break

        if rid in not_applicable and not rule_findings:
            state = "NOT_APPLICABLE"
            na_rules.append(rule.id)
            unresolved = []
            note = "Conditional rule not applicable to this contract."
            evaluated_flag = True
        elif any(f.finding_status == FindingStatus.INCOMPLETE for f in rule_findings):
            state = "INCOMPLETE"
            partial_rules.append(rule.id)
            note = "Evaluation incomplete — manual review required; never counted as compliant."
            evaluated_flag = False
        elif any(f.finding_status == FindingStatus.MISSING_CLAUSE for f in rule_findings):
            missing_clauses.append(rule.id)
            if not unresolved:
                state = "MISSING_CLAUSE"
                evaluated_rules.append(rule.id)
            else:
                state = "PARTIAL"
                partial_rules.append(rule.id)
            note = "Required clause or condition appears missing from the contract."
            evaluated_flag = True
        elif rule_findings and not unresolved:
            state = "EVALUATED"
            evaluated_rules.append(rule.id)
            note = "All constraints evaluated."
            evaluated_flag = True
        elif rule_findings or ev_cids:
            state = "PARTIAL"
            partial_rules.append(rule.id)
            note = (
                f"Evaluated {len(ev_cids)}/{len(all_cids)} constraints; "
                "some constraints remain unresolved or incomplete."
            )
            evaluated_flag = False
        else:
            state = "UNEVALUATED"
            unevaluated_rules.append(rule.id)
            note = "No findings or constraint evaluations recorded yet."
            evaluated_flag = False

        if state != "NOT_APPLICABLE":
            for cid in unresolved:
                unresolved_constraints.append(
                    {"rule_id": rule.id, "constraint_id": cid, "category": rule.category}
                )

        items.append(
            RuleCoverageItem(
                rule_id=rule.id,
                category=rule.category,
                evaluated=evaluated_flag,
                coverage_state=state,
                business_resolution=_compute_business_resolution(rule_findings, state),
                finding_ids=[f.id for f in rule_findings],
                evaluated_constraints=sorted(ev_cids),
                unresolved_constraints=unresolved,
                status=dominant_status,
                notes=note,
            )
        )

    return PolicyCoverageReport(
        total_active_rules=len(active_rules),
        evaluated_rules=evaluated_rules,
        partially_evaluated_rules=partial_rules,
        unevaluated_rules=unevaluated_rules,
        potentially_missing_clauses=missing_clauses,
        not_applicable_rules=na_rules,
        unresolved_constraints=unresolved_constraints,
        items=items,
    )


def coverage_to_tool_dict(report: PolicyCoverageReport) -> Dict[str, Any]:
    """Serialize PolicyCoverageReport concisely for Gemini tool responses."""
    return {
        "total_active_rules": report.total_active_rules,
        "evaluated_rules": report.evaluated_rules,
        "partially_evaluated_rules": report.partially_evaluated_rules,
        "unevaluated_rules": report.unevaluated_rules,
        "potentially_missing_clauses": report.potentially_missing_clauses,
        "not_applicable_rules": report.not_applicable_rules,
        "unresolved_constraints": report.unresolved_constraints,
    }
