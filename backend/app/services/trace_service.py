"""Safe, thread-safe observable execution trace service.

Never records private model reasoning, API secrets, or full document bodies.
"""

from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, List, Optional
import uuid

from app.models.execution import (
    ExecutionEvent,
    ExecutionSource,
    ExecutionStatus,
    UsageMetadata,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sanitize_summary(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Ensure summaries contain concise safe values and never leak secrets."""
    if not data:
        return {}
    sanitized: Dict[str, Any] = {}
    blocked = ("api_key", "secret", "token_value", "authorization", "password")
    for key, value in data.items():
        if any(b in key.lower() for b in blocked):
            sanitized[key] = "[REDACTED]"
            continue
        if isinstance(value, str) and len(value) > 240:
            sanitized[key] = value[:237] + "..."
        else:
            sanitized[key] = value
    return sanitized


class TraceService:
    """Collects chronological ExecutionEvent records and UsageMetadata for a review."""

    def __init__(self, review_id: str, model_name: Optional[str] = None) -> None:
        self.review_id = review_id
        self._lock = RLock()
        self._events: List[ExecutionEvent] = []
        self._seq = 0
        self._usage = UsageMetadata(model_name=model_name)

    def start_event(
        self,
        step_name: str,
        *,
        tool_name: Optional[str] = None,
        execution_source: ExecutionSource = ExecutionSource.ORCHESTRATOR,
        safe_input_summary: Optional[Dict[str, Any]] = None,
        retry_count: int = 0,
    ) -> ExecutionEvent:
        with self._lock:
            self._seq += 1
            event = ExecutionEvent(
                id=f"evt-{uuid.uuid4().hex[:10]}",
                review_id=self.review_id,
                sequence_number=self._seq,
                step_name=step_name,
                tool_name=tool_name,
                execution_source=execution_source,
                status=ExecutionStatus.RUNNING,
                started_at=_utc_now(),
                safe_input_summary=_sanitize_summary(safe_input_summary),
                retry_count=retry_count,
            )
            self._events.append(event)
            return event

    def complete_event(
        self,
        event: ExecutionEvent,
        *,
        status: ExecutionStatus = ExecutionStatus.SUCCESS,
        safe_output_summary: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        retry_count: Optional[int] = None,
    ) -> ExecutionEvent:
        with self._lock:
            now = _utc_now()
            duration_ms = round((now - event.started_at).total_seconds() * 1000, 2)
            event.completed_at = now
            event.duration_ms = max(0.0, duration_ms)
            event.status = status
            event.safe_output_summary = _sanitize_summary(safe_output_summary)
            event.error_message = error_message[:400] if error_message else None
            if retry_count is not None:
                event.retry_count = retry_count
            return event

    def record_event(
        self,
        step_name: str,
        *,
        tool_name: Optional[str] = None,
        execution_source: ExecutionSource = ExecutionSource.ORCHESTRATOR,
        status: ExecutionStatus = ExecutionStatus.SUCCESS,
        safe_input_summary: Optional[Dict[str, Any]] = None,
        safe_output_summary: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        duration_ms: float = 0.0,
        retry_count: int = 0,
    ) -> ExecutionEvent:
        with self._lock:
            self._seq += 1
            now = _utc_now()
            event = ExecutionEvent(
                id=f"evt-{uuid.uuid4().hex[:10]}",
                review_id=self.review_id,
                sequence_number=self._seq,
                step_name=step_name,
                tool_name=tool_name,
                execution_source=execution_source,
                status=status,
                started_at=now,
                completed_at=now,
                duration_ms=max(0.0, round(duration_ms, 2)),
                safe_input_summary=_sanitize_summary(safe_input_summary),
                safe_output_summary=_sanitize_summary(safe_output_summary),
                error_message=error_message[:400] if error_message else None,
                retry_count=retry_count,
            )
            self._events.append(event)
            return event

    def add_usage(
        self,
        *,
        model_name: Optional[str] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        api_requests: int = 0,
        tool_executions: int = 0,
    ) -> None:
        with self._lock:
            if model_name and not self._usage.model_name:
                self._usage.model_name = model_name
            self._usage.add_tokens(input_tokens, output_tokens, total_tokens)
            self._usage.api_request_count += api_requests
            self._usage.tool_execution_count += tool_executions

    def finalize_open_events(
        self,
        *,
        status: ExecutionStatus = ExecutionStatus.FAILED,
        error_message: Optional[str] = None,
        safe_output_summary: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Transition any still-RUNNING/PENDING events to a terminal status.

        Preserves every already-completed event untouched.
        """
        closed = 0
        now = _utc_now()
        with self._lock:
            for event in self._events:
                if event.status in (ExecutionStatus.RUNNING, ExecutionStatus.PENDING):
                    duration_ms = round((now - event.started_at).total_seconds() * 1000, 2)
                    event.completed_at = now
                    event.duration_ms = max(0.0, duration_ms)
                    event.status = status
                    if safe_output_summary:
                        merged = dict(event.safe_output_summary)
                        merged.update(_sanitize_summary(safe_output_summary))
                        event.safe_output_summary = merged
                    if error_message and not event.error_message:
                        event.error_message = error_message[:400]
                    closed += 1
        return closed

    def get_events(self) -> List[ExecutionEvent]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._events]

    def get_usage(self) -> UsageMetadata:
        with self._lock:
            return self._usage.model_copy(deep=True)
