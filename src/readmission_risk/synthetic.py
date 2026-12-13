"""Synthetic encounters shaped like the UCI table, for tests and offline smoke runs.

The numbers are random with a little planted signal. They say nothing about real patients.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from readmission_risk.config import AGE_BRACKETS, DRUG_COLUMNS

_DIAG_CODES = ("250.83", "428", "414", "786", "410", "486", "427", "491", "V57", "715", "434")
_SPECIALTIES = (
    "InternalMedicine",
    "Emergency/Trauma",
    "Family/GeneralPractice",
    "Cardiology",
    "Surgery-General",
    "Nephrology",
)
_PAYERS = ("MC", "MD", "HM", "SP", "BC", "UN")


def make_synthetic(n_rows: int = 2000, seed: int = 0) -> pd.DataFrame:
    """Return ``n_rows`` fake encounters with every raw column the pipeline reads."""
    rng = np.random.default_rng(seed)
    n_patients = max(2, int(n_rows * 0.7))
    patient = rng.integers(1_000, 1_000 + n_patients * 10, size=n_rows)

    def pick(values, p=None, missing=0.0):
        out = rng.choice(np.array(values, dtype=object), size=n_rows, p=p)
        if missing:
            out[rng.random(n_rows) < missing] = np.nan
        return out

    df = pd.DataFrame(
        {
            "encounter_id": np.arange(10_000, 10_000 + n_rows),
            "patient_nbr": patient,
            "race": pick(
                ("Caucasian", "AfricanAmerican", "Hispanic", "Asian", "Other"), missing=0.02
            ),
            "gender": pick(("Male", "Female", "Unknown/Invalid"), p=(0.47, 0.525, 0.005)),
            "age": pick(
                AGE_BRACKETS, p=(0.01, 0.01, 0.02, 0.04, 0.10, 0.17, 0.22, 0.25, 0.15, 0.03)
            ),
            "weight": np.nan,
            "admission_type_id": rng.integers(1, 9, n_rows),
            "discharge_disposition_id": pick(
                (1, 2, 3, 6, 11, 13, 14, 18, 22, 25),
                p=(0.55, 0.03, 0.14, 0.13, 0.02, 0.01, 0.01, 0.04, 0.02, 0.05),
            ),
            "admission_source_id": pick(
                (1, 2, 4, 6, 7, 17), p=(0.29, 0.02, 0.03, 0.02, 0.57, 0.07)
            ),
            "time_in_hospital": rng.integers(1, 15, n_rows),
            "payer_code": pick(_PAYERS, missing=0.4),
            "medical_specialty": pick(_SPECIALTIES, missing=0.5),
            "num_lab_procedures": rng.integers(1, 120, n_rows),
            "num_procedures": rng.integers(0, 7, n_rows),
            "num_medications": rng.integers(1, 60, n_rows),
            "number_outpatient": rng.poisson(0.4, n_rows),
            "number_emergency": rng.poisson(0.2, n_rows),
            "number_inpatient": rng.poisson(0.6, n_rows),
            "diag_1": pick(_DIAG_CODES, missing=0.01),
            "diag_2": pick(_DIAG_CODES, missing=0.01),
            "diag_3": pick(_DIAG_CODES, missing=0.02),
            "number_diagnoses": rng.integers(1, 17, n_rows),
            "max_glu_serum": pick(("Norm", ">200", ">300"), missing=0.9),
            "A1Cresult": pick(("Norm", ">7", ">8"), missing=0.8),
        }
    )
    for drug in DRUG_COLUMNS:
        common = drug in {"metformin", "insulin", "glipizide", "glyburide"}
        p = (0.5, 0.35, 0.08, 0.07) if common else (0.97, 0.03, 0.0, 0.0)
        df[drug] = pick(("No", "Steady", "Up", "Down"), p=p)
    changed = df[list(DRUG_COLUMNS)].isin(["Up", "Down"]).any(axis=1)
    df["change"] = np.where(changed, "Ch", "No")
    df["diabetesMed"] = np.where(df[list(DRUG_COLUMNS)].ne("No").any(axis=1), "Yes", "No")

    logit = (
        -2.6
        + 0.45 * df["number_inpatient"]
        + 0.04 * df["time_in_hospital"]
        + 0.6 * df["diag_1"].eq("428")
        + 0.3 * changed
    )
    p_30 = 1 / (1 + np.exp(-logit))
    draw = rng.random(n_rows)
    df["readmitted"] = np.where(draw < p_30, "<30", np.where(draw < p_30 + 0.35, ">30", "NO"))
    return df
