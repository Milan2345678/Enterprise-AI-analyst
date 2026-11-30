"""Application settings loaded from environment variables."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Validated runtime configuration."""

    app_name: str = "Enterprise AI Analyst"
    use_mock_llm: bool = True
    llm_provider: Literal["mock", "openai"] | None = None
    data_mode: Literal["sample", "live"] = "sample"
    openai_api_key: SecretStr | None = None
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = Field(default=0.0, ge=0, le=2)
    llm_max_tokens: int = Field(default=1200, ge=1, le=16000)
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=180)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_fallback_to_mock: bool = False
    llm_estimated_cost_per_1k_tokens: float = Field(default=0.00015, ge=0)
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://analyst_reader@localhost:5432/retail_analytics"
    )
    database_admin_url: SecretStr | None = None
    history_database_url: SecretStr | None = None
    cors_origins: list[str] = ["http://localhost:5173"]
    request_rate_limit_per_minute: int = Field(default=30, ge=1, le=10000)
    statement_timeout_ms: int = Field(default=5000, gt=0)
    query_max_rows: int = Field(default=500, gt=0)
    query_max_length: int = Field(default=4000, gt=0)
    query_max_ast_nodes: int = Field(default=600, gt=0)
    query_max_nesting_depth: int = Field(default=8, gt=0)
    query_max_joins: int = Field(default=8, gt=0)
    query_max_offset: int = Field(default=1000, ge=0)
    query_max_result_bytes: int = Field(default=1000000, gt=2)
    query_max_cell_length: int = Field(default=4096, gt=0)
    log_level: str = "INFO"
    redis_url: str | None = None
    seed_mode: Literal["if_empty", "off", "reset"] = "if_empty"
    allow_demo_reset: bool = False
    seed_target_db: str = "retail_analytics"
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    @field_validator("llm_provider", mode="before")
    @classmethod
    def empty_provider_uses_legacy_setting(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def effective_llm_provider(self) -> Literal["mock", "openai"]:
        """Resolve the explicit provider, falling back to the legacy toggle."""
        if self.llm_provider is not None:
            return self.llm_provider
        return "mock" if self.use_mock_llm else "openai"

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
