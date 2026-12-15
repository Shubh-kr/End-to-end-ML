"""Auth service settings, read from the environment only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The one scope the model service checks. Kept as a list so a later scope needs no format change.
KNOWN_SCOPES = frozenset({"predict"})
ARGON2ID_PREFIX = "$argon2id$"


class DemoUser(BaseModel):
    """One demo account: an Argon2id hash (never a password) and the scopes it may ask for."""

    model_config = {"extra": "forbid"}

    password_hash: SecretStr
    scopes: list[str] = Field(default_factory=lambda: ["predict"], min_length=1)

    @field_validator("password_hash")
    @classmethod
    def _argon2id_only(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(ARGON2ID_PREFIX):
            raise ValueError("must be an Argon2id hash from `readmission-auth hash-password`")
        return value

    @field_validator("scopes")
    @classmethod
    def _known_scopes(cls, value: list[str]) -> list[str]:
        unknown = set(value) - KNOWN_SCOPES
        if unknown:
            raise ValueError(f"unknown scopes: {sorted(unknown)}")
        return sorted(set(value))


def _comma_list(value: Any) -> Any:
    """Accept ``a,b`` as well as a JSON list for list settings."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            return json.loads(text)
        return [item.strip() for item in text.split(",") if item.strip()]
    return value


class AuthSettings(BaseSettings):
    """Every value comes from an environment variable of the same name in upper case.

    The signing key comes from ``AUTH_SIGNING_KEY`` (PEM text, with real line breaks or ``\\n``)
    or ``AUTH_SIGNING_KEY_PATH`` (a PEM file), never from the repository.
    """

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    auth_signing_key: SecretStr | None = None
    auth_signing_key_path: Path | None = None
    auth_demo_users: dict[str, DemoUser] = Field(default_factory=dict)
    auth_token_ttl_minutes: int = Field(default=15, ge=1, le=60)
    auth_issuer: str = "readmission-risk-auth"
    auth_audience: str = "readmission-risk-api"
    auth_token_rate_limit: str = "5/minute"  # noqa: S105 (a rate, not a secret)
    host: str = "127.0.0.1"
    port: int = 8001
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    forwarded_allow_ips: str = "127.0.0.1"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        return _comma_list(value)

    @field_validator("auth_demo_users")
    @classmethod
    def _user_names(cls, value: dict[str, DemoUser]) -> dict[str, DemoUser]:
        for name in value:
            if not (1 <= len(name) <= 64) or not name.replace("-", "").replace("_", "").isalnum():
                raise ValueError(f"bad user name {name!r}: use 1-64 letters, digits, - or _")
        return value

    @model_validator(mode="after")
    def _one_key_source(self) -> AuthSettings:
        if (self.auth_signing_key is None) == (self.auth_signing_key_path is None):
            raise ValueError("set exactly one of AUTH_SIGNING_KEY or AUTH_SIGNING_KEY_PATH")
        return self

    def signing_key_pem(self) -> bytes:
        if self.auth_signing_key is not None:
            # A host's settings page may only take one line, so "\n" is read as a line break.
            return self.auth_signing_key.get_secret_value().replace("\\n", "\n").encode()
        assert self.auth_signing_key_path is not None  # noqa: S101 (checked by the validator)
        return self.auth_signing_key_path.read_bytes()
