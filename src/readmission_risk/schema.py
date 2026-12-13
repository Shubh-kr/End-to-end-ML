"""Pandera checks for the raw data, run before any modelling."""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

from readmission_risk.config import (
    AGE_BRACKETS,
    AGE_COLUMN,
    DRUG_COLUMNS,
    DRUG_VALUES,
    GROUP_COLUMN,
    ID_COLUMN,
    TARGET_COLUMN,
    TARGET_VALUES,
)

_COUNT_RANGES = {
    "time_in_hospital": (1, 14),
    "num_lab_procedures": (0, 200),
    "num_procedures": (0, 20),
    "num_medications": (0, 200),
    "number_outpatient": (0, 100),
    "number_emergency": (0, 100),
    "number_inpatient": (0, 100),
    "number_diagnoses": (1, 30),
}
_CODE_RANGES = {
    "admission_type_id": (1, 8),
    "discharge_disposition_id": (1, 30),
    "admission_source_id": (1, 26),
}
_CATEGORY_VALUES = {
    "gender": ("Male", "Female", "Unknown/Invalid"),
    "change": ("No", "Ch"),
    "diabetesMed": ("No", "Yes"),
    "max_glu_serum": ("None", "Norm", ">200", ">300"),
    "A1Cresult": ("None", "Norm", ">7", ">8"),
}


def _int_column(lo: int, hi: int) -> Column:
    return Column(int, Check.in_range(lo, hi), nullable=False, coerce=True)


def raw_schema() -> DataFrameSchema:
    """Schema for the raw encounter table. Extra columns are allowed and ignored."""
    columns: dict[str, Column] = {
        ID_COLUMN: Column(int, Check.ge(0), unique=True, nullable=False, coerce=True),
        GROUP_COLUMN: Column(int, Check.ge(0), nullable=False, coerce=True),
        TARGET_COLUMN: Column(checks=Check.isin(TARGET_VALUES), nullable=False),
        AGE_COLUMN: Column(checks=Check.isin(AGE_BRACKETS), nullable=False),
    }
    columns |= {name: _int_column(lo, hi) for name, (lo, hi) in _COUNT_RANGES.items()}
    columns |= {name: _int_column(lo, hi) for name, (lo, hi) in _CODE_RANGES.items()}
    columns |= {
        name: Column(checks=Check.isin(values), nullable=True)
        for name, values in _CATEGORY_VALUES.items()
    }
    columns |= {
        name: Column(checks=Check.isin(DRUG_VALUES), nullable=False) for name in DRUG_COLUMNS
    }
    return DataFrameSchema(
        columns,
        checks=Check(lambda df: len(df) > 0, error="table is empty"),
        strict=False,
        name="diabetes_130_raw",
    )


def validate_raw(df: pd.DataFrame) -> pd.DataFrame:
    """Validate the raw table and raise one error that lists every failed check."""
    return raw_schema().validate(df, lazy=True)


SchemaError = pa.errors.SchemaErrors
