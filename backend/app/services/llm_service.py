"""Provider-independent Gemini LLM service using the official google-genai SDK."""

import asyncio
from dataclasses import dataclass, field
from enum import Enum
import json
import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

logger = logging.getLogger("clauselens.llm")

T = TypeVar("T", bound=BaseModel)

MAX_TRANSIENT_RETRIES = 2
BASE_BACKOFF_SECONDS = 0.8


class LLMErrorCode(str, Enum):
    MISSING_CREDENTIALS = "MISSING_CREDENTIALS"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    UNSUPPORTED_MODEL = "UNSUPPORTED_MODEL"
    RATE_LIMIT = "RATE_LIMIT"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    NETWORK_FAILURE = "NETWORK_FAILURE"
    EMPTY_RESPONSE = "EMPTY_RESPONSE"
    INVALID_STRUCTURED_OUTPUT = "INVALID_STRUCTURED_OUTPUT"
    INVALID_TOOL_REQUEST = "INVALID_TOOL_REQUEST"
    TOOL_BUDGET_EXHAUSTED = "TOOL_BUDGET_EXHAUSTED"
    PROVIDER_ERROR = "PROVIDER_ERROR"


RETRYABLE_ERROR_CODES = {
    LLMErrorCode.RATE_LIMIT,
    LLMErrorCode.SERVICE_UNAVAILABLE,
    LLMErrorCode.TIMEOUT,
    LLMErrorCode.NETWORK_FAILURE,
}


class LLMServiceError(RuntimeError):
    """Safe domain exception classifying provider failures without leaking secrets."""

    def __init__(
        self,
        code: LLMErrorCode,
        message: str,
        *,
        retryable: bool = False,
        retry_count: int = 0,
        status_code: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_count = retry_count
        self.status_code = status_code


@dataclass
class LLMCallMetadata:
    """Actual token/call metadata extracted from Gemini responses."""

    model_name: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    api_request_count: int = 0
    retry_count: int = 0


@dataclass
class ToolCallRecord:
    """Records a single model-requested tool call and its actual execution."""

    round_number: int
    tool_name: str
    arguments: Dict[str, Any]
    result: Dict[str, Any]
    error: Optional[str] = None


@dataclass
class ToolSessionResult:
    """Result from a bounded native Gemini function-calling session."""

    final_text: str
    tool_calls: List[ToolCallRecord] = field(default_factory=list)
    rounds_executed: int = 0
    budget_exhausted: bool = False
    usage: LLMCallMetadata = field(default_factory=LLMCallMetadata)


ToolExecutor = Callable[[str, Dict[str, Any]], Awaitable[Dict[str, Any]]]


def _redact_secrets(text: str, secret: Optional[str]) -> str:
    cleaned = text
    if secret and len(secret) >= 6:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED]", cleaned)
    return cleaned


def _extract_usage(response: Any, model_name: Optional[str]) -> LLMCallMetadata:
    meta = LLMCallMetadata(model_name=model_name, api_request_count=1)
    usage = getattr(response, "usage_metadata", None)
    if usage is not None:
        meta.input_tokens = getattr(usage, "prompt_token_count", None)
        meta.output_tokens = getattr(usage, "candidates_token_count", None)
        meta.total_tokens = getattr(usage, "total_token_count", None)
    return meta


