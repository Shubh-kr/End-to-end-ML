"""Model service settings, read from the environment only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Every value comes from an environment variable of the same name in upper case.

    Token checks are on unless ``AUTH_DISABLED=true``, which is meant for a model service that
    only you can reach. With checks on, ``AUTH_JWKS_URL`` must point at the auth service.
    """

    model_config = SettingsConfigDict(env_file=None, extra="ignore", protected_namespaces=())

    model_path: Path = Path("artifacts/model.skops")
    metrics_path: Path = Path("artifacts/metrics.json")
    model_version: str = "local"
    host: str = "127.0.0.1"
    port: int = 8000
    explain_top_k: int = 10

    auth_disabled: bool = False
    auth_jwks_url: str | None = None
    auth_issuer: str = "readmission-risk-auth"
    auth_audience: str = "readmission-risk-api"
    auth_jwks_cache_seconds: int = Field(default=300, ge=10, le=86_400)
    rate_limit: str = "60/minute"
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    forwarded_allow_ips: str = "127.0.0.1"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _jwks_unless_disabled(self) -> Settings:
        if not self.auth_disabled and not self.auth_jwks_url:
            raise ValueError(
                "set AUTH_JWKS_URL to the auth service's /.well-known/jwks.json, "
                "or AUTH_DISABLED=true for a service only you can reach"
            )
        return self
