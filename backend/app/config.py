"""Application configuration with PostgreSQL + automatic SQLite fallback."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Claude Enterprise Knowledge Workflow"
    api_prefix: str = "/api/v1"
    environment: Literal["development", "test", "production"] = "development"

    # Database: PostgreSQL in production/docker; falls back to local SQLite in dev/test
    database_url: str | None = None
    sqlite_fallback_path: str = "./data/knowledge_workflow.db"

    # JWT Authentication
    jwt_secret_key: str = "dev-enterprise-knowledge-workflow-secret-change-in-prod-32b"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 480

    # LLM Provider configuration (single config toggle)
    llm_provider: Literal["anthropic", "bedrock", "local"] = "anthropic"
    enable_prompt_caching: bool = True

    # Native Anthropic Messages API
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-4-20250514"

    # AWS Bedrock Runtime Converse API
    aws_region: str = "us-east-1"
    aws_profile: str | None = None
    bedrock_model_id: str = "us.anthropic.claude-sonnet-4-20250514-v1:0"
    allow_live_bedrock: bool = False

    # Resilience / Circuit Breaker defaults
    provider_max_retries: int = 3
    provider_base_backoff_sec: float = 0.25
    provider_circuit_failure_threshold: int = 3
    provider_circuit_recovery_sec: float = 30.0

    # Claude Sonnet 4 pricing (USD per 1M tokens)
    price_input_per_1m: float = 3.00
    price_cache_write_per_1m: float = 3.75
    price_cache_read_per_1m: float = 0.30
    price_output_per_1m: float = 15.00

    # CORS
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.sqlite_fallback_path}"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
