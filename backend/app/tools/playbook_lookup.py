"""Callable playbook rule lookup tool bound to the active review session."""

import re
from typing import Any, Dict, List, Optional

from app.models.playbook import Playbook, PlaybookRule


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) > 2
    }


def _serialize_rule(rule: PlaybookRule) -> Dict[str, Any]:
    return {
        "rule_id": rule.id,
        "category": rule.category,
        "original_rule_text": rule.original_rule_text,
        "rationale": rule.rationale,
        "evaluation_type": rule.evaluation_type.value,
        "constraints": [
            {
                "constraint_id": f"{rule.id}_C{idx + 1}",
                "metric": c.metric,
                "operator": c.operator.value,
                "value": c.value,
                "unit": c.unit,
                "description": c.description,
                "semantic_role": c.semantic_role,
                "applicable_obligation_types": list(c.applicable_obligation_types),
                "disallowed_obligation_types": list(c.disallowed_obligation_types),
            }
            for idx, c in enumerate(rule.constraints)
        ],
        "escalation_policy": rule.escalation_policy.model_dump(),
        "enabled": rule.enabled,
        "version": rule.version,
    }


def lookup_playbook_rules(
    playbook: Playbook,
    *,
    rule_ids: Optional[List[str]] = None,
    categories: Optional[List[str]] = None,
    obligation_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve applicable active company policy rules from the bound playbook.

    Returns explicit NO_RULE status when no active rule matches the query.
    Disabled rules are never returned as active policy requirements.
    """
    requested_ids = {rid.strip().upper() for rid in (rule_ids or []) if rid and rid.strip()}
    requested_cats = [c.strip().lower() for c in (categories or []) if c and c.strip()]
    ob_tokens = _tokenize(obligation_type or "")

    matched: List[PlaybookRule] = []
    disabled_matches: List[str] = []
    seen: set[str] = set()

    for rule in playbook.rules:
        if requested_ids and rule.id.upper() in requested_ids:
            if not rule.enabled:
                disabled_matches.append(rule.id)
                continue
            if rule.id not in seen:
                matched.append(rule)
                seen.add(rule.id)
            continue

        if not rule.enabled:
            continue

        cat_lower = rule.category.lower()
        cat_tokens = _tokenize(f"{rule.category} {rule.original_rule_text}")

        cat_hit = any(
            req in cat_lower or cat_lower in req or bool(_tokenize(req) & cat_tokens)
            for req in requested_cats
        )
        ob_hit = bool(ob_tokens and (ob_tokens & cat_tokens))

        if (cat_hit or ob_hit) and rule.id not in seen:
            matched.append(rule)
            seen.add(rule.id)

    # If no filter arguments were supplied, return all active rules.
    if not requested_ids and not requested_cats and not ob_tokens:
        matched = [r for r in playbook.rules if r.enabled]
        disabled_matches = [r.id for r in playbook.rules if not r.enabled]

    if not matched:
        return {
            "status": "NO_RULE",
            "playbook_version": playbook.version,
            "matched_count": 0,
            "matched_rule_ids": [],
            "rules": [],
            "disabled_rule_ids": disabled_matches,
            "message": "No active playbook rule matched the requested criteria.",
        }

    return {
        "status": "MATCHED",
        "playbook_version": playbook.version,
        "matched_count": len(matched),
        "matched_rule_ids": [r.id for r in matched],
        "rules": [_serialize_rule(r) for r in matched],
        "disabled_rule_ids": disabled_matches,
    }
