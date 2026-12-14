from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from readmission_risk.cohort import build_cohort
from readmission_risk.features import add_features, build_pipeline


def test_add_features_is_row_wise(raw: pd.DataFrame) -> None:
    X = build_cohort(raw).X
    whole = add_features(X)
    part = add_features(X.iloc[:10])
    pd.testing.assert_frame_equal(whole.iloc[:10], part)
    assert "age" not in whole.columns
    assert (
        whole["total_prior_visits"]
        == X["number_outpatient"] + X["number_emergency"] + X["number_inpatient"]
    ).all()


def test_categoricals_become_plain_strings(raw: pd.DataFrame) -> None:
    out = add_features(build_cohort(raw).X)
    assert out["admission_type_id"].dropna().map(type).eq(str).all()
    assert out["payer_code"].isna().any()


def test_preprocessing_learns_from_training_rows_only(raw: pd.DataFrame) -> None:
    cohort = build_cohort(raw)
    X, y = cohort.X, cohort.y
    half = len(X) // 2
    pipe = build_pipeline("lr", seed=0).fit(X.iloc[:half], y.iloc[:half])
    scaler = pipe.named_steps["preprocess"].named_transformers_["numeric"].named_steps["scale"]
    expected = add_features(X.iloc[:half])["num_medications"].mean()
    names = list(pipe.named_steps["preprocess"].transformers_[0][2])
    assert scaler.mean_[names.index("num_medications")] == pytest.approx(expected)


@pytest.mark.parametrize("model", ["lr", "hgb"])
def test_pipeline_handles_unseen_categories(raw: pd.DataFrame, model: str) -> None:
    cohort = build_cohort(raw)
    pipe = build_pipeline(model, seed=0).fit(cohort.X, cohort.y)
    novel = cohort.X.iloc[:5].copy()
    novel["diag_1"] = "999.99"
    novel["medical_specialty"] = "Astrology"
    novel["race"] = np.nan
    proba = pipe.predict_proba(novel)[:, 1]
    assert np.all((proba >= 0) & (proba <= 1))


def test_unknown_model_name() -> None:
    with pytest.raises(ValueError, match="Unknown model"):
        build_pipeline("svm", seed=0)  # type: ignore[arg-type]
