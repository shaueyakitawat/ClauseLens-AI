"""Observable agent/tool execution trace models.

Never store private model reasoning or API secrets in ExecutionEvent records.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, model_validator


class ExecutionStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ExecutionSource(str, Enum):
    GEMINI_REQUESTED = "GEMINI_REQUESTED"
    ORCHESTRATOR = "ORCHESTRATOR"
    DETERMINISTIC_VALIDATOR = "DETERMINISTIC_VALIDATOR"
    FALLBACK = "FALLBACK"


class UsageMetadata(BaseModel):
    """Actual token/request usage metadata reported by provider and runtime."""

    model_name: Optional[str] = None
    input_tokens: Optional[int] = Field(default=None, ge=0)
    output_tokens: Optional[int] = Field(default=None, ge=0)
    total_tokens: Optional[int] = Field(default=None, ge=0)
    api_request_count: int = Field(default=0, ge=0)
    tool_execution_count: int = Field(default=0, ge=0)

    def add_tokens(
        self,
        input_tokens: Optional[int],
        output_tokens: Optional[int],
        total_tokens: Optional[int],
    ) -> None:
        if input_tokens is not None:
            self.input_tokens = (self.input_tokens or 0) + input_tokens
        if output_tokens is not None:
            self.output_tokens = (self.output_tokens or 0) + output_tokens
        if total_tokens is not None:
            self.total_tokens = (self.total_tokens or 0) + total_tokens


class ExecutionEvent(BaseModel):
    """Single observable step or tool invocation within a contract review."""

    id: str = Field(..., min_length=1)
    review_id: str = Field(..., min_length=1)
    sequence_number: int = Field(default=0, ge=0)
    step_name: str = Field(..., min_length=1)
    tool_name: Optional[str] = Field(default=None)
    execution_source: ExecutionSource = Field(default=ExecutionSource.ORCHESTRATOR)
    status: ExecutionStatus = Field(default=ExecutionStatus.PENDING)
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = Field(default=None)
    duration_ms: Optional[float] = Field(default=None, ge=0)
    safe_input_summary: Dict[str, Any] = Field(default_factory=dict)
    safe_output_summary: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = Field(default=None)
    retry_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_timestamps(self) -> "ExecutionEvent":
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at cannot be earlier than started_at")
        return self
