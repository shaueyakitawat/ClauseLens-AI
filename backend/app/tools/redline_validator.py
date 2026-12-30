"""Independent redline & replacement language validation engine.

Checks:
A. Source target validation (exact span + repeated occurrence disambiguation)
B. Numerical policy validation (re-extract revised values & re-run deterministic constraints)
C. Preservation checks (unrelated numbers, party names, placeholders, new commercial terms)
D. Semantic safeguard classification (VERIFIED / REQUIRES_REVIEW / INVALID / NOT_AVAILABLE)

Deterministic checks do NOT prove complete legal equivalence.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.models.contract import ExtractedObligation, ExtractedParty
from app.models.finding import (
    Finding,
    FindingStatus,
    RedlineValidationReport,
    ReplacementValidationStatus,
    ValidationCheckResult,
)
from app.models.playbook import ConstraintOperator, PlaybookRule, RuleConstraint
from app.tools.evidence_validator import verify_source_quote
from app.tools.obligation_types import (
    ObligationType,
    extract_quantities_from_text,
    normalize_obligation_type,
)
from app.tools.rule_evaluator import (
    canonicalize_unit,
    check_obligation_compatibility,
    evaluate_single_constraint,
)

_VAGUE_ADVICE_PATTERNS = (
    re.compile(r"^\s*consider\s+", re.IGNORECASE),
    re.compile(r"^\s*you\s+should\s+", re.IGNORECASE),
    re.compile(r"^\s*we\s+recommend\s+", re.IGNORECASE),
    re.compile(r"^\s*please\s+review\s+", re.IGNORECASE),
    re.compile(r"^\s*negotiate\s+", re.IGNORECASE),
)

_PLACEHOLDER_PATTERN = re.compile(
    r"(\[(?:tbd|insert|specify|jurisdiction|state|country|amount|days|date|name|placeholder|x+)[^\]]*\]"
    r"|<(?:jurisdiction|insert|tbd|party|amount|date)[^>]*>"
    r"|\bXXX+\b|\bTBD\b|\bTO BE DETERMINED\b)",
    re.IGNORECASE,
)

# Matches numbers paired with units like "30 days", "thirty (30) days", "12 months", "2%".
_NUMERIC_UNIT_PATTERN = re.compile(
    r"(?:(?:[a-z\-]+\s+)?\(?\b(\d+(?:\.\d+)?)\)?)\s*"
    r"(calendar\s+days?|business\s+days?|days?|weeks?|months?|years?|hours?|percent|%)",
    re.IGNORECASE,
)

_WORD_NUMBERS: Dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
    "fifty": 50, "sixty": 60, "ninety": 90,
}

_WORD_ONLY_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(_WORD_NUMBERS.keys(), key=len, reverse=True)) + r")\s+"
    r"(calendar\s+days?|business\s+days?|days?|weeks?|months?|years?|hours?|percent)\b",
    re.IGNORECASE,
)

_COMMERCIAL_TERM_KEYWORDS = (
    "arbitration",
    "liquidated damages",
    "penalty",
    "penalties",
    "late fee",
    "interest rate",
    "exclusivity",
    "exclusive jurisdiction",
    "attorneys' fees",
    "waiver of jury",
    "non-compete",
    "audit right",
    "sla",
    "service credit",
    "auto-renew",
    "sublicense",
    "irrevocable",
)


def extract_numeric_values_from_text(text: str) -> List[Dict[str, Any]]:
    """Extract numeric quantities with canonical units from replacement or target prose."""
    found: List[Dict[str, Any]] = []
    seen_spans: set[Tuple[int, int]] = set()

    for m in _NUMERIC_UNIT_PATTERN.finditer(text):
        raw_num = float(m.group(1))
        val = int(raw_num) if raw_num.is_integer() else raw_num
        unit = canonicalize_unit(m.group(2))
        span = (m.start(), m.end())
        seen_spans.add(span)
        found.append({"value": val, "unit": unit, "raw": m.group(0).strip()})

    for m in _WORD_ONLY_PATTERN.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in seen_spans):
            continue
        val = _WORD_NUMBERS[m.group(1).lower()]
        unit = canonicalize_unit(m.group(2))
        found.append({"value": val, "unit": unit, "raw": m.group(0).strip()})

    return found


def _find_all_occurrences(haystack: str, needle: str) -> List[Tuple[int, int]]:
    if not needle:
        return []
    hits: List[Tuple[int, int]] = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            break
        hits.append((idx, idx + len(needle)))
        start = idx + 1
    return hits


def resolve_target_span(
    original_document_text: str,
    target_text: Optional[str],
    *,
    clause_start: Optional[int] = None,
    clause_end: Optional[int] = None,
    evidence_start: Optional[int] = None,
    evidence_end: Optional[int] = None,
) -> Dict[str, Any]:
    """Resolve replacement target span safely and disambiguate repeated occurrences."""
    if not target_text or not target_text.strip():
        return {"verified": False, "ambiguous": False, "start": None, "end": None, "matched_text": None, "reason": "Empty target text."}

    all_hits = _find_all_occurrences(original_document_text, target_text)
    if len(all_hits) == 1:
        s, e = all_hits[0]
        return {"verified": True, "ambiguous": False, "start": s, "end": e, "matched_text": original_document_text[s:e], "reason": "Unique verbatim target match."}

    if len(all_hits) > 1:
        # Disambiguate using evidence window first, then clause window.
        for win_s, win_e, label in (
            (evidence_start, evidence_end, "evidence span"),
            (clause_start, clause_end, "clause span"),
        ):
            if win_s is not None and win_e is not None:
                in_win = [(s, e) for s, e in all_hits if s >= win_s and e <= win_e]
                if len(in_win) == 1:
                    s, e = in_win[0]
                    return {
                        "verified": True,
                        "ambiguous": False,
                        "start": s,
                        "end": e,
                        "matched_text": original_document_text[s:e],
                        "reason": f"Disambiguated {len(all_hits)} occurrences via {label}.",
                    }
        return {
            "verified": False,
            "ambiguous": True,
            "start": None,
            "end": None,
            "matched_text": None,
            "reason": f"Ambiguous target: found {len(all_hits)} identical occurrences without a unique enclosing span.",
        }

    # Whitespace-normalized fallback
    fallback = verify_source_quote(
        original_document_text,
        target_text,
        preferred_start=clause_start,
        preferred_end=clause_end,
    )
    if fallback["verified"]:
        return {
            "verified": True,
            "ambiguous": False,
            "start": fallback["source_start"],
            "end": fallback["source_end"],
            "matched_text": fallback["matched_text"],
            "reason": f"Verified via {fallback['match_type']}.",
        }
    return {
        "verified": False,
        "ambiguous": False,
        "start": None,
        "end": None,
        "matched_text": None,
        "reason": "Replacement target text does not exist in the original contract.",
    }


def _select_constraint(rule: Optional[PlaybookRule], constraint_id: Optional[str]) -> Optional[Tuple[str, RuleConstraint]]:
    if rule is None:
        return None
    if constraint_id:
        for idx, c in enumerate(rule.constraints):
            cid = f"{rule.id}_C{idx + 1}"
            if cid.upper() == constraint_id.upper():
                return cid, c
    if len(rule.constraints) == 1:
        return f"{rule.id}_C1", rule.constraints[0]
    return None


def _local_obligation_context(text: str, start: int, end: int) -> str:
    """Extract the narrowest sentence/sub-clause containing span [start, end]."""
    left = max(
        text.rfind(".", 0, start),
        text.rfind(";", 0, start),
        text.rfind("\n", 0, start),
    )
    right_candidates = [
        idx
        for idx in (text.find(".", end), text.find(";", end), text.find("\n", end))
        if idx != -1
    ]
    right = min(right_candidates) if right_candidates else len(text)
    window = text[left + 1 : right].strip()

    # Further narrow compound clauses separated by ", unless " / ", renewing " / ", automatically ".
    rel_start = max(0, start - (left + 1))
    rel_end = min(len(window), end - (left + 1))
    if "," in window:
        split_markers = (
            ", unless ",
            ", renewing ",
            ", automatically ",
            ", and either ",
            ", provided ",
        )
        segments: List[Tuple[int, int]] = [(0, len(window))]
        for marker in split_markers:
            next_segs: List[Tuple[int, int]] = []
            for s, e in segments:
                chunk = window[s:e]
                idx = chunk.lower().find(marker)
                if idx != -1:
                    next_segs.append((s, s + idx))
                    next_segs.append((s + idx + 1, e))
                else:
                    next_segs.append((s, e))
            segments = next_segs
        for s, e in segments:
            if s <= rel_start and rel_end <= e:
                narrow = window[s:e].strip(" ,")
                if narrow:
                    return narrow
    return window


def _extract_contextual_quantities(
    text: str,
    rule: Optional[PlaybookRule],
    constraint: Optional[RuleConstraint],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extract quantities tagged with their local canonical ObligationType & compatibility."""
    parsed = extract_quantities_from_text(text)
    raw_items: List[Dict[str, Any]] = parsed["quantities"]  # type: ignore[assignment]
    conflicts: List[str] = parsed["conflicts"]  # type: ignore[assignment]
    enriched: List[Dict[str, Any]] = []

    for q in raw_items:
        s = int(q["start"])
        e = int(q["end"])
        ctx = _local_obligation_context(text, s, e)
        ob_type = normalize_obligation_type(None, action=ctx, source_quote=ctx).value
        compat_status = "unknown"
        if rule is not None and constraint is not None:
            if ob_type == ObligationType.UNKNOWN.value:
                compat_status = "unknown"
            else:
                probe = ExtractedObligation(
                    obligation_id="ctx-probe",
                    clause_id="C000",
                    category=rule.category,
                    obligation_type=ob_type,
                    action=ctx,
                    value=q["value"],
                    unit=str(q["unit"]),
                    source_quote=ctx,
                    evidence_verified=True,
                )
                compat = check_obligation_compatibility(probe, rule, constraint)
                compat_status = "compatible" if compat["compatible"] else "incompatible"
        enriched.append(
            {
                **q,
                "unit": canonicalize_unit(str(q["unit"])),
                "context": ctx,
                "obligation_type": ob_type,
                "compatibility": compat_status,
            }
        )
    return enriched, conflicts


