"""Loads a released model once and turns validated encounters into scores and explanations."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import shap
import sklearn
from sklearn.pipeline import Pipeline

from readmission_risk.api.schemas import Encounter
from readmission_risk.config import AGE_COLUMN, FEATURE_COLUMNS
from readmission_risk.explain import model_inputs, shap_values, sum_by_source
from readmission_risk.modelio import load_model

log = logging.getLogger(__name__)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def encounters_frame(encounters: list[Encounter]) -> pd.DataFrame:
    """One row per encounter, with the raw column names and order the pipeline was trained on."""
    rows = [encounter.model_dump(by_alias=True) for encounter in encounters]
    return pd.DataFrame(rows, columns=list(FEATURE_COLUMNS))


def _plain(value: Any) -> str | int | float | None:
    """A JSON-friendly copy of one feature value."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


@dataclass
class ModelService:
    """A calibrated model with its threshold and run facts. Built once at startup."""

    model: Any
    metrics: dict[str, Any]
    version: str
    model_sha256: str

    def __post_init__(self) -> None:
        self.threshold = float(self.metrics["test_at_threshold"]["threshold"])
        self.pipeline: Pipeline = self.model.estimator.estimator
        self.inputs = model_inputs(self.pipeline)
        self.explainer = shap.TreeExplainer(self.pipeline[-1])

    @classmethod
    def from_files(cls, model_path: Path, metrics_path: Path, version: str) -> ModelService:
        model = load_model(model_path)
        metrics = json.loads(metrics_path.read_text())
        trained_with = metrics.get("run", {}).get("sklearn_version")
        if trained_with and trained_with != sklearn.__version__:
            log.warning(
                "Model was trained with scikit-learn %s but %s is installed",
                trained_with,
                sklearn.__version__,
            )
        return cls(model=model, metrics=metrics, version=version, model_sha256=_sha256(model_path))

    def predict(self, encounters: list[Encounter]) -> list[tuple[float, bool]]:
        proba = self.model.predict_proba(encounters_frame(encounters))[:, 1]
        return [(float(p), bool(p >= self.threshold)) for p in proba]

    def explain(self, encounter: Encounter, top_k: int) -> dict[str, Any]:
        X = encounters_frame([encounter])
        probability, flagged = self.predict([encounter])[0]
        by_column = sum_by_source(shap_values(self.pipeline, self.explainer, X), self.inputs)
        row = by_column.iloc[0]
        top = row.reindex(row.abs().sort_values(ascending=False).index).head(top_k)

        seen = self.pipeline.named_steps["features"].transform(X).iloc[0]
        contributions = []
        for feature, value in top.items():
            if feature == "age_bracket":
                shown = X[AGE_COLUMN].iloc[0]
            elif feature in X.columns:
                shown = X[feature].iloc[0]
            else:
                shown = seen.get(feature)
            contributions.append(
                {"feature": feature, "value": _plain(shown), "contribution": float(value)}
            )
        base = np.asarray(self.explainer.expected_value, dtype=float).reshape(-1)[-1]
        return {
            "probability": probability,
            "flagged": flagged,
            "threshold": self.threshold,
            "model_version": self.version,
            "base_value": float(base),
            "contributions": contributions,
        }

    def info(self) -> dict[str, Any]:
        run = self.metrics.get("run", {})
        return {
            "model_version": self.version,
            "model_sha256": self.model_sha256,
            "name": self.metrics.get("model", {}).get("name", "unknown"),
            "threshold": self.threshold,
            "trained_at": run.get("trained_at"),
            "sklearn_version": run.get("sklearn_version"),
            "data_sha256": run.get("data_sha256"),
            "test_metrics": self.metrics.get("test", {}),
            "test_at_threshold": self.metrics.get("test_at_threshold", {}),
            "top_features": self.metrics.get("top_features", []),
        }
