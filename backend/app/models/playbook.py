"""Company contract playbook models and validation schemas."""

from enum import Enum
from typing import Any, List, Optional, Union

from pydantic import BaseModel, Field


class ConstraintOperator(str, Enum):
    GTE = "gte"
    LTE = "lte"
    EQ = "eq"
    REQUIRED = "required"
    SEMANTIC = "semantic"


class EvaluationType(str, Enum):
    DETERMINISTIC = "deterministic"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


NUMERIC_OPERATORS = {ConstraintOperator.GTE, ConstraintOperator.LTE}

UNIT_DIMENSIONS: dict[str, str] = {
    "hour": "time",
    "hours": "time",
    "day": "time",
    "days": "time",
    "week": "time",
    "weeks": "time",
    "month": "time",
    "months": "time",
    "year": "time",
    "years": "time",
    "percent": "percentage",
    "%": "percentage",
    "usd": "currency",
    "eur": "currency",
    "gbp": "currency",
    "inr": "currency",
    "count": "count",
    "items": "count",
}

METRIC_SUFFIX_DIMENSIONS: dict[str, str] = {
    "_hours": "time",
    "_days": "time",
    "_weeks": "time",
    "_months": "time",
    "_years": "time",
    "_period": "time",
    "_percent": "percentage",
    "_percentage": "percentage",
    "_rate": "percentage",
    "_amount": "currency",
    "_count": "count",
}


class RuleConstraint(BaseModel):
    """Machine-readable constraint separated from original rule text."""

    metric: Optional[str] = Field(default=None)
    operator: ConstraintOperator
    value: Union[int, float, bool, str, None] = None
    unit: Optional[str] = Field(default=None)
    description: Optional[str] = Field(default=None)
    # Semantic applicability metadata (configuration-driven, optional for backward compatibility).
    applicable_obligation_types: List[str] = Field(default_factory=list)
    disallowed_obligation_types: List[str] = Field(default_factory=list)
    semantic_role: Optional[str] = Field(default=None)


class EscalationPolicy(BaseModel):
    """Defines when a rule outcome should be escalated to a human reviewer."""

    escalate_on_deviation: bool = Field(default=True)
    escalate_on_uncertainty: bool = Field(default=True)
    reason: Optional[str] = Field(default=None)


class PlaybookRule(BaseModel):
    """Single configurable contract policy rule."""

    id: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    original_rule_text: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)
    evaluation_type: EvaluationType
    constraints: List[RuleConstraint] = Field(..., min_length=1)
    escalation_policy: EscalationPolicy = Field(default_factory=EscalationPolicy)
    enabled: bool = Field(default=True)
    version: str = Field(default="1.0.0", min_length=1)


class Playbook(BaseModel):
    """Collection of versioned procurement playbook rules."""

    name: str = Field(default="Custom Procurement Playbook", min_length=1)
    version: str = Field(default="1.0.0", min_length=1)
    description: Optional[str] = Field(default=None)
    rules: List[PlaybookRule] = Field(..., min_length=1)


class PlaybookValidationError(BaseModel):
    """Structured validation error returned by playbook validation."""

    rule_id: Optional[str] = Field(default=None)
    field: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    details: Optional[dict[str, Any]] = Field(default=None)


class PlaybookValidationResponse(BaseModel):
    """Response payload for POST /api/playbook/validate."""

    valid: bool
    playbook_version: Optional[str] = Field(default=None)
    rule_count: int = Field(default=0, ge=0)
    errors: List[PlaybookValidationError] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
