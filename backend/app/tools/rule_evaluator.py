"""Deterministic numeric and constraint rule evaluator tool.

Always reads thresholds strictly from the server-side active Playbook,
never from LLM-supplied threshold overrides.

Validates semantic obligation-to-constraint compatibility BEFORE numeric or
unit comparison so distinct obligations sharing identical units (e.g. days)
are never confused, and deterministically recovers only when a single verified
compatible candidate exists.
"""

from typing import Any, Dict, List, Optional, Tuple

from app.models.contract import ExtractedObligation
from app.models.playbook import ConstraintOperator, Playbook, PlaybookRule, RuleConstraint
from app.tools.obligation_types import (
    ObligationType,
    normalize_measurement_unit,
    normalize_obligation_type,
    verify_numeric_value_in_quote,
)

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


def resolve_obligation_canonical_type(obligation: ExtractedObligation) -> str:
    """Resolve an obligation's canonical semantic type without hardcoded rule IDs."""
    return normalize_obligation_type(
        obligation.obligation_type,
        comparison_context=obligation.comparison_context,
        action=obligation.action,
        source_quote=obligation.source_quote,
        category=obligation.category,
    ).value


def check_obligation_compatibility(
    obligation: ExtractedObligation,
    rule: PlaybookRule,
    constraint: RuleConstraint,
) -> Dict[str, Any]:
    """Configuration-driven check of whether an obligation semantically matches a constraint.

    Checks obligation canonical type against `constraint.applicable_obligation_types`
    and `constraint.disallowed_obligation_types` — never relies on matching units alone.
    """
    ob_type = resolve_obligation_canonical_type(obligation)
    applicable = [t.strip().upper() for t in constraint.applicable_obligation_types if t and t.strip()]
    disallowed = [t.strip().upper() for t in constraint.disallowed_obligation_types if t and t.strip()]

    if ob_type in disallowed:
        return {
            "compatible": False,
            "obligation_type": ob_type,
            "reason": (
                f"Obligation type '{ob_type}' is explicitly disallowed for constraint "
                f"'{constraint.metric or rule.category}' "
                f"(expected one of: {applicable or 'matching semantic type'})."
            ),
        }

    if applicable:
        if ob_type in applicable:
            return {
                "compatible": True,
                "obligation_type": ob_type,
                "reason": (
                    f"Obligation type '{ob_type}' matches applicable types {applicable}."
                ),
            }
        return {
            "compatible": False,
            "obligation_type": ob_type,
            "reason": (
                f"Obligation type '{ob_type}' is not compatible with constraint "
                f"'{constraint.metric or rule.category}' (applicable types: {applicable})."
            ),
        }

    # Backward-compatible fallback when a custom playbook omits metadata.
    return {
        "compatible": True,
        "obligation_type": ob_type,
        "reason": "Constraint defines no explicit obligation-type allowlist.",
    }


def find_compatible_obligations(
    obligations_by_id: Dict[str, ExtractedObligation],
    rule: PlaybookRule,
    constraint: RuleConstraint,
) -> List[ExtractedObligation]:
    """Return all obligations in server-side state semantically compatible with constraint."""
    matches: List[ExtractedObligation] = []
    for ob in obligations_by_id.values():
        compat = check_obligation_compatibility(ob, rule, constraint)
        if compat["compatible"]:
            matches.append(ob)
    return matches


def _candidates_conflict(candidates: List[ExtractedObligation]) -> bool:
    """Detect conflicting numeric/unit statements across compatible obligations."""
    seen: set[Tuple[str, str]] = set()
    for ob in candidates:
        if _is_numeric(ob.value):
            seen.add((f"{float(ob.value):g}", canonicalize_unit(ob.unit) or ""))
        elif isinstance(ob.value, bool):
            seen.add((str(ob.value), "bool"))
    return len(seen) > 1


