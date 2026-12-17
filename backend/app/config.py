"""Environment-based application configuration (pydantic-settings)."""

from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables / `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application ---
    app_name: str = "Hospital AI Assistant"
    hospital_name: str = "CityCare Multispeciality Hospital (Demo)"
    environment: str = "development"  # development | testing | production
    debug: bool = True
    api_prefix: str = "/api/v1"
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"

    # --- Security ---
    secret_key: str = "dev-only-insecure-secret-key-change-me"
    access_token_expire_minutes: int = 720
    jwt_algorithm: str = "HS256"

    # --- CORS ---
    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"

    # --- Database ---
    database_url: str = "sqlite:///./data/hospital.db"

    # --- Seed accounts (sample/test data) ---
    admin_email: str = "admin@hospital.example"
    admin_password: str = "ChangeMe_Admin123!"
    seed_demo_user: bool = True
    demo_email: str = "demo@patient.example"
    demo_password: str = "ChangeMe_Demo123!"

    # --- LLM ---
    llm_provider: str = "auto"  # auto | openai | offline
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_max_tokens: int = 1024
    llm_temperature: float = 0.2
    llm_timeout_seconds: float = 30.0
    agent_max_steps: int = 6

    # --- Embeddings ---
    embedding_provider: str = "auto"  # auto | openai | hashing
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 384  # used by the local hashing embedder

    # --- Vector store ---
    vector_store: str = "auto"  # auto | chroma | memory
    chroma_persist_dir: str = "./data/chroma"
    chroma_collection: str = "hospital_knowledge_v1"
    retrieval_top_k: int = 4

    # --- Rate limiting ---
    rate_limit_chat_per_minute: int = 30
    rate_limit_auth_per_minute: int = 10

    # --- Frontend ---
    backend_url: str = "http://localhost:8000"

    # ---------------- validators ----------------
    @field_validator("environment")
    @classmethod
    def _validate_environment(cls, v: str) -> str:
        allowed = {"development", "testing", "production"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"ENVIRONMENT must be one of {allowed}")
        return v

    @field_validator("llm_provider", "embedding_provider", "vector_store")
    @classmethod
    def _validate_choice(cls, v: str) -> str:
        return v.lower().strip()

    # ---------------- derived helpers ----------------
    @property
    def cors_origins_list(self) -> List[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["*"]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_testing(self) -> bool:
        return self.environment == "testing"

    @property
    def llm_configured(self) -> bool:
        """True when a real LLM API key is available."""
        return bool(self.llm_api_key.strip())

    @property
    def uses_offline_llm(self) -> bool:
        if self.llm_provider == "offline":
            return True
        if self.llm_provider == "openai":
            return False
        return not self.llm_configured  # auto

    def validate_for_startup(self) -> None:
        """Fail fast on dangerous production misconfiguration."""
        if self.is_production:
            if "change-me" in self.secret_key or len(self.secret_key) < 32:
                raise RuntimeError(
                    "SECRET_KEY must be set to a strong random value in production "
                    "(generate with: python -c \"import secrets; print(secrets.token_urlsafe(48))\")"
                )
            if not self.database_url.startswith(("postgresql://", "postgresql+psycopg2://")):
                raise RuntimeError("DATABASE_URL must point at PostgreSQL in production")
            if self.cors_origins_list == ["*"]:
                raise RuntimeError("CORS_ORIGINS must not be '*' in production")


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton (dependency-injection entry point)."""
    return Settings()


def clear_settings_cache() -> None:
    """Reset cached settings (used by tests)."""
    get_settings.cache_clear()
