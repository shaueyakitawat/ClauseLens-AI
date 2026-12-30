"""Playbook loading and structured validation service."""

import json
from pathlib import Path
from typing import Any, List, Optional, Set

from app.models.playbook import (
    METRIC_SUFFIX_DIMENSIONS,
    NUMERIC_OPERATORS,
    UNIT_DIMENSIONS,
    ConstraintOperator,
    EvaluationType,
    Playbook,
    PlaybookValidationError,
    PlaybookValidationResponse,
)

SUPPORTED_OPERATORS: Set[str] = {op.value for op in ConstraintOperator}
SUPPORTED_EVALUATION_TYPES: Set[str] = {et.value for et in EvaluationType}

REQUIRED_RULE_FIELDS = (
    "id",
    "category",
    "original_rule_text",
    "rationale",
    "evaluation_type",
    "constraints",
    "escalation_policy",
    "enabled",
    "version",
)


def load_default_playbook(playbook_path: Path) -> Playbook:
    """Load and validate the default playbook JSON from disk."""
    raw = json.loads(playbook_path.read_text(encoding="utf-8"))
    return Playbook.model_validate(raw)


def _infer_expected_dimension(metric: Optional[str]) -> Optional[str]:
    if not metric:
        return None
    normalized = metric.strip().lower()
    for suffix, dimension in METRIC_SUFFIX_DIMENSIONS.items():
        if normalized.endswith(suffix):
            return dimension
    return None