def evaluate_single_constraint(
    *,
    obligation: Optional[ExtractedObligation],
    rule: PlaybookRule,
    constraint: RuleConstraint,
    constraint_id: str,
    check_semantic_compatibility: bool = True,
) -> Dict[str, Any]:
    """Compare one extracted obligation against one active playbook constraint."""
    ob_type = resolve_obligation_canonical_type(obligation) if obligation else None
    effective_unit = obligation.unit if obligation else None
    if (
        obligation is not None
        and obligation.evidence_verified
        and _is_numeric(obligation.value)
    ):
        effective_unit = normalize_measurement_unit(
            obligation.unit, obligation.source_quote, obligation.value
        )
    base: Dict[str, Any] = {
        "rule_id": rule.id,
        "constraint_id": constraint_id,
        "category": rule.category,
        "obligation_id": obligation.obligation_id if obligation else None,
        "obligation_type": ob_type,
        "metric": constraint.metric,
        "operator": constraint.operator.value,
        "required_value": constraint.value,
        "required_unit": constraint.unit,
        "actual_value": obligation.value if obligation else None,
        "actual_unit": effective_unit,
        "policy_reference": rule.original_rule_text,
        "source_quote": obligation.source_quote if obligation else None,
        "mapping_corrected": False,
        "applicable_obligation_types": list(constraint.applicable_obligation_types),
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

    # Semantic compatibility gate BEFORE numeric/unit comparison.
    if check_semantic_compatibility:
        compat = check_obligation_compatibility(obligation, rule, constraint)
        if not compat["compatible"]:
            return {
                **base,
                "comparison_result": "OBLIGATION_MISMATCH",
                "mismatch_reason": compat["reason"],
                "rejected_obligation_id": obligation.obligation_id,
                "rejected_obligation_type": compat["obligation_type"],
                "explanation": (
                    f"Rejected incompatible obligation mapping: {obligation.obligation_id} "
                    f"({compat['obligation_type']}) cannot evaluate {constraint_id}. "
                    f"{compat['reason']}"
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

    # Independent verification of extracted numeric value against source_quote when provided.
    if obligation.source_quote and _is_numeric(obligation.value):
        qcheck = verify_numeric_value_in_quote(
            obligation.value, effective_unit, obligation.source_quote
        )
        if qcheck["conflict"]:
            return {
                **base,
                "comparison_result": "CONFLICT",
                "explanation": (
                    f"Numerical quote verification detected conflict: "
                    f"{qcheck['conflict_detail'] or qcheck['reason']}"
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

    units_ok, unit_reason = _units_compatible(effective_unit, constraint.unit)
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


def _evaluate_with_recovery(
    *,
    obligation: Optional[ExtractedObligation],
    requested_ob_id: Optional[str],
    rule: PlaybookRule,
    constraint: RuleConstraint,
    constraint_id: str,
    obligations_by_id: Dict[str, ExtractedObligation],
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Validate mapping, reject incompatible selections, and recover safely when unambiguous.

    Returns: (final_result, rejected_mapping_audit_or_None)
    """
    primary = evaluate_single_constraint(
        obligation=obligation,
        rule=rule,
        constraint=constraint,
        constraint_id=constraint_id,
    )

    # Detect conflicting sibling obligations of the exact same canonical type across separate sections (e.g. Section 2 vs Section 8).
    if primary.get("comparison_result") in ("PASS", "FAIL") and obligation is not None:
        if constraint.applicable_obligation_types:
            compat_siblings = find_compatible_obligations(obligations_by_id, rule, constraint)
            distinct_clauses = {s.clause_id for s in compat_siblings}
            if len(distinct_clauses) > 1 and _candidates_conflict(compat_siblings):
                sibling_details = [
                    {
                        "obligation_id": s.obligation_id,
                        "clause_id": s.clause_id,
                        "value": s.value,
                        "unit": s.unit,
                        "source_quote": s.source_quote,
                    }
                    for s in compat_siblings
                ]
                primary["comparison_result"] = "CONFLICT"
                primary["requires_review"] = True
                primary["conflicting_obligation_ids"] = [s.obligation_id for s in compat_siblings]
                primary["conflicting_candidates"] = sibling_details
                primary["explanation"] = (
                    f"Conflicting {resolve_obligation_canonical_type(obligation)} values found "
                    f"across separate contract sections ({[s.obligation_id for s in compat_siblings]}). "
                    "Ambiguity preserved for human review."
                )
        return primary, None

    if primary.get("comparison_result") != "OBLIGATION_MISMATCH":
        return primary, None

    # Rejected incompatible mapping — preserve full audit record!
    candidates = find_compatible_obligations(obligations_by_id, rule, constraint)
    verified_candidates = [c for c in candidates if c.evidence_verified]
    rejected_record: Dict[str, Any] = {
        "rule_id": rule.id,
        "constraint_id": constraint_id,
        "rejected_obligation_id": requested_ob_id,
        "rejected_obligation_type": primary.get("rejected_obligation_type"),
        "rejected_value": obligation.value if obligation else None,
        "rejected_unit": obligation.unit if obligation else None,
        "mismatch_reason": primary.get("mismatch_reason"),
        "candidate_obligation_ids": [c.obligation_id for c in candidates],
        "verified_candidate_ids": [c.obligation_id for c in verified_candidates],
    }

    # Case 1: Exactly ONE compatible candidate with verified evidence -> safe deterministic recovery.
    if len(verified_candidates) == 1 and not (len(candidates) > 1 and _candidates_conflict(candidates)):
        chosen = verified_candidates[0]
        recovered = evaluate_single_constraint(
            obligation=chosen,
            rule=rule,
            constraint=constraint,
            constraint_id=constraint_id,
        )
        recovered["mapping_corrected"] = True
        recovered["original_requested_obligation_id"] = requested_ob_id
        recovered["rejected_mapping"] = rejected_record
        recovered["recovery_method"] = "SINGLE_COMPATIBLE_CANDIDATE"
        recovered["correction_note"] = (
            f"Backend rejected incompatible obligation '{requested_ob_id}' "
            f"({rejected_record['rejected_obligation_type']}) and deterministically "
            f"recovered compatible verified obligation '{chosen.obligation_id}' "
            f"({recovered.get('obligation_type')})."
        )
        rejected_record["recovered"] = True
        rejected_record["recovered_obligation_id"] = chosen.obligation_id
        return recovered, rejected_record

    # Case 2: Multiple compatible candidates -> NO unsafe automatic recovery!
    if len(candidates) > 1:
        conflict = _candidates_conflict(candidates)
        primary["candidate_obligation_ids"] = [c.obligation_id for c in candidates]
        primary["ambiguity_status"] = (
            "MULTIPLE_CONFLICTING_CANDIDATES" if conflict else "MULTIPLE_COMPATIBLE_CANDIDATES"
        )
        primary["rejected_mapping"] = rejected_record
        primary["explanation"] = (
            f"Rejected incompatible obligation '{requested_ob_id}' for {constraint_id}. "
            f"Found {len(candidates)} compatible candidate obligations "
            f"({[c.obligation_id for c in candidates]})"
            f"{' with conflicting values' if conflict else ''}; "
            "automatic recovery skipped to avoid unsafe selection."
        )
        rejected_record["recovered"] = False
        return primary, rejected_record

    # Case 3: Exactly 1 compatible candidate, but evidence NOT verified -> do not auto-accept silently.
    if len(candidates) == 1:
        only = candidates[0]
        primary["candidate_obligation_ids"] = [only.obligation_id]
        primary["ambiguity_status"] = "UNVERIFIED_CANDIDATE"
        primary["rejected_mapping"] = rejected_record
        primary["explanation"] = (
            f"Rejected incompatible obligation '{requested_ob_id}' for {constraint_id}. "
            f"Candidate '{only.obligation_id}' matches semantically but lacks verified source "
            "evidence; manual review required."
        )
        rejected_record["recovered"] = False
        return primary, rejected_record

    # Case 4: Zero compatible candidates -> preserve uncertainty, never guess.
    primary["candidate_obligation_ids"] = []
    primary["ambiguity_status"] = "NO_COMPATIBLE_CANDIDATE"
    primary["rejected_mapping"] = rejected_record
    rejected_record["recovered"] = False
    return primary, rejected_record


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
    rejected_mappings: List[Dict[str, Any]] = []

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
        # When caller omits constraint_id on a multi-constraint rule, check whether
        # the supplied obligation matches at least one constraint on that rule.
        any_constraint_compat = False
        if not requested_cid and obligation is not None and len(rule.constraints) > 1:
            any_constraint_compat = any(
                check_obligation_compatibility(obligation, rule, c)["compatible"]
                for c in rule.constraints
            )

        for idx, constraint in enumerate(rule.constraints):
            cid = f"{rule.id}_C{idx + 1}"
            if requested_cid and str(requested_cid).upper() != cid.upper():
                continue
            matched_any = True

            # On a multi-constraint call with omitted constraint_id, if the passed
            # obligation legitimately matches a sibling constraint (e.g., R003_C1 notice),
            # evaluate other constraints (e.g., R003_C2 penalty) against their own candidate
            # or report MISSING_VALUE instead of raising a false OBLIGATION_MISMATCH.
            if (
                any_constraint_compat
                and obligation is not None
                and not check_obligation_compatibility(obligation, rule, constraint)["compatible"]
            ):
                sibling_cands = find_compatible_obligations(obligations_by_id, rule, constraint)
                verified_sibling = [c for c in sibling_cands if c.evidence_verified]
                if len(verified_sibling) == 1:
                    res = evaluate_single_constraint(
                        obligation=verified_sibling[0],
                        rule=rule,
                        constraint=constraint,
                        constraint_id=cid,
                    )
                    res["mapping_corrected"] = False
                    results.append(res)
                else:
                    res = evaluate_single_constraint(
                        obligation=None,
                        rule=rule,
                        constraint=constraint,
                        constraint_id=cid,
                    )
                    results.append(res)
                continue

            res, rej = _evaluate_with_recovery(
                obligation=obligation,
                requested_ob_id=ob_id if isinstance(ob_id, str) else None,
                rule=rule,
                constraint=constraint,
                constraint_id=cid,
                obligations_by_id=obligations_by_id,
            )
            results.append(res)
            if rej is not None:
                rejected_mappings.append(rej)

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
    corrected_count = 0
    for item in results:
        key = item["comparison_result"]
        summary_counts[key] = summary_counts.get(key, 0) + 1
        if item.get("mapping_corrected"):
            corrected_count += 1

    return {
        "evaluated_count": len(results),
        "corrected_count": corrected_count,
        "summary_counts": summary_counts,
        "rejected_mappings": rejected_mappings,
        "results": results,
    }
