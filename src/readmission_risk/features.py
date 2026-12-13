"""Feature engineering and the preprocessing + model pipelines.

Everything that learns from data (imputers, encoders, scalers, the model) sits inside one
scikit-learn Pipeline, so it is fit on training rows only and travels with the saved model.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import KFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import (
    FunctionTransformer,
    OneHotEncoder,
    StandardScaler,
    TargetEncoder,
)

from readmission_risk.config import (
    AGE_BRACKETS,
    AGE_COLUMN,
    DRUG_COLUMNS,
    HIGH_CARDINALITY_COLUMNS,
    LOW_CARDINALITY_COLUMNS,
    NUMERIC_COLUMNS,
)

ModelName = Literal["hgb", "lr"]

ENGINEERED_NUMERIC = ("age_bracket", "total_prior_visits", "n_med_changes", "n_meds_prescribed")
NUMERIC_FEATURES = (*NUMERIC_COLUMNS, *ENGINEERED_NUMERIC)
CATEGORICAL_FEATURES = (*LOW_CARDINALITY_COLUMNS, *HIGH_CARDINALITY_COLUMNS)

_AGE_ORDER = {bracket: i for i, bracket in enumerate(AGE_BRACKETS)}


def _as_category_text(series: pd.Series) -> pd.Series:
    """Plain Python strings with NaN for missing, whatever dtype pandas picked on load."""
    out = series.astype(object)
    mask = out.notna()
    out[mask] = out[mask].map(str)
    out[~mask] = np.nan
    return out


def add_features(X: pd.DataFrame) -> pd.DataFrame:
    """Derive row-wise features. Stateless: it learns nothing from the data."""
    out = X.copy()
    out["age_bracket"] = out[AGE_COLUMN].map(_AGE_ORDER).astype(float)
    out["total_prior_visits"] = (
        out["number_outpatient"] + out["number_emergency"] + out["number_inpatient"]
    )
    drugs = out[list(DRUG_COLUMNS)]
    out["n_med_changes"] = drugs.isin(["Up", "Down"]).sum(axis=1)
    out["n_meds_prescribed"] = (drugs.notna() & drugs.ne("No")).sum(axis=1)
    for column in CATEGORICAL_FEATURES:
        out[column] = _as_category_text(out[column])
    return out.drop(columns=[AGE_COLUMN])


def _preprocessor(model: ModelName, seed: int) -> ColumnTransformer:
    numeric_steps: list[tuple[str, Any]] = [("impute", SimpleImputer(strategy="median"))]
    if model == "lr":
        numeric_steps.append(("scale", StandardScaler()))
    low_card = Pipeline(
        [
            ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
            (
                "onehot",
                OneHotEncoder(
                    handle_unknown="infrequent_if_exist",
                    min_frequency=20,
                    sparse_output=False,
                ),
            ),
        ]
    )
    high_card_steps: list[tuple[str, Any]] = [
        ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
        (
            "target",
            TargetEncoder(
                target_type="binary", cv=KFold(n_splits=5, shuffle=True, random_state=seed)
            ),
        ),
    ]
    if model == "lr":
        high_card_steps.append(("scale", StandardScaler()))
    return ColumnTransformer(
        [
            ("numeric", Pipeline(numeric_steps), list(NUMERIC_FEATURES)),
            ("low_card", low_card, list(LOW_CARDINALITY_COLUMNS)),
            ("high_card", Pipeline(high_card_steps), list(HIGH_CARDINALITY_COLUMNS)),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )


def build_pipeline(model: ModelName, seed: int, params: dict[str, Any] | None = None) -> Pipeline:
    """Feature engineering, preprocessing and a classifier, ready to fit on raw cohort rows."""
    params = dict(params or {})
    if model == "hgb":
        estimator = HistGradientBoostingClassifier(
            early_stopping=False, random_state=seed, **params
        )
    elif model == "lr":
        estimator = LogisticRegression(max_iter=2000, **params)
    else:
        raise ValueError(f"Unknown model: {model}")
    return Pipeline(
        [
            ("features", FunctionTransformer(add_features, validate=False)),
            ("preprocess", _preprocessor(model, seed)),
            ("model", estimator),
        ]
    )
