from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "LoanOptima"
    environment: str = "development"
    api_prefix: str = "/api/v1"

    database_url: str = "sqlite:///./loanoptima.sqlite3"
    db_echo: bool = False

    # No usable default: the app refuses to start in production without a real secret.
    jwt_secret: str = Field(default="dev-only-insecure-secret-change-me", min_length=16)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 15  # access tokens are short-lived; sessions continue via refresh tokens
    refresh_token_days: int = 14
    password_hash_iterations: int = 390_000

    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://localhost:8080"]
    log_level: str = "INFO"
    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 20
    # Shared rate-limit counters across workers/replicas; in-process counters when unset.
    redis_url: str | None = None

    model_dir: Path = REPO_ROOT / "ml" / "models"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            if value.strip().startswith("["):
                return json.loads(value)
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    def validate_for_runtime(self) -> None:
        if self.environment == "production" and self.jwt_secret.startswith("dev-only"):
            raise RuntimeError("JWT_SECRET must be set in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
