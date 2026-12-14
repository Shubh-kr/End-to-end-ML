from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from readmission_risk.cohort import build_cohort
from readmission_risk.explain import _source_column, combine_by_source, mean_abs_shap
from readmission_risk.fairness import MIN_GROUP_ROWS, age_band, slice_table
from readmission_risk.features import build_pipeline
from readmission_risk.leaky import leaky_auc
from readmission_risk.report import (
    MODEL_CARD_FILENAME,
    REPORT_FILENAME,
    build_report,
    discharge_table,
)
from readmission_risk.train import (
    METRICS_FILENAME,
    TrainConfig,
    choose_threshold,
    threshold_metrics,
    train,
)


@pytest.fixture(scope="module")
def run(raw_df: pd.DataFrame, tmp_path_factory):
    out = tmp_path_factory.mktemp("report")
    config = TrainConfig(seed=5, trials=2, cv_folds=2, out_dir=out, use_mlflow=False)
    result = train(raw_df, config)
    extra = build_report(result, raw_df, config)
    return result, extra, out


def test_report_files_are_written(run) -> None:
    _, _, out = run
    html = (out / REPORT_FILENAME).read_text()
    for section in (
        "Results on held-out patients",
        "Performance by group",
        "leakage",
        "Data checks",
        "Where patients went after discharge",
    ):
        assert section in html
    assert html.count("data:image/png;base64,") == 4
    card = (out / MODEL_CARD_FILENAME).read_text()
    assert "Not for clinical decisions" in card


def test_metrics_file_gains_report_numbers(run) -> None:
    _, extra, out = run
    saved = json.loads((out / METRICS_FILENAME).read_text())
    assert saved["leaky_vs_safe"] == extra["leaky_vs_safe"]
    assert saved["fairness"]
    assert saved["top_features"]
    assert saved["discharge_codes"]
    assert "test_at_threshold" in saved


def test_threshold_comes_from_calibration_split(run) -> None:
    result, _, _ = run
    t = result.metrics["test_at_threshold"]
    assert t["threshold"] == pytest.approx(result.threshold, abs=1e-4)
    assert t["chosen_on"].startswith("calibration")
    cm = t["confusion_matrix"]
    assert sum(cm.values()) == len(result.y_test)


def test_choose_threshold_maximises_f1() -> None:
    y = np.array([0, 0, 0, 1, 1, 0, 1, 1])
    p = np.array([0.1, 0.2, 0.3, 0.6, 0.7, 0.4, 0.8, 0.9])
    assert choose_threshold(y, p) == pytest.approx(0.6)
    m = threshold_metrics(y, p, 0.6)
    assert m["precision"] == 1.0
    assert m["recall"] == 1.0


def test_age_band() -> None:
    bands = age_band(pd.Series(["[0-10)", "[40-50)", "[70-80)", "[90-100)"]))
    assert bands.astype(str).tolist() == ["under 40", "40-59", "60-79", "80+"]


def test_small_groups_are_not_scored() -> None:
    X = pd.DataFrame(
        {
            "race": ["A"] * 300 + ["B"] * 10,
            "gender": ["Male", "Female"] * 155,
            "age": ["[50-60)"] * 310,
        }
    )
    y = np.array([0, 1] * 155)
    p = np.linspace(0, 1, 310)
    rows = {(r["attribute"], r["group"]): r for r in slice_table(X, y, p, 0.5)}
    assert rows[("race", "A")]["scored"]
    assert not rows[("race", "B")]["scored"]
    assert rows[("race", "B")]["roc_auc"] is None
    assert rows[("race", "B")]["rows"] < MIN_GROUP_ROWS


def test_shap_sums_back_to_source_columns(raw_df: pd.DataFrame) -> None:
    cohort = build_cohort(raw_df)
    pipe = build_pipeline("hgb", seed=0, params={"max_iter": 30}).fit(cohort.X, cohort.y)
    importance = mean_abs_shap(pipe, cohort.X, max_rows=300)
    assert "race" in importance.index
    assert not any(name.startswith("race_") for name in importance.index)
    assert (importance >= 0).all()
    assert importance.is_monotonic_decreasing


def test_many_categories_do_not_inflate_a_column() -> None:
    # A code column with 20 categories whose effects cancel within each encounter has no net
    # effect, so it must rank below a numeric column with a small but real effect.
    rng = np.random.default_rng(0)
    signs = rng.choice([-1.0, 1.0], size=(50, 1))
    codes = pd.DataFrame(
        np.hstack([signs * 0.1, -signs * 0.1, np.zeros((50, 18))]),
        columns=[f"discharge_disposition_id_{k}" for k in range(1, 21)],
    )
    values = codes.assign(time_in_hospital=0.05)
    importance = combine_by_source(values, ["time_in_hospital", "discharge_disposition_id"])
    assert importance.index[0] == "time_in_hospital"
    assert importance["discharge_disposition_id"] == pytest.approx(0.0)
    assert importance["time_in_hospital"] == pytest.approx(0.05)


def test_combine_adds_signed_values_per_encounter() -> None:
    values = pd.DataFrame({"race_A": [0.2, -0.1], "race_B": [0.1, -0.3]})
    importance = combine_by_source(values, ["race"])
    assert importance["race"] == pytest.approx((0.3 + 0.4) / 2)


def test_discharge_table_names_and_hides_small_codes() -> None:
    X = pd.DataFrame({"discharge_disposition_id": [1] * 300 + [3] * 250 + [99] * 10})
    y = np.r_[np.zeros(270), np.ones(30), np.ones(50), np.zeros(200), np.ones(10)]
    rows = {r["code"]: r for r in discharge_table(X, y)}
    assert rows[1]["name"] == "Home"
    assert rows[1]["readmission_rate"] == pytest.approx(0.1)
    assert rows[3]["readmission_rate"] == pytest.approx(0.2)
    assert rows[99]["name"] == "Code 99"
    assert rows[99]["readmission_rate"] is None
    assert list(rows) == [1, 3, 99]


def test_source_column_prefers_longest_match() -> None:
    inputs = ["glyburide", "glyburide-metformin"]
    assert _source_column("glyburide-metformin_Steady", inputs) == "glyburide-metformin"
    assert _source_column("glyburide_Up", inputs) == "glyburide"


def test_leaky_pipeline_shares_patients(raw_df: pd.DataFrame) -> None:
    out = leaky_auc(raw_df, {"max_iter": 30}, seed=0)
    assert 0 <= out["roc_auc"] <= 1
    assert out["test_rows_with_patient_in_train"] > 0


def test_cli_writes_report(tmp_path: Path) -> None:
    from readmission_risk.cli import main

    code = main(
        [
            "train",
            "--synthetic",
            "1200",
            "--trials",
            "1",
            "--cv-folds",
            "2",
            "--out",
            str(tmp_path),
            "--no-mlflow",
        ]
    )
    assert code == 0
    assert (tmp_path / REPORT_FILENAME).exists()
