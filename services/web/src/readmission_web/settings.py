"""Web app settings, read from the environment (or a .env file) only."""

from __future__ import annotations

from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_BATCH_ROWS = 1000
"""The model service scores at most this many rows per batch request."""


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    auth_url: AnyHttpUrl = Field(description="Base address of the auth service.")
    model_url: AnyHttpUrl = Field(description="Base address of the model service.")
    report_url: AnyHttpUrl = AnyHttpUrl("https://shubh-kr.github.io/readmission-risk-ml/")
    api_docs_url: AnyHttpUrl = AnyHttpUrl("https://shubh-kr.github.io/readmission-risk-ml/api/")
    releases_url: AnyHttpUrl = AnyHttpUrl(
        "https://github.com/Shubh-kr/readmission-risk-ml/releases"
    )
    request_timeout_seconds: float = Field(default=30, gt=0, le=120)
    max_csv_rows: int = Field(default=MAX_BATCH_ROWS, ge=1, le=MAX_BATCH_ROWS)
    sign_in_attempts: int = Field(default=5, ge=1, le=20)
    sign_in_lockout_seconds: int = Field(default=60, ge=1, le=3600)

    host: str = "127.0.0.1"
    port: int = Field(default=8501, ge=1, le=65535)

    @field_validator("auth_url", "model_url")
    @classmethod
    def _no_credentials_or_query(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password or value.query or value.fragment:
            raise ValueError("give the service's base address only, with no user, query or #part")
        return value


def base(url: AnyHttpUrl) -> str:
    """The address as text with no trailing slash, ready to join a path onto."""
    return str(url).rstrip("/")
