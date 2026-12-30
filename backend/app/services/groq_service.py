"""Independent secondary semantic inference provider using Groq's OpenAI-compatible API.

Strictly scoped to structured semantic review fallback when the primary Gemini provider
experiences transient availability failures. Never replays Gemini function-calling metadata,
never executes returned model code, and never logs or exposes API credentials.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.services.llm_service import (
    LLMCallMetadata,
    LLMErrorCode,
    LLMServiceError,
    _strip_json_fences,
)

logger = logging.getLogger("clauselens.groq")

T = TypeVar("T", bound=BaseModel)


def _redact_groq_secrets(text: str, secret: Optional[str]) -> str:
    cleaned = text
    if secret and len(secret) >= 6:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"gsk_[0-9A-Za-z_\-]{16,}", "[REDACTED]", cleaned)
    cleaned = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED]", cleaned)
    return cleaned


def _normalize_schema_node(node: Any, defs: Dict[str, Any]) -> Any:
    """Recursively convert a Pydantic JSON Schema into a strict OpenAI/Groq-compatible schema.

    - Resolves `$ref` definitions inline.
    - Sets `additionalProperties: false` on every object.
    - Requires every property key on every object (nullable fields accept `null`).
    - Strips unsupported keywords (`default`, `title`).
    """
    if isinstance(node, list):
        return [_normalize_schema_node(item, defs) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        ref = str(node["$ref"])
        if ref.startswith("#/$defs/"):
            target_key = ref.split("#/$defs/", 1)[1]
            if target_key in defs:
                return _normalize_schema_node(defs[target_key], defs)

    out: Dict[str, Any] = {}
    for k, v in node.items():
        if k in ("$defs", "title", "default"):
            continue
        if k == "anyOf" and isinstance(v, list):
            out["anyOf"] = [_normalize_schema_node(item, defs) for item in v]
        elif k == "properties" and isinstance(v, dict):
            out["properties"] = {
                pk: _normalize_schema_node(pv, defs) for pk, pv in v.items()
            }
        elif k == "items":
            out["items"] = _normalize_schema_node(v, defs)
        else:
            out[k] = v

    if out.get("type") == "object" and "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out["properties"].keys())
    return out


def build_strict_json_schema(response_model: Type[BaseModel]) -> Dict[str, Any]:
    """Generate a Groq/OpenAI-compatible strict JSON Schema from a Pydantic model."""
    raw = response_model.model_json_schema()
    defs = raw.get("$defs", {}) if isinstance(raw.get("$defs"), dict) else {}
    return _normalize_schema_node(raw, defs)


def _classify_http_status(status_code: int, raw_body: str, secret: Optional[str]) -> LLMServiceError:
    safe_body = _redact_groq_secrets(raw_body, secret)[:220]
    lower = safe_body.lower()
    if status_code in (401, 403):
        return LLMServiceError(
            LLMErrorCode.INVALID_CREDENTIALS,
            "Groq API credentials were rejected by the provider.",
            retryable=False,
            status_code=status_code,
        )
    if status_code == 404 or ("model" in lower and "not found" in lower):
        return LLMServiceError(
            LLMErrorCode.UNSUPPORTED_MODEL,
            "Configured Groq model is unavailable or unsupported.",
            retryable=False,
            status_code=status_code,
        )
    if status_code == 429 or "rate_limit" in lower or "rate limit" in lower:
        return LLMServiceError(
            LLMErrorCode.RATE_LIMIT,
            "Groq API rate limit or quota exceeded.",
            retryable=True,
            status_code=429,
        )
    if status_code in (500, 502, 503, 504):
        return LLMServiceError(
            LLMErrorCode.SERVICE_UNAVAILABLE,
            f"Groq service is temporarily unavailable (HTTP {status_code}).",
            retryable=True,
            status_code=status_code,
        )
    return LLMServiceError(
        LLMErrorCode.PROVIDER_ERROR,
        f"Groq API error (HTTP {status_code}): {safe_body}",
        retryable=False,
        status_code=status_code,
    )


class GroqService:
    """Async client for Groq OpenAI-compatible chat completions structured inference."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    @property
    def model_name(self) -> Optional[str]:
        return self._settings.resolved_groq_model

    @property
    def base_url(self) -> str:
        return self._settings.resolved_groq_base_url

    @property
    def timeout_seconds(self) -> int:
        return self._settings.groq_timeout_seconds

    def is_enabled(self) -> bool:
        return bool(self._settings.semantic_fallback_enabled)

    def is_configured(self) -> bool:
        return bool(self._settings.semantic_fallback_configured)

    def _headers(self) -> Dict[str, str]:
        api_key = self._settings.resolved_groq_api_key
        if not api_key:
            raise LLMServiceError(
                LLMErrorCode.MISSING_CREDENTIALS,
                "Groq fallback API key is not configured.",
                retryable=False,
            )
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    async def check_connection(self) -> Dict[str, Any]:
        """Validate Groq authentication & configured model availability via GET /models."""
        if not self._settings.resolved_groq_api_key:
            return {
                "configured": False,
                "connected": False,
                "model_available": False,
                "configured_model": self.model_name,
                "error_code": LLMErrorCode.MISSING_CREDENTIALS.value,
                "message": "GROQ_API_KEY is not set.",
            }

        url = f"{self.base_url}/models"
        secret = self._settings.resolved_groq_api_key
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.TimeoutException:
            return {
                "configured": True,
                "connected": False,
                "model_available": False,
                "configured_model": self.model_name,
                "error_code": LLMErrorCode.TIMEOUT.value,
                "message": "Groq models endpoint timed out.",
            }
        except httpx.RequestError as exc:
            return {
                "configured": True,
                "connected": False,
                "model_available": False,
                "configured_model": self.model_name,
                "error_code": LLMErrorCode.NETWORK_FAILURE.value,
                "message": f"Groq network error: {_redact_secrets(type(exc).__name__, secret)}",
            }

        if resp.status_code != 200:
            err = _classify_http_status(resp.status_code, resp.text, secret)
            return {
                "configured": True,
                "connected": False,
                "model_available": False,
                "configured_model": self.model_name,
                "error_code": err.code.value,
                "message": err.message,
            }

        data = resp.json()
        model_ids = [
            str(m.get("id"))
            for m in (data.get("data") or [])
            if isinstance(m, dict) and m.get("id")
        ]
        target = self.model_name or ""
        return {
            "configured": True,
            "connected": True,
            "model_available": target in model_ids,
            "configured_model": target,
            "available_model_count": len(model_ids),
            "message": (
                f"Groq connected and model '{target}' is available."
                if target in model_ids
                else f"Groq connected, but configured model '{target}' was not found."
            ),
        }

    async def review_semantic_obligations(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: float = 0.0,
    ) -> Tuple[T, LLMCallMetadata]:
        """Execute one bounded structured semantic inference request against Groq."""
        if not self.is_configured():
            raise LLMServiceError(
                LLMErrorCode.MISSING_CREDENTIALS,
                "Groq semantic fallback is disabled or missing credentials/model.",
                retryable=False,
            )

        secret = self._settings.resolved_groq_api_key
        model_name = self.model_name or "openai/gpt-oss-120b"
        url = f"{self.base_url}/chat/completions"

        strict_schema = build_strict_json_schema(response_model)
        payload: Dict[str, Any] = {
            "model": model_name,
            "temperature": temperature,
            "max_completion_tokens": 4096,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__.lstrip("_") or "semantic_review",
                    "strict": True,
                    "schema": strict_schema,
                },
            },
        }
        if "gpt-oss" in model_name.lower():
            payload["reasoning_effort"] = "low"

        async def _post(body: Dict[str, Any]) -> httpx.Response:
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    return await client.post(url, headers=self._headers(), json=body)
            except httpx.TimeoutException:
                raise LLMServiceError(
                    LLMErrorCode.TIMEOUT,
                    "Groq API request timed out.",
                    retryable=True,
                ) from None
            except httpx.RequestError:
                raise LLMServiceError(
                    LLMErrorCode.NETWORK_FAILURE,
                    "Network error while communicating with Groq API.",
                    retryable=True,
                ) from None

        resp = await _post(payload)

        # Compatibility fallback: if provider rejects strict json_schema or reports
        # json_validate_failed (HTTP 400), retry ONCE with `json_object` mode and
        # still enforce full Pydantic validation locally.
        if resp.status_code == 400 and any(
            tok in resp.text.lower()
            for tok in ("json_schema", "response_format", "schema", "strict", "json_validate_failed")
        ):
            logger.info("Groq rejected strict json_schema (%s); falling back to json_object mode.", resp.status_code)
            compat_payload = {
                **payload,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"{system_instruction}\n\n"
                            "IMPORTANT: Respond with a single valid JSON object matching this schema:\n"
                            f"{json.dumps(strict_schema)}"
                        ),
                    },
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
            }
            resp = await _post(compat_payload)

        if resp.status_code != 200:
            raise _classify_http_status(resp.status_code, resp.text, secret)

        try:
            body = resp.json()
        except ValueError:
            raise LLMServiceError(
                LLMErrorCode.INVALID_STRUCTURED_OUTPUT,
                "Groq returned a non-JSON HTTP response body.",
            ) from None

        usage_raw = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        usage = LLMCallMetadata(
            model_name=str(body.get("model") or model_name),
            input_tokens=usage_raw.get("prompt_tokens"),
            output_tokens=usage_raw.get("completion_tokens"),
            total_tokens=usage_raw.get("total_tokens"),
            api_request_count=1,
        )

        choices = body.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise LLMServiceError(
                LLMErrorCode.EMPTY_RESPONSE,
                "Groq returned no completion choices.",
            )
        content = (choices[0].get("message") or {}).get("content")
        if not content or not str(content).strip():
            raise LLMServiceError(
                LLMErrorCode.EMPTY_RESPONSE,
                "Groq returned an empty response body.",
            )

        cleaned = _strip_json_fences(str(content))
        try:
            parsed_json = json.loads(cleaned)
            validated = response_model.model_validate(parsed_json)
            return validated, usage
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("Groq structured output failed Pydantic validation for %s", response_model.__name__)
            raise LLMServiceError(
                LLMErrorCode.INVALID_STRUCTURED_OUTPUT,
                f"Groq response failed schema validation for {response_model.__name__}: {str(exc)[:180]}",
            ) from None
