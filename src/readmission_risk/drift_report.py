"""Build the weekly drift page: ``readmission-risk drift``."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from jinja2 import Environment, select_autoescape

from readmission_risk import monitor
from readmission_risk.report import _BLUE, _GRAY, _ORANGE, _png

DRIFT_PAGE = "index.html"
DRIFT_JSON = "drift.json"
_RED = "#c23b22"
_STATUS_COLOR = {"stable": _GRAY, "moderate": _ORANGE, "major": _RED}


def _psi_chart(table: list[dict[str, Any]], title: str, top: int = 15) -> str:
    rows = table[:top][::-1]
    height = 0.32 * len(rows) + 1.2
    fig, ax = plt.subplots(figsize=(6.4, height))
    ax.barh(
        [r["column"] for r in rows],
        [r["psi"] for r in rows],
        color=[_STATUS_COLOR[r["status"]] for r in rows],
        height=0.62,
    )
    ax.axvline(monitor.STABLE, color=_ORANGE, ls="--", lw=1, label="0.10 moderate")
    ax.axvline(monitor.MAJOR, color=_RED, ls="--", lw=1, label="0.25 major")
    ax.set(xlabel="Population stability index (PSI)", title=title)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    return _png(fig)


def _score_chart(ref: np.ndarray, cur: np.ndarray, threshold: float, title: str) -> str:
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    low = min(float(ref.min()), float(cur.min()), threshold) * 0.98
    high = max(float(ref.max()), float(cur.max()), threshold) * 1.02
    bins = np.linspace(low, high, 40)
    ax.hist(ref, bins=bins, density=True, color=_GRAY, alpha=0.55, label="Training rows")
    ax.hist(cur, bins=bins, density=True, histtype="step", lw=2, color=_BLUE, label="This batch")
    ax.axvline(threshold, color=_ORANGE, ls="--", lw=1, label=f"Threshold {threshold:.2f}")
    ax.set(xlabel="Predicted 30-day readmission risk", ylabel="Share of rows", title=title)
    ax.set_yticks([])
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8)
    return _png(fig)


def _section(
    reference: pd.DataFrame,
    batch: pd.DataFrame,
    ref_scores: np.ndarray,
    model: Any,
    threshold: float,
    label: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    scores = monitor.score(model, batch)
    table = monitor.drift_table(reference, batch, ref_scores, scores)
    data = {
        "rows": len(batch),
        "summary": monitor.summarize(table, scores, threshold),
        "table": table,
    }
    charts = {
        "psi": _psi_chart(table, f"Largest shifts, {label}"),
        "scores": _score_chart(ref_scores, scores, threshold, f"Risk scores, {label}"),
    }
    return data, charts


def build_drift(
    frame: pd.DataFrame,
    model: Any,
    metrics: dict[str, Any],
    out_dir: Path,
    week: str | None = None,
    batch_size: int = 2000,
    model_version: str | None = None,
) -> dict[str, Any]:
    """Compare this week's batch with the training rows and write the page and its JSON."""
    run = metrics.get("run", {})
    frames = monitor.rebuild_split(frame, seed=int(run.get("seed", 42)), sample=run.get("sample"))
    monitor.check_split(frames, metrics)
    week = week or monitor.iso_week()
    threshold = float(metrics["test_at_threshold"]["threshold"])

    reference = frames.reference
    ref_scores = monitor.score(model, reference)
    batch = monitor.weekly_batch(frames.pool, week, batch_size)
    weekly, weekly_charts = _section(reference, batch, ref_scores, model, threshold, week)
    shifted = monitor.simulate_shift(batch)
    simulated, simulated_charts = _section(
        reference, shifted, ref_scores, model, threshold, "SIMULATED shift"
    )

    data = {
        "week": week,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model_version": model_version,
        "reference_rows": len(reference),
        "pool_rows": len(frames.pool),
        "threshold": threshold,
        "psi_bands": {"stable_below": monitor.STABLE, "major_from": monitor.MAJOR},
        "weekly": weekly,
        "simulated_shift": simulated,
    }
    env = Environment(
        autoescape=select_autoescape(default=True), trim_blocks=True, lstrip_blocks=True
    )
    template = (resources.files("readmission_risk") / "templates" / "drift.html.j2").read_text()
    html = env.from_string(template).render(
        d=data, charts={"weekly": weekly_charts, "simulated": simulated_charts}
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / DRIFT_JSON).write_text(json.dumps(data, indent=2) + "\n")
    (out_dir / DRIFT_PAGE).write_text(html)
    return data
