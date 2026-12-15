"""Weekly drift check: compare a batch of encounters with the data the model was trained on.

Drift is measured with the population stability index (PSI) for each model input and for the
model's score. PSI compares how rows fall into bins: deciles of the training data for numbers,
and the training data's most common values (plus "other" and "missing") for categories.

    PSI below 0.1   stable
    0.1 to 0.25     moderate shift, worth a look
    0.25 or more    major shift

The UCI data has no dates, so there is no real "new" data. Each week's batch is a random sample
of the held-out test patients, which come from the same years as the training data; the report
says so. A second section applies a simulated shift to the same batch to show that the check
does catch drift.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from readmission_risk.cohort import build_cohort
from readmission_risk.config import AGE_COLUMN, FEATURE_COLUMNS, NUMERIC_COLUMNS
from readmission_risk.split import assert_no_group_overlap, patient_split, sample_patients

STABLE, MAJOR = 0.1, 0.25
TOP_CATEGORIES = 20
_EPS = 1e-4
_MISSING = "(missing)"
_OTHER = "(other)"

# Number-like columns get decile bins; everything else is treated as a category.
_NUMERIC = frozenset(NUMERIC_COLUMNS)


class SplitMismatchError(RuntimeError):
    """The rebuilt split doesn't match the one the released model was trained on."""


@dataclass(frozen=True)
class Frames:
    reference: pd.DataFrame
    """Rows the model was fitted on."""
    pool: pd.DataFrame
    """Held-out test rows the weekly batch is drawn from."""
    cohort: dict[str, Any]
    """Cohort counts, to compare with the released model's."""


def rebuild_split(
    df: pd.DataFrame,
    seed: int,
    sample: float | None = None,
    test_size: float = 0.2,
    calibration_size: float = 0.2,
) -> Frames:
    """Rebuild the training run's patient split, step for step as ``train`` makes it."""
    cohort = build_cohort(df)
    X, y, groups = cohort.X, cohort.y, cohort.groups
    if sample is not None:
        keep = sample_patients(groups, sample, seed)
        X, y, groups = (s.iloc[keep].reset_index(drop=True) for s in (X, y, groups))
    dev_idx, test_idx = patient_split(groups, y, test_size, seed)
    g_dev = groups.iloc[dev_idx]
    fit_idx, _ = patient_split(g_dev, y.iloc[dev_idx], calibration_size, seed + 1)
    fit = X.iloc[dev_idx].iloc[fit_idx]
    assert_no_group_overlap(g_dev.iloc[fit_idx], groups.iloc[test_idx])
    return Frames(
        reference=fit.reset_index(drop=True),
        pool=X.iloc[test_idx].reset_index(drop=True),
        cohort=cohort.summary,
    )


def check_split(frames: Frames, metrics: dict[str, Any]) -> None:
    """Refuse to go on if the rebuilt data or split differs from the released model's."""
    splits, cohort = metrics.get("splits", {}), metrics.get("cohort", {})
    checks = {
        "fit rows": (splits.get("fit_rows"), len(frames.reference)),
        "test rows": (splits.get("test_rows"), len(frames.pool)),
    }
    for key in ("rows_cohort", "patients_cohort"):
        if key in cohort:
            checks[key.replace("_", " ")] = (cohort[key], frames.cohort.get(key))
    wrong = {name: pair for name, pair in checks.items() if pair[0] != pair[1]}
    if wrong:
        detail = ", ".join(f"{n}: release {a}, rebuilt {b}" for n, (a, b) in wrong.items())
        raise SplitMismatchError(
            f"The rebuilt split doesn't match the release ({detail}). "
            "Use the same data, seed and sample as the release."
        )


def iso_week(now: datetime | None = None) -> str:
    year, week, _ = (now or datetime.now(UTC)).isocalendar()
    return f"{year}-W{week:02d}"


