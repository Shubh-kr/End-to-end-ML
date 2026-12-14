"""Model service settings, read from the environment only."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every value has a safe default for local runs. The Docker image sets the paths."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", protected_namespaces=())

    model_path: Path = Path("artifacts/model.skops")
    metrics_path: Path = Path("artifacts/metrics.json")
    model_version: str = "local"
    host: str = "127.0.0.1"
    port: int = 8000
    explain_top_k: int = 10
