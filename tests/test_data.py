from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from readmission_risk.cohort import build_cohort
from readmission_risk.config import EXCLUDED_DISCHARGE_IDS, GROUP_COLUMN, TARGET_COLUMN
from readmission_risk.data import file_sha256, load, normalize
from readmission_risk.schema import SchemaError, validate_raw


def test_synthetic_passes_schema(raw: pd.DataFrame) -> None:
    validate_raw(raw)


def test_normalize_turns_question_marks_into_missing() -> None:
    out = normalize(pd.DataFrame({" race ": ["Caucasian", "?"]}))
    assert list(out.columns) == ["race"]
    assert out["race"].isna().tolist() == [False, True]


def test_parquet_round_trip(raw: pd.DataFrame, tmp_path) -> None:
    path = tmp_path / "raw.parquet"
    raw.to_parquet(path, index=False)
    back = load(path)
    validate_raw(back)
    assert len(back) == len(raw)
    assert len(file_sha256(path)) == 64


@pytest.mark.parametrize(
    ("column", "value"),
    [
        (TARGET_COLUMN, "maybe"),
        ("age", "[100-110)"),
        ("time_in_hospital", 40),
        ("metformin", "Sometimes"),
    ],
)
def test_schema_rejects_bad_values(raw: pd.DataFrame, column: str, value: object) -> None:
    raw[column] = raw[column].astype(object)
    raw.loc[0, column] = value
    with pytest.raises(SchemaError):
        validate_raw(raw)


def test_schema_rejects_duplicate_encounters(raw: pd.DataFrame) -> None:
    raw.loc[1, "encounter_id"] = raw.loc[0, "encounter_id"]
    with pytest.raises(SchemaError):
        validate_raw(raw)


def test_schema_rejects_missing_column(raw: pd.DataFrame) -> None:
    with pytest.raises(SchemaError):
        validate_raw(raw.drop(columns=["number_inpatient"]))


def test_cohort_drops_impossible_and_invalid_rows(raw: pd.DataFrame) -> None:
    cohort = build_cohort(raw)
    expected = raw[
        ~raw["discharge_disposition_id"].isin(EXCLUDED_DISCHARGE_IDS)
        & raw["gender"].ne("Unknown/Invalid")
    ]
    assert len(cohort.X) == len(expected)
    assert cohort.summary["rows_cohort"] == len(expected)
    assert cohort.summary["rows_raw"] == len(raw)


def test_cohort_label_and_columns(raw: pd.DataFrame) -> None:
    cohort = build_cohort(raw)
    assert set(np.unique(cohort.y)) <= {0, 1}
    kept = raw[
        ~raw["discharge_disposition_id"].isin(EXCLUDED_DISCHARGE_IDS)
        & raw["gender"].ne("Unknown/Invalid")
    ]
    assert cohort.y.sum() == kept[TARGET_COLUMN].eq("<30").sum()
    for leaked in (GROUP_COLUMN, TARGET_COLUMN, "encounter_id", "weight"):
        assert leaked not in cohort.X.columns
