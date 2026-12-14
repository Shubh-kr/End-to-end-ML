"""Train, tune, calibrate and evaluate the readmission model."""

from __future__ import annotations

import json
import logging
import os
import platform
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import optuna
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_recall_curve,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold, cross_val_score

from readmission_risk import __version__
from readmission_risk.cohort import build_cohort
from readmission_risk.features import build_pipeline
from readmission_risk.modelio import save_model
from readmission_risk.schema import validate_raw
from readmission_risk.split import assert_no_group_overlap, patient_split, sample_patients

log = logging.getLogger(__name__)

MODEL_FILENAME = "model.skops"
METRICS_FILENAME = "metrics.json"


@dataclass(frozen=True)
class TrainConfig:
    seed: int = 42
    trials: int = 25
    cv_folds: int = 3
    test_size: float = 0.2
    calibration_size: float = 0.2
    sample: float | None = None
    out_dir: Path = Path("artifacts")
    use_mlflow: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


def _test_metrics(y_true: np.ndarray, proba: np.ndarray) -> dict[str, float]:
    return {
        "roc_auc": round(float(roc_auc_score(y_true, proba)), 4),
        "average_precision": round(float(average_precision_score(y_true, proba)), 4),
        "brier": round(float(brier_score_loss(y_true, proba)), 4),
        "log_loss": round(float(log_loss(y_true, proba)), 4),
    }


def _search_space(trial: optuna.Trial) -> dict[str, Any]:
    return {
        "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.3, log=True),
        "max_leaf_nodes": trial.suggest_int("max_leaf_nodes", 8, 64, log=True),
        "min_samples_leaf": trial.suggest_int("min_samples_leaf", 20, 400, log=True),
        "l2_regularization": trial.suggest_float("l2_regularization", 1e-3, 10.0, log=True),
        "max_iter": trial.suggest_int("max_iter", 100, 400, step=50),
    }


@dataclass
class TrainResult:
    """Everything a run produced, kept in memory for the report."""

    metrics: dict[str, Any]
    model: Any
    uncalibrated: Any
    baseline: Any
    X_test: pd.DataFrame
    y_test: np.ndarray
    threshold: float


def choose_threshold(y_true: np.ndarray, proba: np.ndarray) -> float:
    """Probability cut-off that maximises F1. Called on the calibration split, never on test."""
    precision, recall, thresholds = precision_recall_curve(y_true, proba)
    f1 = 2 * precision[:-1] * recall[:-1] / np.clip(precision[:-1] + recall[:-1], 1e-12, None)
    return float(thresholds[int(np.argmax(f1))])