def _is_non_empty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_real_number(val: Any) -> bool:
    # bool is a subclass of int in Python; exclude booleans explicitly.
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def validate_playbook_payload(payload: Any) -> PlaybookValidationResponse:
    """Validate a proposed playbook dict and return structured errors.

    Does not silently rewrite or coerce business rules.
    """
    errors: List[PlaybookValidationError] = []
    warnings: List[str] = []

    if not isinstance(payload, dict):
        return PlaybookValidationResponse(
            valid=False,
            playbook_version=None,
            rule_count=0,
            errors=[
                PlaybookValidationError(
                    rule_id=None,
                    field="playbook",
                    code="INVALID_PAYLOAD_TYPE",
                    message="Playbook payload must be a JSON object.",
                )
            ],
        )

    playbook_version = (
        payload.get("version") if _is_non_empty_str(payload.get("version")) else None
    )
    if playbook_version is None:
        errors.append(
            PlaybookValidationError(
                rule_id=None,
                field="version",
                code="MISSING_REQUIRED_FIELD",
                message="Playbook field 'version' is required and must be a non-empty string.",
            )
        )

    rules = payload.get("rules")
    if not isinstance(rules, list) or len(rules) == 0:
        errors.append(
            PlaybookValidationError(
                rule_id=None,
                field="rules",
                code="MISSING_RULES",
                message="Playbook field 'rules' must be a non-empty list.",
            )
        )
        return PlaybookValidationResponse(
            valid=False,
            playbook_version=playbook_version,
            rule_count=0,
            errors=errors,
            warnings=warnings,
        )

    seen_ids: Set[str] = set()

    for idx, rule in enumerate(rules):
        rule_prefix = f"rules[{idx}]"
        if not isinstance(rule, dict):
            errors.append(
                PlaybookValidationError(
                    rule_id=None,
                    field=rule_prefix,
                    code="INVALID_RULE_TYPE",
                    message=f"Rule at index {idx} must be a JSON object.",
                )
            )
            continue

        raw_id = rule.get("id")
        rule_id = raw_id.strip() if _is_non_empty_str(raw_id) else None

        # Required top-level rule fields
        for field_name in REQUIRED_RULE_FIELDS:
            if field_name not in rule or rule.get(field_name) is None:
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{rule_prefix}.{field_name}",
                        code="MISSING_REQUIRED_FIELD",
                        message=f"Rule field '{field_name}' is required.",
                    )
                )

        # String fields must be non-empty
        for str_field in ("id", "category", "original_rule_text", "rationale", "version"):
            val = rule.get(str_field)
            if val is not None and not _is_non_empty_str(val):
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{rule_prefix}.{str_field}",
                        code="INVALID_STRING_FIELD",
                        message=f"Rule field '{str_field}' must be a non-empty string.",
                    )
                )

        # Unique rule IDs
        if rule_id is not None:
            if rule_id in seen_ids:
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{rule_prefix}.id",
                        code="DUPLICATE_RULE_ID",
                        message=f"Duplicate rule ID '{rule_id}' found in playbook.",
                    )
                )
            seen_ids.add(rule_id)

        # Enabled flag must be boolean
        if "enabled" in rule and rule.get("enabled") is not None:
            if not isinstance(rule.get("enabled"), bool):
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{rule_prefix}.enabled",
                        code="INVALID_BOOLEAN_FIELD",
                        message="Rule field 'enabled' must be a boolean.",
                    )
                )

        # Evaluation type
        eval_type = rule.get("evaluation_type")
        if eval_type is not None and eval_type not in SUPPORTED_EVALUATION_TYPES:
            errors.append(
                PlaybookValidationError(
                    rule_id=rule_id,
                    field=f"{rule_prefix}.evaluation_type",
                    code="UNSUPPORTED_EVALUATION_TYPE",
                    message=(
                        f"Unsupported evaluation_type '{eval_type}'. "
                        f"Allowed values: {sorted(SUPPORTED_EVALUATION_TYPES)}."
                    ),
                )
            )

        # Escalation policy structure
        escalation = rule.get("escalation_policy")
        if escalation is not None and not isinstance(escalation, dict):
            errors.append(
                PlaybookValidationError(
                    rule_id=rule_id,
                    field=f"{rule_prefix}.escalation_policy",
                    code="INVALID_ESCALATION_POLICY",
                    message="Rule field 'escalation_policy' must be an object.",
                )
            )

        # Constraints validation
        constraints = rule.get("constraints")
        if not isinstance(constraints, list) or len(constraints) == 0:
            if constraints is not None:
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{rule_prefix}.constraints",
                        code="EMPTY_CONSTRAINTS",
                        message="Rule field 'constraints' must be a non-empty list.",
                    )
                )
            continue

        for c_idx, constraint in enumerate(constraints):
            c_prefix = f"{rule_prefix}.constraints[{c_idx}]"
            if not isinstance(constraint, dict):
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=c_prefix,
                        code="INVALID_CONSTRAINT_TYPE",
                        message="Each constraint must be a JSON object.",
                    )
                )
                continue

            operator = constraint.get("operator")
            if not _is_non_empty_str(operator) or operator not in SUPPORTED_OPERATORS:
                errors.append(
                    PlaybookValidationError(
                        rule_id=rule_id,
                        field=f"{c_prefix}.operator",
                        code="UNSUPPORTED_OPERATOR",
                        message=(
                            f"Unsupported constraint operator '{operator}'. "
                            f"Allowed operators: {sorted(SUPPORTED_OPERATORS)}."
                        ),
                    )
                )
                continue

            value = constraint.get("value")
            unit = constraint.get("unit")
            metric = constraint.get("metric")
            expected_dim = _infer_expected_dimension(
                metric if isinstance(metric, str) else None
            )

            op_enum = ConstraintOperator(operator)

            # Validate unit if provided
            unit_dim: Optional[str] = None
            if unit is not None:
                if not _is_non_empty_str(unit):
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.unit",
                            code="INVALID_UNIT",
                            message="Constraint 'unit' must be a non-empty string or null.",
                        )
                    )
                else:
                    normalized_unit = unit.strip().lower()
                    unit_dim = UNIT_DIMENSIONS.get(normalized_unit)
                    if unit_dim is None:
                        errors.append(
                            PlaybookValidationError(
                                rule_id=rule_id,
                                field=f"{c_prefix}.unit",
                                code="UNSUPPORTED_UNIT",
                                message=(
                                    f"Unsupported unit '{unit}'. "
                                    f"Supported units: {sorted(UNIT_DIMENSIONS.keys())}."
                                ),
                            )
                        )
                    elif expected_dim is not None and unit_dim != expected_dim:
                        errors.append(
                            PlaybookValidationError(
                                rule_id=rule_id,
                                field=f"{c_prefix}.unit",
                                code="INCOMPATIBLE_UNIT",
                                message=(
                                    f"Unit '{unit}' ({unit_dim}) is incompatible with "
                                    f"metric '{metric}' (expected {expected_dim})."
                                ),
                                details={
                                    "metric": metric,
                                    "expected_dimension": expected_dim,
                                    "actual_dimension": unit_dim,
                                },
                            )
                        )

            # Operator-specific value checks
            if op_enum in NUMERIC_OPERATORS:
                if not _is_real_number(value):
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="INVALID_THRESHOLD",
                            message=(
                                f"Operator '{operator}' requires a numeric threshold value."
                            ),
                        )
                    )
                elif value < 0:
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="NEGATIVE_THRESHOLD",
                            message=(
                                f"Threshold value {value} must be non-negative (>= 0)."
                            ),
                        )
                    )
                if unit is None:
                    warnings.append(
                        f"Rule {rule_id or idx}: constraint[{c_idx}] uses numeric "
                        f"operator '{operator}' without an explicit unit."
                    )
            elif op_enum == ConstraintOperator.EQ:
                if value is None:
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="MISSING_CONSTRAINT_VALUE",
                            message="Operator 'eq' requires a non-null value.",
                        )
                    )
                elif _is_real_number(value) and value < 0:
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="NEGATIVE_THRESHOLD",
                            message=(
                                f"Threshold value {value} must be non-negative (>= 0)."
                            ),
                        )
                    )
            elif op_enum == ConstraintOperator.REQUIRED:
                if _is_real_number(value) and value < 0:
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="NEGATIVE_THRESHOLD",
                            message="Constraint 'required' cannot use a negative number.",
                        )
                    )
                if value is None:
                    warnings.append(
                        f"Rule {rule_id or idx}: constraint[{c_idx}] uses 'required' "
                        "without an explicit value."
                    )
            elif op_enum == ConstraintOperator.SEMANTIC:
                if value is not None and not _is_non_empty_str(value):
                    errors.append(
                        PlaybookValidationError(
                            rule_id=rule_id,
                            field=f"{c_prefix}.value",
                            code="INVALID_SEMANTIC_VALUE",
                            message="Operator 'semantic' expects a non-empty string description.",
                        )
                    )

    return PlaybookValidationResponse(
        valid=len(errors) == 0,
        playbook_version=playbook_version,
        rule_count=len(rules),
        errors=errors,
        warnings=warnings,
    )
