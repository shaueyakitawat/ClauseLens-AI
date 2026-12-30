"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(__file__).resolve().parent / "data"


class Settings(BaseSettings):
    """Typed application settings. API keys remain strictly server-side."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="ClauseLens AI")
    app_env: str = Field(default="development")
    app_version: str = Field(default="1.0.0")
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)

    # AI provider configuration (never exposed in responses or logs)
    llm_provider: Optional[str] = Field(default=None)
    llm_api_key: Optional[str] = Field(default=None, repr=False)
    gemini_api_key: Optional[str] = Field(default=None, repr=False)
    llm_model: Optional[str] = Field(default=None)
    llm_base_url: Optional[str] = Field(default=None)
    llm_timeout_seconds: int = Field(default=60, ge=1, le=300)

    # Optional independent secondary semantic provider (Groq OpenAI-compatible API)
    groq_api_key: Optional[str] = Field(default=None, repr=False)
    groq_model: str = Field(default="openai/gpt-oss-120b")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1")
    groq_timeout_seconds: int = Field(default=35, ge=1, le=180)
    semantic_fallback_enabled: bool = Field(default=False)

    max_upload_size_mb: int = Field(default=10, ge=1, le=100)
    review_retention_days: int = Field(default=7, ge=1, le=90)
    review_db_path: Optional[str] = Field(default=None)
    frontend_url: str = Field(default="http://localhost:5173")

    @property
    def resolved_llm_provider(self) -> Optional[str]:
        provider = (self.llm_provider or "").strip().lower()
        return provider or None

    @property
    def resolved_llm_api_key(self) -> Optional[str]:
        """Resolve LLM_API_KEY, falling back to GEMINI_API_KEY if unset."""
        primary = (self.llm_api_key or "").strip()
        if primary:
            return primary
        fallback = (self.gemini_api_key or "").strip()
        return fallback or None

    @property
    def resolved_llm_model(self) -> Optional[str]:
        model = (self.llm_model or "").strip()
        return model or None

    @property
    def ai_provider_configured(self) -> bool:
        """Return True only when provider, API key, and model are all configured."""
        return bool(
            self.resolved_llm_provider
            and self.resolved_llm_api_key
            and self.resolved_llm_model
        )

    @property
    def resolved_groq_api_key(self) -> Optional[str]:
        key = (self.groq_api_key or "").strip()
        return key or None

    @property
    def resolved_groq_model(self) -> Optional[str]:
        model = (self.groq_model or "").strip()
        return model or None

    @property
    def resolved_groq_base_url(self) -> str:
        return (self.groq_base_url or "https://api.groq.com/openai/v1").strip().rstrip("/")

    @property
    def semantic_fallback_configured(self) -> bool:
        """True only when fallback is explicitly enabled and Groq key + model are set."""
        return bool(
            self.semantic_fallback_enabled
            and self.resolved_groq_api_key
            and self.resolved_groq_model
        )

    @property
    def sample_contract_path(self) -> Path:
        return DATA_DIR / "sample_contract.txt"

    @property
    def default_playbook_path(self) -> Path:
        return DATA_DIR / "default_playbook.json"

    @property
    def resolved_review_db_path(self) -> Path:
        if self.review_db_path and self.review_db_path.strip():
            return Path(self.review_db_path.strip())
        # Stored outside any publicly served directory.
        return BACKEND_DIR / ".data" / "clauselens.db"

    @property
    def frontend_dist_dir(self) -> Path:
        return BACKEND_DIR.parent / "frontend" / "dist"


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
