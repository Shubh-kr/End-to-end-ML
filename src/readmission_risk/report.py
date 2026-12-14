"""Build the HTML run report and the model card from a finished training run."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
from importlib import resources
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from jinja2 import Environment, select_autoescape
from sklearn.calibration import calibration_curve
from sklearn.metrics import precision_recall_curve, roc_curve

from readmission_risk.cohort import build_cohort
from readmission_risk.config import DISCHARGE_NAMES
from readmission_risk.explain import mean_abs_shap
from readmission_risk.fairness import MIN_GROUP_ROWS, slice_table
from readmission_risk.leaky import leaky_auc
from readmission_risk.train import METRICS_FILENAME, TrainConfig, TrainResult

REPORT_FILENAME = "report.html"
MODEL_CARD_FILENAME = "model_card.md"

_BLUE, _GRAY, _ORANGE = "#2a6fdb", "#8a8f98", "#d9822b"


def _png(fig: plt.Figure) -> str:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _curves(y: np.ndarray, proba: np.ndarray, baseline: np.ndarray, threshold: float) -> dict:
    fig, ax = plt.subplots(figsize=(4.6, 4))
    for scores, label, color in (
        (proba, "Gradient boosting", _BLUE),
        (baseline, "Baseline", _GRAY),
    ):
        fpr, tpr, _ = roc_curve(y, scores)
        ax.plot(fpr, tpr, color=color, label=label, lw=2)
    ax.plot([0, 1], [0, 1], ls=":", color="#bbb", lw=1)
    ax.set(xlabel="False positive rate", ylabel="True positive rate", title="ROC curve")
    ax.legend(frameon=False, loc="lower right")
    roc = _png(fig)

    fig, ax = plt.subplots(figsize=(4.6, 4))
    for scores, label, color in (
        (proba, "Gradient boosting", _BLUE),
        (baseline, "Baseline", _GRAY),
    ):
        precision, recall, _ = precision_recall_curve(y, scores)
        ax.plot(recall, precision, color=color, label=label, lw=2)
    ax.axhline(y.mean(), ls=":", color="#bbb", lw=1)
    ax.set(xlabel="Recall", ylabel="Precision", title="Precision-recall curve")
    ax.legend(frameon=False, loc="upper right")
    pr = _png(fig)

    fig, ax = plt.subplots(figsize=(4.6, 4))
    observed, predicted = calibration_curve(y, proba, n_bins=10, strategy="quantile")
    limit = float(max(predicted.max(), observed.max()))
    ax.plot([0, limit], [0, limit], ls=":", color="#bbb", lw=1)
    ax.plot(predicted, observed, marker="o", color=_BLUE, lw=2)
    ax.axvline(threshold, color=_ORANGE, lw=1, ls="--", label=f"Threshold {threshold:.2f}")
    ax.set(xlabel="Mean predicted risk", ylabel="Observed readmission rate", title="Calibration")
    ax.legend(frameon=False, loc="upper left")
    calibration = _png(fig)
    return {"roc": roc, "pr": pr, "calibration": calibration}


def _shap_chart(importance: pd.Series, top: int = 15) -> str:
    shown = importance.head(top)[::-1]
    fig, ax = plt.subplots(figsize=(6.2, 0.32 * len(shown) + 0.8))
    ax.barh(shown.index, shown.to_numpy(), color=_BLUE)
    ax.set(xlabel="Mean |SHAP value| (log-odds)", title="What moves the prediction most")
    ax.spines[["top", "right"]].set_visible(False)
    return _png(fig)


def discharge_table(X: pd.DataFrame, y: pd.Series | np.ndarray) -> list[dict]:
    """One row per discharge code: its name, how many encounters, and how many were readmitted.

    Rates for codes with fewer than MIN_GROUP_ROWS encounters are left out as noise.
    """
    frame = pd.DataFrame(
        {"code": pd.to_numeric(X["discharge_disposition_id"]).to_numpy(), "y": np.asarray(y)}
    )
    total = len(frame)
    rows = []
    for code, part in frame.groupby("code", sort=False):
        n = len(part)
        rate = round(float(part["y"].mean()), 4) if n >= MIN_GROUP_ROWS else None
        rows.append(
            {
                "code": int(code),
                "name": DISCHARGE_NAMES.get(int(code), f"Code {int(code)}"),
                "encounters": n,
                "share": round(n / total, 4),
                "readmission_rate": rate,
            }
        )
    return sorted(rows, key=lambda r: r["encounters"], reverse=True)


def _git_sha() -> str | None:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"][:12]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _missing_table(df: pd.DataFrame) -> list[dict]:
    share = df.isna().mean().sort_values(ascending=False)
    return [{"column": col, "missing": round(float(v), 4)} for col, v in share.items() if v > 0]


def build_report(
    result: TrainResult, raw: pd.DataFrame, config: TrainConfig, include_leaky: bool = True
) -> dict[str, Any]:
    """Write report.html and model_card.md next to the model. Returns the report's numbers."""
    metrics = result.metrics
    proba = result.model.predict_proba(result.X_test)[:, 1]
    baseline = result.baseline.predict_proba(result.X_test)[:, 1]

    importance = mean_abs_shap(result.uncalibrated, result.X_test, seed=config.seed)
    fairness = slice_table(result.X_test, result.y_test, proba, result.threshold)
    cohort = build_cohort(raw)
    discharge = discharge_table(cohort.X, cohort.y)
    leaky = None
    if include_leaky:
        leaky = leaky_auc(
            raw, metrics["model"]["params"], config.seed, config.test_size, config.sample
        )
        leaky["safe_roc_auc"] = metrics["test_uncalibrated"]["roc_auc"]
        leaky["gap"] = round(leaky["roc_auc"] - leaky["safe_roc_auc"], 4)

    extra = {
        "fairness": fairness,
        "discharge_codes": discharge,
        "leaky_vs_safe": leaky,
        "top_features": [
            {"column": c, "mean_abs_shap": round(float(v), 4)}
            for c, v in importance.head(15).items()
        ],
    }
    context = {
        "m": metrics,
        "charts": {
            **_curves(result.y_test, proba, baseline, result.threshold),
            "shap": _shap_chart(importance),
        },
        "fairness": fairness,
        "min_group_rows": MIN_GROUP_ROWS,
        "discharge": discharge,
        "cohort_rate": round(float(cohort.y.mean()), 4),
        "leaky": leaky,
        "top_features": extra["top_features"],
        "missing": _missing_table(raw),
        "raw_rows": len(raw),
        "raw_columns": raw.shape[1],
        "git_sha": _git_sha(),
    }
    env = Environment(
        autoescape=select_autoescape(default=True), trim_blocks=True, lstrip_blocks=True
    )
    templates = resources.files("readmission_risk") / "templates"
    html = env.from_string((templates / "report.html.j2").read_text()).render(**context)
    # The model card is Markdown, not HTML, so HTML escaping would corrupt it.
    markdown_env = Environment(autoescape=False, trim_blocks=True, lstrip_blocks=True)  # noqa: S701
    card = markdown_env.from_string((templates / "model_card.md.j2").read_text()).render(**context)

    config.out_dir.mkdir(parents=True, exist_ok=True)
    metrics.update(extra)
    (config.out_dir / METRICS_FILENAME).write_text(
        json.dumps(metrics, indent=2, default=str) + "\n"
    )
    (config.out_dir / REPORT_FILENAME).write_text(html)
    (config.out_dir / MODEL_CARD_FILENAME).write_text(card)
    return extra
