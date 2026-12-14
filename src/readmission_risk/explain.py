"""SHAP explanations for the gradient boosting model, summed back to the original columns."""

from __future__ import annotations

import numpy as np
import pandas as pd
import shap
from sklearn.pipeline import Pipeline


def _source_column(output_name: str, inputs: list[str]) -> str:
    matches = [c for c in inputs if output_name == c or output_name.startswith(f"{c}_")]
    return max(matches, key=len) if matches else output_name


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
    per_output = pd.Series(np.abs(values).mean(axis=0), index=names)

    column_transformer = pipeline.named_steps["preprocess"]
    inputs = [col for _, _, cols in column_transformer.transformers_ for col in cols]
    grouped = per_output.groupby(lambda name: _source_column(name, inputs)).sum()
    return grouped.sort_values(ascending=False)