def _select_obligation_quantity(
    items: List[Dict[str, Any]],
    *,
    req_unit: Optional[str],
    is_localized_single_obligation: bool,
    constraint: RuleConstraint,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Select the single quantity genuinely belonging to `constraint`'s obligation type.

    Returns: (selected_item_or_None, status_reason)
    Never blindly picks the first number sharing the same unit!
    """
    compat = [
        q for q in items if q["compatibility"] == "compatible"
    ]
    if len(compat) == 1:
        return compat[0], "MATCHED_COMPATIBLE"
    if len(compat) > 1:
        return None, "AMBIGUOUS_MULTIPLE_COMPATIBLE"

    # Reject any selection when only incompatible canonical obligations exist (e.g. PAYMENT vs TERMINATION).
    unknown_same_unit = [
        q
        for q in items
        if q["compatibility"] == "unknown"
        and (req_unit is None or q["unit"] == req_unit)
    ]
    incompat_same_unit = [
        q
        for q in items
        if q["compatibility"] == "incompatible"
        and (req_unit is None or q["unit"] == req_unit)
    ]
    if incompat_same_unit and not unknown_same_unit:
        return None, "ONLY_INCOMPATIBLE_OBLIGATIONS"

    # Localized minimal edit safeguard: allow ONLY when target & replacement each contain
    # a single unclassified quantity with no incompatible obligation competing for the constraint.
    if (
        is_localized_single_obligation
        and len(unknown_same_unit) == 1
        and not incompat_same_unit
        and constraint.applicable_obligation_types
    ):
        chosen = dict(unknown_same_unit[0])
        chosen["obligation_type"] = constraint.applicable_obligation_types[0]
        return chosen, "MATCHED_LOCALIZED_SINGLE"

    if len(unknown_same_unit) >= 1:
        return None, "AMBIGUOUS_CONTEXT"
    return None, "NO_TARGET_QUANTITY"


def validate_redline(
    finding: Finding,
    original_document_text: str,
    *,
    rule: Optional[PlaybookRule] = None,
    clause_start: Optional[int] = None,
    clause_end: Optional[int] = None,
    parties: Optional[List[ExtractedParty]] = None,
    replacement_override: Optional[str] = None,
) -> RedlineValidationReport:
    """Run independent A/B/C/D validation checks on a proposed replacement edit."""
    replacement = (
        replacement_override
        if replacement_override is not None
        else finding.suggested_replacement
    )
    if not replacement or not replacement.strip():
        return RedlineValidationReport(
            status=ReplacementValidationStatus.NOT_AVAILABLE,
            validation_explanation="No replacement language provided.",
        )

    rep_text = replacement.strip()
    checks: List[ValidationCheckResult] = []
    remaining_issues: List[str] = []
    corrected_constraints: List[str] = []
    newly_introduced: List[str] = []
    invalid_flag = False
    review_flag = False

    # Reject vague advisory prose masquerading as replacement text.
    if any(p.search(rep_text) for p in _VAGUE_ADVICE_PATTERNS):
        checks.append(
            ValidationCheckResult(
                check_name="contract_prose_check",
                passed=False,
                message="Proposed text is advisory commentary rather than contractual prose.",
            )
        )
        return RedlineValidationReport(
            status=ReplacementValidationStatus.INVALID,
            validation_checks=checks,
            remaining_issues=["Replacement must be actual edited contract language."],
            validation_explanation="Rejected advisory wording as replacement prose.",
        )

    # Placeholder check (e.g., [TBD], <jurisdiction>, XXX).
    placeholder_hits = _PLACEHOLDER_PATTERN.findall(rep_text)
    if placeholder_hits:
        invalid_flag = True
        msg = f"Contains unresolved placeholder text: {sorted(set(placeholder_hits))}."
        remaining_issues.append(msg)
        checks.append(
            ValidationCheckResult(check_name="placeholder_check", passed=False, message=msg)
        )
    else:
        checks.append(
            ValidationCheckResult(
                check_name="placeholder_check",
                passed=True,
                message="No unresolved placeholder tokens detected.",
            )
        )

    # A. Source target validation & disambiguation.
    target_candidate = finding.replacement_target or finding.source_quote
    target_span: Dict[str, Any] = {"verified": False, "ambiguous": False, "start": None, "end": None, "matched_text": None}
    if finding.finding_status == FindingStatus.MISSING_CLAUSE and not target_candidate:
        # Insertion-only missing clause has no replacement target inside source text; require human placement.
        review_flag = True
        checks.append(
            ValidationCheckResult(
                check_name="source_target_validation",
                passed=True,
                message="Missing-clause insertion proposal (no existing span to overwrite; requires reviewer placement).",
            )
        )
    else:
        target_span = resolve_target_span(
            original_document_text,
            target_candidate,
            clause_start=clause_start,
            clause_end=clause_end,
            evidence_start=finding.evidence_start,
            evidence_end=finding.evidence_end,
        )
        if target_span["verified"]:
            checks.append(
                ValidationCheckResult(
                    check_name="source_target_validation",
                    passed=True,
                    message=(
                        f"{target_span['reason']} "
                        f"(offsets {target_span['start']}-{target_span['end']})."
                    ),
                )
            )
        else:
            invalid_flag = True
            remaining_issues.append(target_span["reason"])
            checks.append(
                ValidationCheckResult(
                    check_name="source_target_validation",
                    passed=False,
                    message=target_span["reason"],
                )
            )

    # B. Context-aware numerical policy validation against active playbook constraint.
    orig_target_text = target_span["matched_text"] or target_candidate or ""
    selected = _select_constraint(rule, finding.constraint_id)
    selected_rule = rule if selected else None
    selected_constraint = selected[1] if selected else None

    target_ctx_nums, target_conflicts = _extract_contextual_quantities(
        orig_target_text, selected_rule, selected_constraint
    )
    rep_ctx_nums, rep_conflicts = _extract_contextual_quantities(
        rep_text, selected_rule, selected_constraint
    )
    target_nums = target_ctx_nums
    rep_nums = rep_ctx_nums
    post_edit_result: Optional[str] = None

    # Flag contradictory word-and-digit expressions inside the replacement itself (e.g., "thirty (15) days").
    if rep_conflicts:
        invalid_flag = True
        msg = f"Conflicting word and digit quantities in replacement: {' '.join(rep_conflicts)}"
        remaining_issues.append(msg)
        checks.append(
            ValidationCheckResult(check_name="word_digit_conflict_check", passed=False, message=msg)
        )

    if selected and rule is not None:
        cid, constraint = selected
        if constraint.operator in {ConstraintOperator.GTE, ConstraintOperator.LTE, ConstraintOperator.EQ}:
            req_unit = canonicalize_unit(constraint.unit)
            is_localized_single = (
                len(target_ctx_nums) == 1
                and len(rep_ctx_nums) == 1
                and target_ctx_nums[0]["compatibility"] != "incompatible"
                and rep_ctx_nums[0]["compatibility"] != "incompatible"
            )
            chosen_rep, match_reason = _select_obligation_quantity(
                rep_ctx_nums,
                req_unit=req_unit,
                is_localized_single_obligation=is_localized_single,
                constraint=constraint,
            )

            if chosen_rep is None:
                if match_reason == "ONLY_INCOMPATIBLE_OBLIGATIONS":
                    review_flag = True
                    msg = (
                        f"Replacement contains only unrelated obligations for {cid} "
                        f"({[q['obligation_type'] for q in rep_ctx_nums]}); "
                        "target obligation could not be verified."
                    )
                elif match_reason in ("AMBIGUOUS_MULTIPLE_COMPATIBLE", "AMBIGUOUS_CONTEXT"):
                    review_flag = True
                    msg = (
                        f"Could not unambiguously bind a revised quantity to {cid} "
                        f"({match_reason}); routing replacement to human review."
                    )
                else:
                    review_flag = True
                    msg = (
                        f"Could not extract a revised '{req_unit or 'numeric'}' value "
                        f"belonging to {cid}'s obligation type."
                    )
                remaining_issues.append(msg)
                checks.append(
                    ValidationCheckResult(
                        check_name="numerical_policy_check",
                        passed=False,
                        message=msg,
                        details={"match_reason": match_reason},
                    )
                )
            else:
                probe_ob = ExtractedObligation(
                    obligation_id="redline-probe",
                    clause_id=finding.clause_id or "C000",
                    category=finding.category,
                    obligation_type=str(chosen_rep["obligation_type"]),
                    action=str(chosen_rep["context"]),
                    value=chosen_rep["value"],
                    unit=chosen_rep["unit"],
                    source_quote=str(chosen_rep["context"]),
                    evidence_verified=True,
                )
                # Keep semantic compatibility checking ENABLED!
                ev = evaluate_single_constraint(
                    obligation=probe_ob,
                    rule=rule,
                    constraint=constraint,
                    constraint_id=cid,
                    check_semantic_compatibility=True,
                )
                post_edit_result = ev["comparison_result"]
                if post_edit_result == "PASS":
                    corrected_constraints.append(cid)
                    checks.append(
                        ValidationCheckResult(
                            check_name="numerical_policy_check",
                            passed=True,
                            message=(
                                f"Context-matched {chosen_rep['obligation_type']} value passes "
                                f"{cid}: {ev['explanation']}"
                            ),
                            details={"match_reason": match_reason, "matched_quote": chosen_rep["raw"]},
                        )
                    )
                elif post_edit_result == "OBLIGATION_MISMATCH":
                    review_flag = True
                    msg = f"Semantic obligation mismatch for {cid}: {ev['explanation']}"
                    remaining_issues.append(msg)
                    checks.append(
                        ValidationCheckResult(check_name="numerical_policy_check", passed=False, message=msg)
                    )
                else:
                    invalid_flag = True
                    msg = f"Replacement still fails {cid} ({post_edit_result}): {ev['explanation']}"
                    remaining_issues.append(msg)
                    checks.append(
                        ValidationCheckResult(check_name="numerical_policy_check", passed=False, message=msg)
                    )
        elif constraint.operator == ConstraintOperator.REQUIRED:
            # Verify whether penalty-free cancellation wording actually appears if that's the constraint.
            metric = (constraint.metric or "").lower()
            if "penalty" in metric and "without penalty" in rep_text.lower():
                corrected_constraints.append(cid)
                post_edit_result = "PASS"
                checks.append(
                    ValidationCheckResult(
                        check_name="required_term_check",
                        passed=True,
                        message="Replacement explicitly states cancellation without penalty.",
                    )
                )
            else:
                review_flag = True
                checks.append(
                    ValidationCheckResult(
                        check_name="required_term_check",
                        passed=True,
                        message=f"Required semantic constraint {cid} warrants reviewer confirmation.",
                    )
                )
        else:
            # Semantic constraint cannot be proven legally equivalent deterministically.
            review_flag = True
            checks.append(
                ValidationCheckResult(
                    check_name="semantic_equivalence_safeguard",
                    passed=True,
                    message=(
                        f"Semantic rule {cid} requires human confirmation; deterministic checks "
                        "do not prove complete legal equivalence."
                    ),
                )
            )

    # C. Preservation checks: unrelated obligations (EVEN sharing identical units!), party names, new terms.
    req_unit = canonicalize_unit(selected[1].unit) if selected else None
    unrelated_target_nums = [
        t
        for t in target_ctx_nums
        if t["compatibility"] == "incompatible"
        or (t["compatibility"] == "unknown" and (req_unit is None or t["unit"] != req_unit))
    ]
    missing_or_altered_unrelated: List[Dict[str, Any]] = []
    for t in unrelated_target_nums:
        t_type = t["obligation_type"]
        if t_type != ObligationType.UNKNOWN.value:
            # Must exist with matching semantic type AND exact same value & unit!
            exact_ok = any(
                r["obligation_type"] == t_type
                and float(r["value"]) == float(t["value"])
                and r["unit"] == t["unit"]
                for r in rep_ctx_nums
            )
            if not exact_ok:
                missing_or_altered_unrelated.append(t)
        else:
            exact_ok = any(
                float(r["value"]) == float(t["value"]) and r["unit"] == t["unit"]
                for r in rep_ctx_nums
            )
            if not exact_ok:
                missing_or_altered_unrelated.append(t)

    if missing_or_altered_unrelated and orig_target_text:
        review_flag = True
        desc = ", ".join(
            f"{t['value']} {t['unit']}"
            + (f" ({t['obligation_type']})" if t["obligation_type"] != ObligationType.UNKNOWN.value else "")
            for t in missing_or_altered_unrelated
        )
        msg = f"Unrelated numeric value(s) from original target not preserved unchanged in replacement: {desc}."
        remaining_issues.append(msg)
        checks.append(
            ValidationCheckResult(check_name="unrelated_numbers_preserved", passed=False, message=msg)
        )
    elif orig_target_text:
        checks.append(
            ValidationCheckResult(
                check_name="unrelated_numbers_preserved",
                passed=True,
                message="All unrelated numeric values and obligations preserved unchanged.",
            )
        )

    # Party name preservation (generic — reads parties extracted from the active contract).
    if parties and orig_target_text:
        orig_lower = orig_target_text.lower()
        rep_lower = rep_text.lower()
        dropped_parties = []
        for party in parties:
            tokens = [party.name] + list(party.aliases)
            present_in_orig = any(t and t.lower() in orig_lower for t in tokens)
            present_in_rep = any(t and t.lower() in rep_lower for t in tokens)
            if present_in_orig and not present_in_rep:
                # Acceptable only when replacing a unilateral term with mutual wording ("each party").
                if "each party" in rep_lower or "either party" in rep_lower:
                    continue
                dropped_parties.append(party.name)
        if dropped_parties:
            review_flag = True
            msg = f"Party name(s) present in original target absent from replacement: {dropped_parties}."
            remaining_issues.append(msg)
            checks.append(
                ValidationCheckResult(check_name="party_preservation", passed=False, message=msg)
            )
        else:
            checks.append(
                ValidationCheckResult(
                    check_name="party_preservation",
                    passed=True,
                    message="Defined party references preserved or appropriately generalized.",
                )
            )

    # Detect newly introduced commercial terms absent from original target.
    orig_lower = orig_target_text.lower()
    rep_lower = rep_text.lower()
    for kw in _COMMERCIAL_TERM_KEYWORDS:
        if kw in rep_lower and kw not in orig_lower:
            # Allow "without penalty" explicitly when satisfying a penalty-free rule.
            if kw == "penalty" and "without penalty" in rep_lower:
                continue
            newly_introduced.append(kw)
    if newly_introduced:
        review_flag = True
        msg = f"Replacement introduces new commercial term(s): {newly_introduced}."
        remaining_issues.append(msg)
        checks.append(
            ValidationCheckResult(check_name="new_commercial_terms_check", passed=False, message=msg)
        )
    else:
        checks.append(
            ValidationCheckResult(
                check_name="new_commercial_terms_check",
                passed=True,
                message="No unexpected commercial terms introduced.",
            )
        )

    if invalid_flag:
        status = ReplacementValidationStatus.INVALID
        explanation = "Replacement failed deterministic validation and cannot be auto-applied."
    elif review_flag:
        status = ReplacementValidationStatus.REQUIRES_REVIEW
        explanation = "Replacement target is valid, but substantive/preservation checks require human review."
    else:
        status = ReplacementValidationStatus.VERIFIED
        explanation = "Replacement target, numeric constraint, and preservation checks passed."

    return RedlineValidationReport(
        status=status,
        validation_checks=checks,
        corrected_constraints=corrected_constraints,
        remaining_issues=remaining_issues,
        newly_introduced_terms=newly_introduced,
        validation_explanation=explanation,
        target_start=target_span["start"],
        target_end=target_span["end"],
        ambiguous_target=bool(target_span["ambiguous"]),
        revised_numeric_values=rep_nums,
        post_edit_numeric_result=post_edit_result,
    )
