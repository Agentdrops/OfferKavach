"""Settings from environment variables. Local defaults need no cloud account."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "change-me-in-prod"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["local", "test", "prod"] = "local"
    database_url: str = "postgresql+psycopg://offerkavach:offerkavach@localhost:5432/offerkavach"
    public_api_base_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:3000"

    # auth
    jwt_secret: str = _DEV_JWT_SECRET
    jwt_ttl_minutes: int = 720

    # web intelligence
    web_provider: Literal["fake", "contextdev"] = "fake"
    contextdev_api_key: str = ""
    contextdev_base_url: str = "https://api.context.dev"

    # queue
    queue_backend: Literal["memory", "sqs"] = "memory"
    sqs_queue_url: str = ""
    # How long a received job stays hidden from other workers. Must match the queue's own
    # setting and be longer than the longest investigation.
    sqs_visibility_timeout_seconds: int = 900

    # email
    email_backend: Literal["console", "ses"] = "console"
    email_from: str = "alerts@offerkavach.local"

    # storage
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_dir: str = ".data/storage"
    s3_bucket: str = ""

    aws_region: str = "ap-south-1"

    # agent
    agent_model: str = "anthropic:claude-sonnet-5-6"
    agent_checkpointer: Literal["memory", "postgres"] = "memory"

    # rules
    rules_window_days: int = 90
    rules_min_coverage: int = 3

    def require_api_secrets(self) -> None:
        """Called when the API starts. The worker never signs or reads tokens and is not given
        JWT_SECRET, so this must not run for every process that loads settings."""
        if self.env == "prod" and (self.jwt_secret == _DEV_JWT_SECRET or len(self.jwt_secret) < 32):
            raise ValueError("JWT_SECRET must be set to a random value of 32+ characters in prod")

    @model_validator(mode="after")
    def _no_demo_model_in_prod(self) -> Settings:
        if self.env == "prod" and self.agent_model == "demo":
            raise ValueError("AGENT_MODEL=demo is an offline stand-in and cannot be used in prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