def _merge_usage(target: LLMCallMetadata, delta: LLMCallMetadata) -> None:
    target.api_request_count += delta.api_request_count
    target.retry_count += delta.retry_count
    if delta.model_name and not target.model_name:
        target.model_name = delta.model_name
    if delta.input_tokens is not None:
        target.input_tokens = (target.input_tokens or 0) + delta.input_tokens
    if delta.output_tokens is not None:
        target.output_tokens = (target.output_tokens or 0) + delta.output_tokens
    if delta.total_tokens is not None:
        target.total_tokens = (target.total_tokens or 0) + delta.total_tokens


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _classify_exception(exc: Exception, secret: Optional[str]) -> LLMServiceError:
    if isinstance(exc, LLMServiceError):
        return exc

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return LLMServiceError(
            LLMErrorCode.TIMEOUT,
            "Gemini API request timed out.",
            retryable=True,
        )

    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    raw_msg = _redact_secrets(str(exc), secret)
    lower = raw_msg.lower()

    if isinstance(exc, genai_errors.APIError) or status_code is not None:
        if status_code in (401, 403) or ("api key" in lower and "invalid" in lower):
            return LLMServiceError(
                LLMErrorCode.INVALID_CREDENTIALS,
                "Gemini API credentials were rejected by the provider.",
                retryable=False,
                status_code=status_code if isinstance(status_code, int) else None,
            )
        if status_code == 404 or (
            "model" in lower and ("not found" in lower or "unsupported" in lower)
        ):
            return LLMServiceError(
                LLMErrorCode.UNSUPPORTED_MODEL,
                "Configured Gemini model is unavailable or unsupported.",
                retryable=False,
                status_code=status_code if isinstance(status_code, int) else None,
            )
        if (
            status_code == 429
            or "rate limit" in lower
            or "quota" in lower
            or "resource_exhausted" in lower
        ):
            return LLMServiceError(
                LLMErrorCode.RATE_LIMIT,
                "Gemini API rate limit or quota exceeded.",
                retryable=True,
                status_code=429,
            )
        if (
            status_code in (500, 502, 503, 504)
            or "service unavailable" in lower
            or "overloaded" in lower
            or "unavailable" in lower
        ):
            code_label = f" (HTTP {status_code})" if isinstance(status_code, int) else ""
            return LLMServiceError(
                LLMErrorCode.SERVICE_UNAVAILABLE,
                f"Gemini service is temporarily unavailable{code_label}.",
                retryable=True,
                status_code=status_code if isinstance(status_code, int) else 503,
            )
        return LLMServiceError(
            LLMErrorCode.PROVIDER_ERROR,
            f"Gemini API error: {raw_msg[:200]}",
            retryable=False,
            status_code=status_code if isinstance(status_code, int) else None,
        )

    if any(
        tok in lower for tok in ("connection", "dns", "getaddrinfo", "network", "ssl", "eof")
    ):
        return LLMServiceError(
            LLMErrorCode.NETWORK_FAILURE,
            "Network error while communicating with Gemini API.",
            retryable=True,
        )

    return LLMServiceError(
        LLMErrorCode.PROVIDER_ERROR,
        f"Unexpected Gemini provider error: {raw_msg[:200]}",
        retryable=False,
    )


