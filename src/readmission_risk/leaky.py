"""A deliberately leaky version of the training flow, to show what the safeguards are worth.

It makes three common mistakes at once:

1. Splits rows at random, so the same patient can sit in both train and test.
2. Keeps encounters that ended in death or hospice, which can never be readmitted.
3. Fits the preprocessing (including the target encoder) on every row, test rows included.

Its test score is not a real result. It only shows how much a careless pipeline would overstate.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

from readmission_risk.config import FEATURE_COLUMNS, GROUP_COLUMN, POSITIVE_LABEL, TARGET_COLUMN
from readmission_risk.features import build_pipeline


def leaky_auc(
    df: pd.DataFrame,
    params: dict[str, Any],
    seed: int,
    test_size: float = 0.2,
    sample: float | None = None,
) -> dict[str, Any]:
    """Train the leaky way and return its test ROC AUC and how many test patients leak."""
    data = df.reset_index(drop=True)
    if sample is not None:
        data = data.sample(frac=sample, random_state=seed).reset_index(drop=True)
    X = data.loc[:, list(FEATURE_COLUMNS)]
    y = data[TARGET_COLUMN].eq(POSITIVE_LABEL).astype(int)
    idx_train, idx_test = train_test_split(
        np.arange(len(data)), test_size=test_size, random_state=seed, stratify=y
    )

    pipe = build_pipeline("hgb", seed, params)
    preprocess, model = pipe[:-1], pipe[-1]
    preprocess.fit(X, y)  # mistake 3: fit on all rows, test labels included
    model.fit(preprocess.transform(X.iloc[idx_train]), y.iloc[idx_train])
    proba = model.predict_proba(preprocess.transform(X.iloc[idx_test]))[:, 1]

    patients_train = set(data[GROUP_COLUMN].iloc[idx_train])
    test_patients = data[GROUP_COLUMN].iloc[idx_test]
    shared = test_patients.isin(patients_train)
    return {
        "roc_auc": round(float(roc_auc_score(y.iloc[idx_test], proba)), 4),
        "test_rows": len(idx_test),
        "test_rows_with_patient_in_train": int(shared.sum()),
    }
