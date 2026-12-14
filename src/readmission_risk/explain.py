"""SHAP explanations for the gradient boosting model, summed back to the original columns."""

from __future__ import annotations

import numpy as np
import pandas as pd
import shap
from sklearn.pipeline import Pipeline


def _source_column(output_name: str, inputs: list[str]) -> str:
    matches = [c for c in inputs if output_name == c or output_name.startswith(f"{c}_")]
    return max(matches, key=len) if matches else output_name


def combine_by_source(values: pd.DataFrame, inputs: list[str]) -> pd.Series:
    """Mean absolute SHAP value per original column, largest first.

    ``values`` holds one SHAP value per encounter and model input. A categorical column becomes
    several one-hot inputs, so their signed values are added together for each encounter first,
    giving that column's total effect on the prediction. Only then is the absolute value taken
    and averaged. Averaging each one-hot input's absolute value and then adding them up would
    rank a column higher just because it has more categories.
    """
    sources = [_source_column(name, inputs) for name in values.columns]
    per_encounter = values.T.groupby(sources, sort=False).sum().T
    return per_encounter.abs().mean().sort_values(ascending=False)


def mean_abs_shap(
    pipeline: Pipeline, X: pd.DataFrame, max_rows: int = 2000, seed: int = 0
) -> pd.Series:
    """Mean absolute SHAP value per original column, in log-odds, largest first.

    Explains the uncalibrated model. Calibration is a monotone rescaling, so the ranking of
    which columns matter is the same.
    """
    if len(X) > max_rows:
        X = X.sample(n=max_rows, random_state=seed)
    preprocess, model = pipeline[:-1], pipeline[-1]
    transformed = preprocess.transform(X)
    names = list(pipeline.named_steps["preprocess"].get_feature_names_out())
    values = shap.TreeExplainer(model).shap_values(np.asarray(transformed, dtype=float))

    column_transformer = pipeline.named_steps["preprocess"]
    inputs = [col for _, _, cols in column_transformer.transformers_ for col in cols]
    return combine_by_source(pd.DataFrame(values, columns=names), inputs)