class GeminiService:
    """Reusable async client wrapper around google-genai."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._client: Optional[genai.Client] = None

    @property
    def model_name(self) -> Optional[str]:
        return self._settings.resolved_llm_model

    @property
    def timeout_seconds(self) -> int:
        return self._settings.llm_timeout_seconds

    def is_configured(self) -> bool:
        """Return True when Gemini provider, key, and model are configured."""
        return bool(
            self._settings.resolved_llm_provider == "gemini"
            and self._settings.resolved_llm_api_key
            and self._settings.resolved_llm_model
        )

    def _require_client(self) -> Tuple[genai.Client, str]:
        if not self.is_configured():
            raise LLMServiceError(
                LLMErrorCode.MISSING_CREDENTIALS,
                "Gemini provider is not fully configured (requires LLM_PROVIDER=gemini, "
                "LLM_API_KEY or GEMINI_API_KEY, and LLM_MODEL).",
                retryable=False,
            )
        if self._client is None:
            timeout_ms = self._settings.llm_timeout_seconds * 1000
            http_options = types.HttpOptions(timeout=timeout_ms)
            self._client = genai.Client(
                api_key=self._settings.resolved_llm_api_key,
                http_options=http_options,
            )
        return self._client, self._settings.resolved_llm_model or ""

    async def _call_with_retry(
        self,
        coro_factory: Callable[[], Awaitable[Any]],
        *,
        max_retries: Optional[int] = None,
    ) -> Tuple[Any, int]:
        secret = self._settings.resolved_llm_api_key
        retry_limit = MAX_TRANSIENT_RETRIES if max_retries is None else max(0, max_retries)
        retries = 0
        while True:
            try:
                response = await asyncio.wait_for(
                    coro_factory(),
                    timeout=float(self._settings.llm_timeout_seconds),
                )
                return response, retries
            except Exception as exc:
                classified = _classify_exception(exc, secret)
                if (
                    classified.code in RETRYABLE_ERROR_CODES
                    and retries < retry_limit
                ):
                    retries += 1
                    delay = BASE_BACKOFF_SECONDS * (2 ** (retries - 1))
                    logger.warning(
                        "Transient Gemini error (%s); retrying %d/%d in %.1fs",
                        classified.code.value,
                        retries,
                        retry_limit,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                classified.retry_count = retries
                raise classified from None

    async def check_connection(self) -> Dict[str, Any]:
        """Verify live Gemini API connectivity and model availability."""
        if not self.is_configured():
            return {
                "configured": False,
                "verified": False,
                "model": self.model_name,
                "error_code": LLMErrorCode.MISSING_CREDENTIALS.value,
                "message": "Gemini credentials or model are not configured.",
            }
        client, model_name = self._require_client()
        try:
            config = types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=16,
            )
            response, retries = await self._call_with_retry(
                lambda: client.aio.models.generate_content(
                    model=model_name,
                    contents="Reply with OK.",
                    config=config,
                )
            )
            usage = _extract_usage(response, model_name)
            return {
                "configured": True,
                "verified": bool(getattr(response, "text", None)),
                "model": model_name,
                "retry_count": retries,
                "usage": {
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "total_tokens": usage.total_tokens,
                },
            }
        except LLMServiceError as err:
            result: Dict[str, Any] = {
                "configured": True,
                "verified": False,
                "model": model_name,
                "error_code": err.code.value,
                "message": err.message,
                "retry_count": err.retry_count,
            }
            if err.code == LLMErrorCode.UNSUPPORTED_MODEL:
                result["available_models"] = await self.list_available_models()
            return result

    async def list_available_models(self, limit: int = 12) -> List[str]:
        """Inspect supported generateContent models when diagnosing model errors."""
        if not self.is_configured():
            return []
        try:
            client, _ = self._require_client()
            pager = await client.aio.models.list()
            names: List[str] = []
            async for model in pager:
                name = getattr(model, "name", "")
                actions = getattr(model, "supported_actions", None) or []
                if name and ("generateContent" in actions or not actions):
                    if "gemini" in name.lower():
                        names.append(name.removeprefix("models/"))
                if len(names) >= limit:
                    break
            return names
        except Exception:
            return []

    async def generate_structured_output(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: float = 0.1,
        max_retries: Optional[int] = None,
    ) -> Tuple[T, LLMCallMetadata]:
        """Generate JSON conforming to response_model and validate via Pydantic."""
        client, model_name = self._require_client()
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_model,
            temperature=temperature,
        )
        response, retries = await self._call_with_retry(
            lambda: client.aio.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=config,
            ),
            max_retries=max_retries,
        )
        usage = _extract_usage(response, model_name)
        usage.retry_count = retries

        raw_text = getattr(response, "text", None)
        if not raw_text or not raw_text.strip():
            raise LLMServiceError(
                LLMErrorCode.EMPTY_RESPONSE,
                "Gemini returned an empty response for structured output.",
                retry_count=retries,
            )

        cleaned = _strip_json_fences(raw_text)
        try:
            data = json.loads(cleaned)
            parsed = response_model.model_validate(data)
            return parsed, usage
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning(
                "Structured output validation failed for %s", response_model.__name__
            )
            raise LLMServiceError(
                LLMErrorCode.INVALID_STRUCTURED_OUTPUT,
                f"Gemini response failed schema validation for {response_model.__name__}: {str(exc)[:200]}",
                retry_count=retries,
            ) from None

    async def execute_tool_calling_session(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        function_declarations: List[types.FunctionDeclaration],
        allowed_tools: set[str],
        tool_executor: ToolExecutor,
        max_rounds: int = 4,
        temperature: float = 0.0,
    ) -> ToolSessionResult:
        """Run a bounded native Gemini function-calling loop.

        Preserves model-provided Content (including Gemini metadata/thought signatures).
        Only explicitly allowlisted tools may be executed.
        """
        client, model_name = self._require_client()
        contents: List[types.Content] = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_prompt)],
            )
        ]
        tool_config = types.Tool(function_declarations=function_declarations)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[tool_config],
            temperature=temperature,
        )

        total_usage = LLMCallMetadata(model_name=model_name)
        executed_records: List[ToolCallRecord] = []
        rounds_executed = 0
        budget_exhausted = False
        final_text = ""

        for round_idx in range(1, max_rounds + 1):
            rounds_executed = round_idx
            response, retries = await self._call_with_retry(
                lambda: client.aio.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            )
            delta = _extract_usage(response, model_name)
            delta.retry_count = retries
            _merge_usage(total_usage, delta)

            candidates = getattr(response, "candidates", None) or []
            if not candidates or getattr(candidates[0], "content", None) is None:
                raise LLMServiceError(
                    LLMErrorCode.EMPTY_RESPONSE,
                    "Gemini returned no candidate content during tool-calling session.",
                    retry_count=retries,
                )

            model_content = candidates[0].content
            # Preserve exact SDK content object (including thought signatures).
            contents.append(model_content)

            function_calls = getattr(response, "function_calls", None) or []
            if not function_calls:
                for part in getattr(model_content, "parts", None) or []:
                    fc = getattr(part, "function_call", None)
                    if fc is not None:
                        function_calls.append(fc)

            if not function_calls:
                final_text = getattr(response, "text", None) or ""
                break

            response_parts: List[types.Part] = []
            for fc in function_calls:
                tool_name = getattr(fc, "name", "") or ""
                raw_args = getattr(fc, "args", None) or {}
                args: Dict[str, Any] = dict(raw_args) if isinstance(raw_args, dict) else {}

                if tool_name not in allowed_tools:
                    err_msg = f"Tool '{tool_name}' is not in the registered allowlist."
                    logger.warning("Blocked unauthorized tool request: %s", tool_name)
                    result_payload = {
                        "error": LLMErrorCode.INVALID_TOOL_REQUEST.value,
                        "message": err_msg,
                    }
                    executed_records.append(
                        ToolCallRecord(
                            round_number=round_idx,
                            tool_name=tool_name,
                            arguments=args,
                            result=result_payload,
                            error=err_msg,
                        )
                    )
                    response_parts.append(
                        types.Part.from_function_response(
                            name=tool_name or "unknown_tool",
                            response=result_payload,
                        )
                    )
                    continue

                try:
                    result_payload = await tool_executor(tool_name, args)
                    executed_records.append(
                        ToolCallRecord(
                            round_number=round_idx,
                            tool_name=tool_name,
                            arguments=args,
                            result=result_payload,
                        )
                    )
                except Exception as exc:
                    safe_err = _redact_secrets(
                        str(exc), self._settings.resolved_llm_api_key
                    )[:250]
                    result_payload = {
                        "error": "TOOL_EXECUTION_FAILED",
                        "message": safe_err,
                    }
                    executed_records.append(
                        ToolCallRecord(
                            round_number=round_idx,
                            tool_name=tool_name,
                            arguments=args,
                            result=result_payload,
                            error=safe_err,
                        )
                    )

                response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response=result_payload,
                    )
                )

            contents.append(types.Content(role="user", parts=response_parts))

            if round_idx == max_rounds:
                budget_exhausted = True

        return ToolSessionResult(
            final_text=final_text,
            tool_calls=executed_records,
            rounds_executed=rounds_executed,
            budget_exhausted=budget_exhausted,
            usage=total_usage,
        )

    async def extract_contract_structure(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        response_model: Type[T],
    ) -> Tuple[T, LLMCallMetadata]:
        """Dedicated facade for factual contract extraction."""
        return await self.generate_structured_output(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_model=response_model,
            temperature=0.0,
        )

    async def review_semantic_obligations(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        response_model: Type[T],
        max_retries: Optional[int] = None,
    ) -> Tuple[T, LLMCallMetadata]:
        """Dedicated facade for semantic obligation review & redline generation."""
        return await self.generate_structured_output(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_model=response_model,
            temperature=0.1,
            max_retries=max_retries,
        )
