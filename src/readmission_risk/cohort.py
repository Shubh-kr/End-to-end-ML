"""Cohort rules: which encounters can be used and what the model predicts."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from readmission_risk.config import (
    EXCLUDED_DISCHARGE_IDS,
    FEATURE_COLUMNS,
    GROUP_COLUMN,
    INVALID_GENDER,
    POSITIVE_LABEL,
    TARGET_COLUMN,
)


@dataclass(frozen=True)
class Cohort:
    """Features, 30-day readmission labels and the patient id each row belongs to."""

    X: pd.DataFrame
    y: pd.Series
    groups: pd.Series
    summary: dict[str, int | float] = field(default_factory=dict)


def build_cohort(df: pd.DataFrame) -> Cohort:
    """Drop encounters that can't be readmitted or lack a valid gender, then split off the label.

    The patient id is kept apart as ``groups`` so every split can keep a patient's encounters
    together. It is never a model feature.
    """
    n_raw = len(df)
    impossible = df["discharge_disposition_id"].isin(EXCLUDED_DISCHARGE_IDS)
    invalid_gender = df["gender"].eq(INVALID_GENDER)
    kept = df.loc[~impossible & ~invalid_gender].reset_index(drop=True)

    y = kept[TARGET_COLUMN].eq(POSITIVE_LABEL).astype(int).rename("readmitted_30d")
    groups = kept[GROUP_COLUMN].rename("patient")
    X = kept.loc[:, list(FEATURE_COLUMNS)].copy()

    summary = {
        "rows_raw": n_raw,
        "rows_dropped_expired_or_hospice": int(impossible.sum()),
        "rows_dropped_invalid_gender": int((invalid_gender & ~impossible).sum()),
        "rows_cohort": len(kept),
        "patients_cohort": int(groups.nunique()),
        "positive_rate": round(float(y.mean()), 4) if len(y) else 0.0,
    }
    return Cohort(X=X, y=y, groups=groups, summary=summary)
