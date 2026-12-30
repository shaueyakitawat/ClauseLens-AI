"""Deterministic numeric and constraint rule evaluator tool.

Always reads thresholds strictly from the server-side active Playbook,
never from LLM-supplied threshold overrides.
"""

from typing import Any, Dict, List, Optional, Tuple

from app.models.contract import ExtractedObligation
from app.models.playbook import ConstraintOperator, Playbook, PlaybookRule, RuleConstraint

# Canonical singular/plural aliases ONLY — NO cross-unit or business/calendar conversions.
_UNIT_CANONICAL: Dict[str, str] = {
    "hour": "hours",
    "hours": "hours",
    "day": "days",
    "days": "days",
    "calendar_day": "calendar_days",
    "calendar_days": "calendar_days",
    "calendar day": "calendar_days",
    "calendar days": "calendar_days",
    "business_day": "business_days",
    "business_days": "business_days",
    "business day": "business_days",
    "business days": "business_days",
    "week": "weeks",
    "weeks": "weeks",
    "month": "months",
    "months": "months",
    "year": "years",
    "years": "years",
    "percent": "percent",
    "%": "percent",
    "usd": "usd",
    "eur": "eur",
    "gbp": "gbp",
    "inr": "inr",
    "count": "count",
    "item": "count",
    "items": "count",
}


def canonicalize_unit(unit: Optional[str]) -> Optional[str]:
    if unit is None:
        return None
    norm = unit.strip().lower()
    if not norm:
        return None
    return _UNIT_CANONICAL.get(norm, norm)


def _units_compatible(actual_unit: Optional[str], required_unit: Optional[str]) -> Tuple[bool, str]:
    a = canonicalize_unit(actual_unit)
    r = canonicalize_unit(required_unit)
    if r is None:
        return True, "No required unit specified."
    if a is None:
        return False, f"Extracted value is missing a unit (expected '{r}')."
    if a == r:
        return True, "Exact unit match."
    # Explicitly disallow silent business_days vs calendar_days/days conversions.
    day_family = {"days", "calendar_days", "business_days"}
    if a in day_family and r in day_family:
        return (
            False,
            f"Incompatible day qualifiers: extracted '{a}' vs. required '{r}' "
            "(no silent conversion permitted).",
        )
    return (
        False,
        f"Incompatible units: extracted '{a}' vs. required '{r}'.",
    )


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def evaluate_single_constraint(
    *,
    obligation: Optional[ExtractedObligation],
    rule: PlaybookRule,
    constraint: RuleConstraint,
    constraint_id: str,
) -> Dict[str, Any]:
    """Compare one extracted obligation against one active playbook constraint."""
    base: Dict[str, Any] = {
        "rule_id": rule.id,
        "constraint_id": constraint_id,
        "category": rule.category,
        "obligation_id": obligation.obligation_id if obligation else None,
        "metric": constraint.metric,
        "operator": constraint.operator.value,
        "required_value": constraint.value,
        "required_unit": constraint.unit,
        "actual_value": obligation.value if obligation else None,
        "actual_unit": obligation.unit if obligation else None,
        "policy_reference": rule.original_rule_text,
    }

    if not rule.enabled:
        return {
            **base,
            "comparison_result": "RULE_DISABLED",
            "explanation": f"Rule {rule.id} is disabled in the active playbook.",
            "requires_review": False,
        }

    if constraint.operator == ConstraintOperator.SEMANTIC:
        return {
            **base,
            "comparison_result": "SEMANTIC_REVIEW_REQUIRED",
            "explanation": (
                f"Constraint {constraint_id} ({rule.category}) requires semantic "
                "legal review rather than deterministic numeric comparison."
            ),
            "requires_review": True,
        }

    if obligation is None:
        return {
            **base,
            "comparison_result": "MISSING_VALUE",
            "explanation": (
                f"No extracted obligation was provided to evaluate {constraint_id}."
            ),
            "requires_review": True,
        }

    if obligation.numeric_conflict:
        return {
            **base,
            "comparison_result": "CONFLICT",
            "explanation": (
                f"Conflicting numerical statement in contract: "
                f"{obligation.numeric_conflict_detail or 'words and digits disagree'}."
            ),
            "requires_review": True,
        }

    if constraint.operator == ConstraintOperator.REQUIRED:
        if obligation.value is None:
            return {
                **base,
                "comparison_result": "MISSING_VALUE",
                "explanation": (
                    f"Required condition '{constraint.metric or constraint.description}' "
                    "is not explicitly stated in the extracted obligation."
                ),
                "requires_review": True,
            }
        if isinstance(obligation.value, bool):
            passed = obligation.value == bool(constraint.value)
            return {
                **base,
                "comparison_result": "PASS" if passed else "FAIL",
                "explanation": (
                    f"Required condition '{constraint.metric}' is "
                    f"{'satisfied' if passed else 'not satisfied'}."
                ),
                "requires_review": (not passed) or rule.escalation_policy.escalate_on_uncertainty,
            }
        return {
            **base,
            "comparison_result": "SEMANTIC_REVIEW_REQUIRED",
            "explanation": (
                f"Required condition '{constraint.metric}' contains non-boolean "
                "text requiring semantic verification."
            ),
            "requires_review": True,
        }

    # Numeric operators: gte, lte, eq
    actual = obligation.value
    required = constraint.value

    if actual is None:
        return {
            **base,
            "comparison_result": "MISSING_VALUE",
            "explanation": (
                f"Contract obligation does not specify a numeric value for "
                f"'{constraint.metric or rule.category}'."
            ),
            "requires_review": True,
        }

    if not _is_numeric(actual) or not _is_numeric(required):
        return {
            **base,
            "comparison_result": "INCOMPATIBLE_SCOPE",
            "explanation": (
                f"Cannot deterministically compare actual value {actual!r} "
                f"with required value {required!r} using operator '{constraint.operator.value}'."
            ),
            "requires_review": True,
        }

    units_ok, unit_reason = _units_compatible(obligation.unit, constraint.unit)
    if not units_ok:
        return {
            **base,
            "comparison_result": "INCOMPATIBLE_UNIT",
            "explanation": unit_reason,
            "requires_review": True,
        }

    actual_num = float(actual)
    required_num = float(required)

    if constraint.operator == ConstraintOperator.GTE:
        passed = actual_num >= required_num
        op_phrase = "at least"
    elif constraint.operator == ConstraintOperator.LTE:
        passed = actual_num <= required_num
        op_phrase = "at most"
    else:  # EQ
        passed = actual_num == required_num
        op_phrase = "equal to"

    unit_suffix = f" {canonicalize_unit(constraint.unit)}" if constraint.unit else ""
    explanation = (
        f"Extracted value {actual:g}{unit_suffix} is "
        f"{'compliant with' if passed else 'a deviation from'} "
        f"policy requirement of {op_phrase} {required:g}{unit_suffix} "
        f"({rule.id} / {constraint_id})."
    )
    requires_review = (not passed and rule.escalation_policy.escalate_on_deviation) or (
        not obligation.evidence_verified
    )

    return {
        **base,
        "comparison_result": "PASS" if passed else "FAIL",
        "explanation": explanation,
        "requires_review": requires_review,
    }