def threshold_metrics(y_true: np.ndarray, proba: np.ndarray, threshold: float) -> dict[str, Any]:
    flagged = proba >= threshold
    tp = int(np.sum(flagged & (y_true == 1)))
    fp = int(np.sum(flagged & (y_true == 0)))
    fn = int(np.sum(~flagged & (y_true == 1)))
    tn = int(np.sum(~flagged & (y_true == 0)))
    return {
        "threshold": round(threshold, 4),
        "flagged_rate": round(float(flagged.mean()), 4),
        "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
        "recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
        "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


def train(df: pd.DataFrame, config: TrainConfig, data_sha256: str | None = None) -> TrainResult:
    """Run the full training flow on a raw encounter table and write the model and metrics."""
    validate_raw(df)
    cohort = build_cohort(df)
    X, y, groups = cohort.X, cohort.y, cohort.groups

    if config.sample is not None:
        keep = sample_patients(groups, config.sample, config.seed)
        X, y, groups = X.iloc[keep], y.iloc[keep], groups.iloc[keep]
        X, y, groups = (s.reset_index(drop=True) for s in (X, y, groups))

    train_idx, test_idx = patient_split(groups, y, config.test_size, config.seed)
    X_dev, y_dev, g_dev = X.iloc[train_idx], y.iloc[train_idx], groups.iloc[train_idx]
    X_test, y_test = X.iloc[test_idx], y.iloc[test_idx].to_numpy()

    fit_idx, cal_idx = patient_split(g_dev, y_dev, config.calibration_size, config.seed + 1)
    X_fit, y_fit, g_fit = X_dev.iloc[fit_idx], y_dev.iloc[fit_idx], g_dev.iloc[fit_idx]
    X_cal, y_cal, g_cal = X_dev.iloc[cal_idx], y_dev.iloc[cal_idx], g_dev.iloc[cal_idx]
    assert_no_group_overlap(g_fit, g_cal)
    assert_no_group_overlap(g_fit, groups.iloc[test_idx])
    assert_no_group_overlap(g_cal, groups.iloc[test_idx])

    cv = StratifiedGroupKFold(n_splits=config.cv_folds, shuffle=True, random_state=config.seed)
    folds = list(cv.split(X_fit, y_fit, g_fit))

    def cv_auc(model: str, params: dict[str, Any] | None = None) -> float:
        pipe = build_pipeline(model, config.seed, params)  # type: ignore[arg-type]
        return float(np.mean(cross_val_score(pipe, X_fit, y_fit, cv=folds, scoring="roc_auc")))

    baseline_cv_auc = cv_auc("lr")
    log.info("Logistic regression baseline CV ROC AUC: %.4f", baseline_cv_auc)

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(
        direction="maximize", sampler=optuna.samplers.TPESampler(seed=config.seed)
    )
    study.optimize(lambda trial: cv_auc("hgb", _search_space(trial)), n_trials=config.trials)
    best_params = study.best_params
    log.info("Gradient boosting best CV ROC AUC: %.4f", study.best_value)

    model = build_pipeline("hgb", config.seed, best_params).fit(X_fit, y_fit)
    calibrated = CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid")
    calibrated.fit(X_cal, y_cal)
    baseline = build_pipeline("lr", config.seed).fit(X_fit, y_fit)
    threshold = choose_threshold(y_cal.to_numpy(), calibrated.predict_proba(X_cal)[:, 1])
    test_proba = calibrated.predict_proba(X_test)[:, 1]

    metrics: dict[str, Any] = {
        "model": {
            "name": "HistGradientBoostingClassifier, sigmoid-calibrated",
            "params": best_params,
            "cv_roc_auc": round(study.best_value, 4),
        },
        "baseline": {
            "name": "LogisticRegression",
            "cv_roc_auc": round(baseline_cv_auc, 4),
            "test": _test_metrics(y_test, baseline.predict_proba(X_test)[:, 1]),
        },
        "beats_baseline": bool(study.best_value > baseline_cv_auc),
        "test": _test_metrics(y_test, test_proba),
        "test_at_threshold": {
            "chosen_on": "calibration split, highest F1",
            **threshold_metrics(y_test, test_proba, threshold),
        },
        "test_uncalibrated": _test_metrics(y_test, model.predict_proba(X_test)[:, 1]),
        "cohort": cohort.summary,
        "splits": {
            "fit_rows": len(X_fit),
            "calibration_rows": len(X_cal),
            "test_rows": len(X_test),
            "test_positive_rate": round(float(y_test.mean()), 4),
            "cv_folds": config.cv_folds,
        },
        "run": {
            "seed": config.seed,
            "trials": config.trials,
            "sample": config.sample,
            "data_sha256": data_sha256,
            "package_version": __version__,
            "sklearn_version": sklearn.__version__,
            "python_version": platform.python_version(),
            "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
            **config.extra,
        },
    }

    config.out_dir.mkdir(parents=True, exist_ok=True)
    model_path = save_model(calibrated, config.out_dir / MODEL_FILENAME)
    metrics_path = config.out_dir / METRICS_FILENAME
    metrics_path.write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    if config.use_mlflow:
        _log_to_mlflow(metrics, config, model_path, metrics_path)
    return TrainResult(
        metrics=metrics,
        model=calibrated,
        uncalibrated=model,
        baseline=baseline,
        X_test=X_test,
        y_test=y_test,
        threshold=threshold,
    )


def _log_to_mlflow(
    metrics: dict[str, Any], config: TrainConfig, model_path: Path, metrics_path: Path
) -> None:
    import mlflow  # imported lazily: it is slow to import and optional at run time

    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment("readmission-risk")
    with mlflow.start_run():
        mlflow.log_params({f"hgb.{k}": v for k, v in metrics["model"]["params"].items()})
        mlflow.log_params(
            {k: v for k, v in asdict(config).items() if k not in {"out_dir", "extra"}}
        )
        mlflow.log_metric("cv_roc_auc", metrics["model"]["cv_roc_auc"])
        mlflow.log_metric("baseline_cv_roc_auc", metrics["baseline"]["cv_roc_auc"])
        mlflow.log_metrics({f"test_{k}": v for k, v in metrics["test"].items()})
        mlflow.log_artifact(str(metrics_path))
        mlflow.log_artifact(str(model_path))
