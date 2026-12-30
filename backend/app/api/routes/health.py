"""Health check endpoint distinguishing provider configuration vs verification."""

from fastapi import APIRouter, Request

from app.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
def get_health(request: Request) -> dict:
    """Return service health metadata without exposing secrets."""
    settings = get_settings()
    verified = bool(getattr(request.app.state, "ai_provider_verified", False))
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "status": "ok",
        "environment": settings.app_env,
        "llm_provider": settings.resolved_llm_provider,
        "llm_model": settings.resolved_llm_model,
        "ai_provider_configured": settings.ai_provider_configured,
        "ai_provider_verified": verified,
        "semantic_fallback_enabled": settings.semantic_fallback_enabled,
        "semantic_fallback_configured": settings.semantic_fallback_configured,
        "secondary_provider": "groq" if settings.semantic_fallback_configured else None,
        "secondary_model": settings.resolved_groq_model if settings.semantic_fallback_configured else None,
    }
