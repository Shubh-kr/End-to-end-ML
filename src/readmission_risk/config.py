"""Column groups, cohort rules and defaults for the UCI Diabetes 130-US Hospitals dataset."""

from __future__ import annotations

from pathlib import Path

DATASET_ID = 296
"""UCI Machine Learning Repository id of Diabetes 130-US Hospitals for Years 1999-2008."""

DEFAULT_DATA_PATH = Path("data/raw/diabetes_130.parquet")
DEFAULT_OUT_DIR = Path("artifacts")
DEFAULT_SEED = 42

ID_COLUMN = "encounter_id"
GROUP_COLUMN = "patient_nbr"
TARGET_COLUMN = "readmitted"
POSITIVE_LABEL = "<30"
TARGET_VALUES = ("NO", ">30", "<30")

# Discharge dispositions after which a 30-day readmission is impossible:
# expired (11, 19, 20, 21) and hospice (13, 14). Keeping them would teach the model a fake signal.
EXCLUDED_DISCHARGE_IDS = frozenset({11, 13, 14, 19, 20, 21})
INVALID_GENDER = "Unknown/Invalid"

# About 97% missing in the source data, so it carries no usable signal.
DROPPED_COLUMNS = ("weight",)

DRUG_COLUMNS = (
    "metformin",
    "repaglinide",
    "nateglinide",
    "chlorpropamide",
    "glimepiride",
    "acetohexamide",
    "glipizide",
    "glyburide",
    "tolbutamide",
    "pioglitazone",
    "rosiglitazone",
    "acarbose",
    "miglitol",
    "troglitazone",
    "tolazamide",
    "examide",
    "citoglipton",
    "insulin",
    "glyburide-metformin",
    "glipizide-metformin",
    "glimepiride-pioglitazone",
    "metformin-rosiglitazone",
    "metformin-pioglitazone",
)
DRUG_VALUES = ("No", "Steady", "Up", "Down")

NUMERIC_COLUMNS = (
    "time_in_hospital",
    "num_lab_procedures",
    "num_procedures",
    "num_medications",
    "number_outpatient",
    "number_emergency",
    "number_inpatient",
    "number_diagnoses",
)
CODE_COLUMNS = ("admission_type_id", "discharge_disposition_id", "admission_source_id")
LOW_CARDINALITY_COLUMNS = (
    "race",
    "gender",
    "max_glu_serum",
    "A1Cresult",
    "change",
    "diabetesMed",
    *CODE_COLUMNS,
    *DRUG_COLUMNS,
)
HIGH_CARDINALITY_COLUMNS = ("diag_1", "diag_2", "diag_3", "medical_specialty", "payer_code")

AGE_COLUMN = "age"
AGE_BRACKETS = tuple(f"[{lo}-{lo + 10})" for lo in range(0, 100, 10))

ENGINEERED_COLUMNS = ("age_bracket", "total_prior_visits", "n_med_changes", "n_meds_prescribed")

FEATURE_COLUMNS = (
    AGE_COLUMN,
    *NUMERIC_COLUMNS,
    *LOW_CARDINALITY_COLUMNS,
    *HIGH_CARDINALITY_COLUMNS,
)
"""Columns the model reads, before feature engineering."""
