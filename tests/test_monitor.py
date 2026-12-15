from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from readmission_risk import monitor
from readmission_risk.cli import main
from readmission_risk.config import FEATURE_COLUMNS
from readmission_risk.drift_report import build_drift
from readmission_risk.synthetic import make_synthetic
from readmission_risk.train import TrainConfig, train


@pytest.fixture(scope="module")
def trained(tmp_path_factory, raw_df: pd.DataFrame):
    out = tmp_path_factory.mktemp("drift-run")
    config = TrainConfig(seed=3, trials=2, cv_folds=2, out_dir=out, use_mlflow=False)
    return train(raw_df, config), out


def test_psi_is_zero_for_same_data() -> None:
    values = pd.Series(np.random.default_rng(0).normal(size=5000), name="num_medications")
    assert monitor.psi(values, values) == pytest.approx(0.0, abs=1e-9)


def test_psi_grows_with_shift() -> None:
    rng = np.random.default_rng(1)
    reference = pd.Series(rng.normal(size=5000), name="num_medications")
    small = monitor.psi(reference, reference + 0.1)
    large = monitor.psi(reference, reference + 1.0)
    assert small < monitor.STABLE < monitor.MAJOR < large


def test_psi_counts_missing_values_as_their_own_bin() -> None:
    reference = pd.Series(np.arange(1000, dtype=float), name="num_medications")
    current = reference.copy()
    current[:500] = np.nan
    assert monitor.psi(reference, current) >= monitor.MAJOR


def test_psi_for_categories_handles_new_and_missing_values() -> None:
    reference = pd.Series(["a"] * 500 + ["b"] * 500, name="race")
    same = monitor.psi(reference, reference.sample(frac=1, random_state=0))
    new = monitor.psi(reference, pd.Series(["c"] * 600 + ["a"] * 400, name="race"))
    gone = monitor.psi(reference, pd.Series([None] * 1000, name="race"))
    assert same == pytest.approx(0.0, abs=1e-9)
    assert new >= monitor.MAJOR
    assert gone >= monitor.MAJOR


def test_status_bands() -> None:
    assert monitor.status(0.05) == "stable"
    assert monitor.status(0.1) == "moderate"
    assert monitor.status(0.25) == "major"


def test_weekly_batch_is_repeatable_and_changes_by_week() -> None:
    pool = pd.DataFrame({"x": range(1000)})
    a = monitor.weekly_batch(pool, "2026-W51", 100)
    assert a.equals(monitor.weekly_batch(pool, "2026-W51", 100))
    assert not a.equals(monitor.weekly_batch(pool, "2026-W52", 100))
    assert len(monitor.weekly_batch(pool, "2026-W51", 5000)) == 1000


def test_iso_week_format() -> None:
    from datetime import UTC, datetime

    assert monitor.iso_week(datetime(2026, 12, 15, tzinfo=UTC)) == "2026-W51"


def test_rebuilt_split_matches_training(trained, raw_df: pd.DataFrame) -> None:
    result, _ = trained
    frames = monitor.rebuild_split(raw_df, seed=3)
    monitor.check_split(frames, result.metrics)
    assert len(frames.pool) == len(result.X_test)
    assert frames.pool.equals(result.X_test.reset_index(drop=True))


def test_check_split_refuses_a_different_run(raw_df: pd.DataFrame) -> None:
    frames = monitor.rebuild_split(raw_df, seed=4)
    with pytest.raises(monitor.SplitMismatchError):
        monitor.check_split(frames, {"splits": {"fit_rows": 1, "test_rows": 1}})


def test_same_data_is_stable_and_simulated_shift_is_caught(trained, raw_df, tmp_path) -> None:
    result, _ = trained
    data = build_drift(raw_df, result.model, result.metrics, tmp_path, week="2026-W51")
    weekly, simulated = data["weekly"]["summary"], data["simulated_shift"]["summary"]
    assert weekly["inputs_major"] == 0
    assert weekly["inputs"] == len(FEATURE_COLUMNS)
    assert simulated["inputs_major"] >= 3
    major = {r["column"] for r in data["simulated_shift"]["table"] if r["status"] == "major"}
    assert {"number_inpatient", "time_in_hospital", "age"} <= major
    page = (tmp_path / "index.html").read_text()
    assert "SIMULATED" in page
    assert "no admission dates" in page
    assert json.loads((tmp_path / "drift.json").read_text())["week"] == "2026-W51"


def test_simulated_shift_does_not_change_the_batch() -> None:
    batch = make_synthetic(200, seed=1)
    before = batch.copy()
    monitor.simulate_shift(batch)
    assert batch.equals(before)


def test_cli_drift_on_synthetic_data(tmp_path: Path, capsys) -> None:
    out = tmp_path / "artifacts"
    assert (
        main(
            [
                "train",
                "--synthetic",
                "1500",
                "--seed",
                "11",
                "--trials",
                "1",
                "--cv-folds",
                "2",
                "--no-mlflow",
                "--no-report",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    capsys.readouterr()
    site = tmp_path / "site" / "drift"
    code = main(
        [
            "drift",
            "--synthetic",
            "1500",
            "--model",
            str(out / "model.skops"),
            "--metrics",
            str(out / "metrics.json"),
            "--out",
            str(site),
            "--week",
            "2026-W01",
            "--batch-size",
            "200",
            "--model-version",
            "v9.9.9-model",
        ]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["week"] == "2026-W01"
    assert "v9.9.9-model" in (site / "index.html").read_text()


def test_check_split_refuses_different_data(raw_df: pd.DataFrame, trained) -> None:
    result, _ = trained
    frames = monitor.rebuild_split(raw_df, seed=3)
    metrics = {**result.metrics, "cohort": {**result.metrics["cohort"], "rows_cohort": 1}}
    with pytest.raises(monitor.SplitMismatchError, match="rows cohort"):
        monitor.check_split(frames, metrics)
