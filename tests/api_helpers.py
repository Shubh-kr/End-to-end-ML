"""A small model trained on synthetic rows, shared by the API tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from readmission_risk.api.service import ModelService
from readmission_risk.train import METRICS_FILENAME, MODEL_FILENAME, TrainConfig, train

EXAMPLE = {
    "age": "[70-80)",
    "gender": "Female",
    "race": "Caucasian",
    "admission_type_id": 1,
    "discharge_disposition_id": 3,
    "admission_source_id": 7,
    "time_in_hospital": 5,
    "num_lab_procedures": 45,
    "num_procedures": 1,
    "num_medications": 18,
    "number_outpatient": 0,
    "number_emergency": 1,
    "number_inpatient": 2,
    "number_diagnoses": 9,
    "diag_1": "428",
    "diag_2": "250.83",
    "diag_3": "V57",
    "medical_specialty": "InternalMedicine",
    "payer_code": "MC",
    "A1Cresult": ">8",
    "insulin": "Up",
}


def train_small(raw_df: pd.DataFrame, out: Path) -> Path:
    config = TrainConfig(seed=3, trials=2, cv_folds=2, out_dir=out, use_mlflow=False)
    train(raw_df, config)
    assert (out / MODEL_FILENAME).exists()
    return out


def load_service(out: Path) -> ModelService:
    return ModelService.from_files(out / MODEL_FILENAME, out / METRICS_FILENAME, "test-model")
