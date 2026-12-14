"""Performance by patient group. An audit of where the model works better or worse, not a claim."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

MIN_GROUP_ROWS = 200
"""Groups smaller than this are listed but not scored: their numbers would be noise."""


def age_band(age: pd.Series) -> pd.Series:
    lower = age.str.extract(r"\[(\d+)-")[0].astype(float)
    return pd.cut(lower, bins=[-1, 39, 59, 79, 200], labels=["under 40", "40-59", "60-79", "80+"])


def slice_table(
    X_test: pd.DataFrame, y_test: np.ndarray, proba: np.ndarray, threshold: float
) -> list[dict]:
    """One row per group for race, gender and age band."""
    frame = pd.DataFrame(
        {
            "race": X_test["race"].astype(object).fillna("Not recorded").to_numpy(),
            "gender": X_test["gender"].astype(object).to_numpy(),
            "age band": age_band(X_test["age"].astype(str)).astype(object).to_numpy(),
            "y": y_test,
            "p": proba,
        }
    )
    rows = []
    for attribute in ("race", "gender", "age band"):
        for group, part in frame.groupby(attribute, sort=True):
            n = len(part)
            row = {
                "attribute": attribute,
                "group": str(group),
                "rows": n,
                "observed_rate": round(float(part["y"].mean()), 4),
                "mean_predicted": round(float(part["p"].mean()), 4),
                "roc_auc": None,
                "recall_at_threshold": None,
                "flagged_rate": round(float((part["p"] >= threshold).mean()), 4),
                "scored": n >= MIN_GROUP_ROWS and part["y"].nunique() == 2,
            }
            if row["scored"]:
                row["roc_auc"] = round(float(roc_auc_score(part["y"], part["p"])), 4)
                positives = part["y"] == 1
                row["recall_at_threshold"] = round(
                    float((part.loc[positives, "p"] >= threshold).mean()), 4
                )
            rows.append(row)
    return rows