def weekly_batch(pool: pd.DataFrame, week: str, size: int) -> pd.DataFrame:
    """A random batch of ``size`` rows; the same week always gives the same batch."""
    seed = int.from_bytes(hashlib.sha256(week.encode()).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    take = rng.choice(len(pool), size=min(size, len(pool)), replace=False)
    return pool.iloc[np.sort(take)].reset_index(drop=True)


def simulate_shift(batch: pd.DataFrame, seed: int = 0) -> pd.DataFrame:
    """Make a batch look like a different patient mix: older, more prior inpatient stays and
    longer stays. Used only to show that the check catches drift."""
    rng = np.random.default_rng(seed)
    out = batch.copy()
    out["number_inpatient"] = out["number_inpatient"] + rng.poisson(2, len(out))
    out["time_in_hospital"] = np.clip(out["time_in_hospital"] + 3, 1, 14)
    older = rng.random(len(out)) < 0.5
    out.loc[older, AGE_COLUMN] = "[80-90)"
    return out


def _bins_numeric(reference: pd.Series) -> np.ndarray:
    values = reference.dropna().to_numpy(dtype=float)
    edges = np.unique(np.quantile(values, np.linspace(0, 1, 11))) if len(values) else np.array([])
    return edges


def _shares_numeric(series: pd.Series, edges: np.ndarray) -> np.ndarray:
    values = series.to_numpy(dtype=float)
    missing = np.isnan(values)
    inner = edges[1:-1]
    bins = np.searchsorted(inner, values[~missing], side="right")
    counts = np.bincount(bins, minlength=len(inner) + 1).astype(float)
    counts = np.append(counts, missing.sum())
    return counts / max(len(values), 1)


def _labels(series: pd.Series, keep: list[str]) -> pd.Series:
    text = series.astype("string")
    out = text.where(text.isin(keep), _OTHER)
    return out.where(text.notna(), _MISSING)


def psi(reference: pd.Series, current: pd.Series, numeric: bool | None = None) -> float:
    """Population stability index of ``current`` against ``reference``."""
    if numeric is None:
        numeric = reference.name in _NUMERIC
    if numeric:
        edges = _bins_numeric(reference)
        ref, cur = _shares_numeric(reference, edges), _shares_numeric(current, edges)
    else:
        keep = (
            reference.dropna().astype("string").value_counts().head(TOP_CATEGORIES).index.tolist()
        )
        cats = [*keep, _OTHER, _MISSING]
        ref = _labels(reference, keep).value_counts(normalize=True).reindex(cats, fill_value=0)
        cur = _labels(current, keep).value_counts(normalize=True).reindex(cats, fill_value=0)
        ref, cur = ref.to_numpy(dtype=float), cur.to_numpy(dtype=float)
    ref, cur = np.clip(ref, _EPS, None), np.clip(cur, _EPS, None)
    return float(np.sum((cur - ref) * np.log(cur / ref)))


def status(value: float) -> str:
    if value >= MAJOR:
        return "major"
    if value >= STABLE:
        return "moderate"
    return "stable"


def drift_table(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    ref_scores: np.ndarray,
    cur_scores: np.ndarray,
) -> list[dict[str, Any]]:
    """One row per input plus the model's score, sorted by PSI, largest first."""
    rows = []
    for column in FEATURE_COLUMNS:
        value = psi(reference[column], current[column])
        rows.append(
            {
                "column": column,
                "kind": "number" if column in _NUMERIC else "category",
                "psi": round(value, 4),
                "status": status(value),
                "missing_reference": round(float(reference[column].isna().mean()), 4),
                "missing_current": round(float(current[column].isna().mean()), 4),
            }
        )
    score = psi(pd.Series(ref_scores, name="score"), pd.Series(cur_scores, name="score"), True)
    rows.append(
        {
            "column": "model score",
            "kind": "score",
            "psi": round(score, 4),
            "status": status(score),
            "missing_reference": 0.0,
            "missing_current": 0.0,
        }
    )
    return sorted(rows, key=lambda r: r["psi"], reverse=True)


def summarize(table: list[dict[str, Any]], cur_scores: np.ndarray, threshold: float) -> dict:
    inputs = [r for r in table if r["kind"] != "score"]
    score = next(r for r in table if r["kind"] == "score")
    return {
        "inputs": len(inputs),
        "inputs_moderate": sum(r["status"] == "moderate" for r in inputs),
        "inputs_major": sum(r["status"] == "major" for r in inputs),
        "score_psi": score["psi"],
        "score_status": score["status"],
        "flagged_share": round(float(np.mean(cur_scores >= threshold)), 4),
        "mean_score": round(float(np.mean(cur_scores)), 4),
    }


def score(model: Any, frame: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(frame)[:, 1]
