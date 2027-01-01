"""Settings from environment variables. Local defaults need no cloud account."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "change-me-in-prod"

# The worker leases an investigation for the visibility timeout minus 60 seconds, and never for
# less than 60 (worker.handlers). 120 is the smallest timeout for which that lease still ends a
# full minute before SQS redelivers the job; below it the margin shrinks, and below 60 the job
# comes back while the lease is still held, is put back every 30 seconds, and can take over an
# investigation that is still running. 43200 (12 hours) is the most SQS accepts.
MIN_SQS_VISIBILITY_TIMEOUT_SECONDS = 120
MAX_SQS_VISIBILITY_TIMEOUT_SECONDS = 43200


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
    # setting and be longer than the longest investigation. 120 to 43200; checked below.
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

    @field_validator("sqs_visibility_timeout_seconds")
    @classmethod
    def _visibility_timeout_in_range(cls, value: int) -> int:
        low, high = MIN_SQS_VISIBILITY_TIMEOUT_SECONDS, MAX_SQS_VISIBILITY_TIMEOUT_SECONDS
        if not low <= value <= high:
            raise ValueError(
                f"SQS_VISIBILITY_TIMEOUT_SECONDS must be a whole number from {low} to {high}, "
                f"got {value}. The worker holds an investigation for this value minus 60 seconds "
                f"(at least 60), so below {low} a redelivered job can collide with an "
                f"investigation that is still running; {high} is the SQS maximum."
            )
        return value

    @model_validator(mode="after")
    def _no_demo_model_in_prod(self) -> Settings:
        if self.env == "prod" and self.agent_model == "demo":
            raise ValueError("AGENT_MODEL=demo is an offline stand-in and cannot be used in prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