def evaluate_numeric_constraints(
    playbook: Playbook,
    obligations_by_id: Dict[str, ExtractedObligation],
    pairs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Batch-evaluate obligation/rule/constraint pairs against the bound playbook.

    Each pair dict accepts:
    - `obligation_id`: str (optional)
    - `rule_id`: str (required)
    - `constraint_id`: str (optional; defaults to all constraints of rule_id)
    """
    rules_by_id = {r.id.upper(): r for r in playbook.rules}
    results: List[Dict[str, Any]] = []

    for pair in pairs:
        if not isinstance(pair, dict):
            continue
        raw_rule_id = str(pair.get("rule_id") or "").strip().upper()
        rule = rules_by_id.get(raw_rule_id)
        if rule is None:
            results.append(
                {
                    "rule_id": raw_rule_id or None,
                    "constraint_id": pair.get("constraint_id"),
                    "obligation_id": pair.get("obligation_id"),
                    "comparison_result": "NO_RULE",
                    "explanation": f"Rule '{raw_rule_id}' does not exist in the active playbook.",
                    "requires_review": True,
                }
            )
            continue

        ob_id = pair.get("obligation_id")
        obligation = obligations_by_id.get(ob_id) if isinstance(ob_id, str) else None
        requested_cid = pair.get("constraint_id")

        matched_any = False
        for idx, constraint in enumerate(rule.constraints):
            cid = f"{rule.id}_C{idx + 1}"
            if requested_cid and str(requested_cid).upper() != cid.upper():
                continue
            matched_any = True
            results.append(
                evaluate_single_constraint(
                    obligation=obligation,
                    rule=rule,
                    constraint=constraint,
                    constraint_id=cid,
                )
            )

        if requested_cid and not matched_any:
            valid_cids = [f"{rule.id}_C{idx + 1}" for idx in range(len(rule.constraints))]
            results.append(
                {
                    "rule_id": rule.id,
                    "constraint_id": requested_cid,
                    "obligation_id": ob_id,
                    "comparison_result": "NO_CONSTRAINT",
                    "available_constraint_ids": valid_cids,
                    "explanation": (
                        f"Constraint '{requested_cid}' not found on rule {rule.id}. "
                        f"Valid constraint IDs: {valid_cids} (or omit constraint_id to check all)."
                    ),
                    "requires_review": True,
                }
            )

    summary_counts: Dict[str, int] = {}
    for item in results:
        key = item["comparison_result"]
        summary_counts[key] = summary_counts.get(key, 0) + 1

    return {
        "evaluated_count": len(results),
        "summary_counts": summary_counts,
        "results": results,
    }
