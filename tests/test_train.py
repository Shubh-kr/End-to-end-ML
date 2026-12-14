from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from readmission_risk.cli import main
from readmission_risk.cohort import build_cohort
from readmission_risk.modelio import UntrustedModelError, load_model, save_model
from readmission_risk.train import METRICS_FILENAME, MODEL_FILENAME, TrainConfig, train


def _config(out: Path, **kwargs) -> TrainConfig:
    return TrainConfig(seed=3, trials=2, cv_folds=2, out_dir=out, use_mlflow=False, **kwargs)


@pytest.fixture(scope="module")
def trained(raw_df: pd.DataFrame, tmp_path_factory) -> tuple[dict, Path]:
    out = tmp_path_factory.mktemp("run")
    return train(raw_df, _config(out)).metrics, out


def test_train_writes_model_and_metrics(trained) -> None:
    metrics, out = trained
    assert (out / MODEL_FILENAME).exists()
    saved = json.loads((out / METRICS_FILENAME).read_text())
    assert saved["test"] == metrics["test"]
    for key in ("roc_auc", "average_precision", "brier", "log_loss"):
        assert key in metrics["test"]
    assert 0 <= metrics["test"]["roc_auc"] <= 1
    assert isinstance(metrics["beats_baseline"], bool)


def test_saved_model_loads_and_predicts(trained, raw_df: pd.DataFrame) -> None:
    _, out = trained
    model = load_model(out / MODEL_FILENAME)
    proba = model.predict_proba(build_cohort(raw_df).X.iloc[:20])[:, 1]
    assert proba.shape == (20,)
    assert np.all((proba >= 0) & (proba <= 1))


def test_same_seed_same_metrics(trained, raw_df: pd.DataFrame, tmp_path: Path) -> None:
    first, _ = trained
    second = train(raw_df, _config(tmp_path)).metrics
    for key in ("test", "model", "baseline", "splits", "cohort"):
        assert first[key] == second[key]


def test_load_refuses_untrusted_types(tmp_path: Path) -> None:
    path = save_model({"when": pd.Timestamp("2024-01-01")}, tmp_path / "odd.skops")
    with pytest.raises(UntrustedModelError):
        load_model(path)


def test_cli_trains_on_synthetic_sample(tmp_path: Path, capsys) -> None:
    code = main(
        [
            "train",
            "--synthetic",
            "1200",
            "--sample",
            "0.8",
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
    printed = json.loads(capsys.readouterr().out)
    assert "test" in printed
    assert (tmp_path / METRICS_FILENAME).exists()


def test_mlflow_logging(raw_df: pd.DataFrame, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.chdir(tmp_path)
    config = TrainConfig(seed=3, trials=1, cv_folds=2, out_dir=tmp_path / "out")
    train(raw_df, config)
    assert (tmp_path / "mlflow.db").exists()
