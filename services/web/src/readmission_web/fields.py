"""What the model service accepts, written out for the form and the CSV reader.

This mirrors the model service's request model (``readmission_risk.api.schemas.Encounter``) so the
web image needs none of the model libraries. A test checks the two stay in step.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

AGE_BRACKETS = tuple(f"[{lo}-{lo + 10})" for lo in range(0, 100, 10))
GENDERS = ("Female", "Male")
RACES = ("AfricanAmerican", "Asian", "Caucasian", "Hispanic", "Other")
DRUG_VALUES = ("No", "Steady", "Up", "Down")
GLUCOSE_RESULTS = ("Norm", ">200", ">300")
A1C_RESULTS = ("Norm", ">7", ">8")

# Stays ending in death or hospice are excluded from the model; the service refuses these codes.
EXCLUDED_DISCHARGE_IDS = frozenset({11, 13, 14, 19, 20, 21})

# Plain names for the three code columns, after the IDs_mapping.csv file in the UCI download.
ADMISSION_TYPES = {
    1: "Emergency",
    2: "Urgent",
    3: "Elective",
    4: "Newborn",
    5: "Not available",
    6: "Not recorded",
    7: "Trauma center",
    8: "Not mapped",
}
ADMISSION_SOURCES = {
    1: "Physician referral",
    2: "Clinic referral",
    3: "HMO referral",
    4: "Transfer from a hospital",
    5: "Transfer from a skilled nursing facility",
    6: "Transfer from another health care facility",
    7: "Emergency room",
    8: "Court or law enforcement",
    9: "Not available",
    10: "Transfer from a critical access hospital",
    11: "Normal delivery",
    12: "Premature delivery",
    13: "Sick baby",
    14: "Extramural birth",
    15: "Not available",
    17: "Not recorded",
    18: "Transfer from another home health agency",
    19: "Readmission to the same home health agency",
    20: "Not mapped",
    21: "Unknown or invalid",
    22: "Transfer from hospital inpatient, same facility, separate claim",
    23: "Born inside this hospital",
    24: "Born outside this hospital",
    25: "Transfer from an ambulatory surgery center",
    26: "Transfer from hospice",
}
DISCHARGE_NAMES = {
    1: "Home",
    2: "Another short-term hospital",
    3: "Skilled nursing facility",
    4: "Intermediate care facility",
    5: "Another inpatient care institution",
    6: "Home with home health service",
    7: "Left against medical advice",
    8: "Home under a home IV provider",
    9: "Admitted as an inpatient to this hospital",
    10: "Neonate to another hospital for aftercare",
    12: "Still a patient or expected back for outpatient services",
    15: "Swing bed within this hospital",
    16: "Another institution for outpatient services",
    17: "This institution for outpatient services",
    18: "Not recorded",
    22: "Rehabilitation facility",
    23: "Long-term care hospital",
    24: "Nursing facility certified under Medicaid only",
    25: "Not mapped",
    26: "Unknown or invalid",
    27: "Federal health care facility",
    28: "Psychiatric hospital or unit",
    29: "Critical access hospital",
}

DRUGS = (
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

Kind = Literal["choice", "count", "code", "text"]


@dataclass(frozen=True)
class FieldSpec:
    """One column of the request, under the name the source table and the API use."""

    name: str
    label: str
    kind: Kind
    required: bool = False
    options: tuple[str, ...] = ()
    low: int = 0
    high: int = 0
    default: str | int | None = None
    help: str = ""


COUNTS = (
    FieldSpec("time_in_hospital", "Days in hospital", "count", True, low=1, high=14, default=4),
    FieldSpec("num_lab_procedures", "Lab tests", "count", True, low=0, high=200, default=44),
    FieldSpec("num_procedures", "Other procedures", "count", True, low=0, high=20, default=1),
    FieldSpec(
        "num_medications", "Distinct medications", "count", True, low=0, high=200, default=16
    ),
    FieldSpec(
        "number_outpatient",
        "Outpatient visits, past year",
        "count",
        True,
        low=0,
        high=100,
        default=0,
    ),
    FieldSpec(
        "number_emergency",
        "Emergency visits, past year",
        "count",
        True,
        low=0,
        high=100,
        default=0,
    ),
    FieldSpec(
        "number_inpatient",
        "Inpatient stays, past year",
        "count",
        True,
        low=0,
        high=100,
        default=0,
    ),
    FieldSpec("number_diagnoses", "Diagnoses recorded", "count", True, low=1, high=30, default=8),
)

FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("age", "Age", "choice", True, AGE_BRACKETS, default="[60-70)"),
    FieldSpec("gender", "Gender", "choice", True, GENDERS, default="Female"),
    FieldSpec("race", "Race", "choice", False, RACES, help="Leave as not recorded if unknown."),
    FieldSpec(
        "admission_type_id",
        "Admission type",
        "code",
        True,
        low=1,
        high=8,
        default=1,
    ),
    FieldSpec(
        "admission_source_id",
        "Admitted from",
        "code",
        True,
        low=1,
        high=26,
        default=7,
    ),
    FieldSpec(
        "discharge_disposition_id",
        "Discharged to",
        "code",
        True,
        low=1,
        high=30,
        default=1,
        help="Stays ending in death or hospice are not scored.",
    ),
    *COUNTS,
    FieldSpec("diag_1", "Main diagnosis (ICD-9)", "text", help="For example 428, 250.83 or V57."),
    FieldSpec("diag_2", "Second diagnosis (ICD-9)", "text"),
    FieldSpec("diag_3", "Third diagnosis (ICD-9)", "text"),
    FieldSpec(
        "medical_specialty",
        "Admitting specialty",
        "text",
        help="As written in the source table, for example InternalMedicine.",
    ),
    FieldSpec("payer_code", "Payer code", "text", help="Two capital letters, for example MC."),
    FieldSpec("max_glu_serum", "Glucose serum test", "choice", False, GLUCOSE_RESULTS),
    FieldSpec("A1Cresult", "A1C test", "choice", False, A1C_RESULTS),
    FieldSpec("change", "Any diabetes drug changed", "choice", False, ("No", "Ch"), default="No"),
    FieldSpec("diabetesMed", "Any diabetes drug", "choice", False, ("No", "Yes"), default="No"),
    *(FieldSpec(drug, drug, "choice", False, DRUG_VALUES, default="No") for drug in DRUGS),
)
"""Every column the model service accepts, in the order the form shows them."""

BY_NAME = {spec.name: spec for spec in FIELDS}

CODE_NAMES = {
    "admission_type_id": ADMISSION_TYPES,
    "admission_source_id": ADMISSION_SOURCES,
    "discharge_disposition_id": {
        code: name for code, name in DISCHARGE_NAMES.items() if code not in EXCLUDED_DISCHARGE_IDS
    },
}

# Columns of the source table that the model doesn't read. A CSV may carry them; they are skipped.
SOURCE_ONLY_COLUMNS = ("encounter_id", "patient_nbr", "readmitted", "weight")

# Plain names for the reason chart. The model service reports the original column names, plus
# four columns it works out itself.
FEATURE_NAMES = {
    "age": "Age",
    "age_bracket": "Age",
    "gender": "Gender",
    "race": "Race",
    "admission_type_id": "Admission type",
    "admission_source_id": "Admitted from",
    "discharge_disposition_id": "Discharged to",
    "time_in_hospital": "Days in hospital",
    "num_lab_procedures": "Lab tests",
    "num_procedures": "Other procedures",
    "num_medications": "Distinct medications",
    "number_outpatient": "Outpatient visits, past year",
    "number_emergency": "Emergency visits, past year",
    "number_inpatient": "Inpatient stays, past year",
    "number_diagnoses": "Diagnoses recorded",
    "total_prior_visits": "All visits, past year",
    "n_med_changes": "Number of diabetes drugs changed",
    "n_meds_prescribed": "Number of diabetes drugs prescribed",
    "diag_1": "Main diagnosis",
    "diag_2": "Second diagnosis",
    "diag_3": "Third diagnosis",
    "medical_specialty": "Admitting specialty",
    "payer_code": "Payer code",
    "max_glu_serum": "Glucose serum test",
    "A1Cresult": "A1C test",
    "change": "Any diabetes drug changed",
    "diabetesMed": "Any diabetes drug",
}


def feature_label(name: str) -> str:
    return FEATURE_NAMES.get(name, name.replace("_", " ").capitalize())


def code_label(column: str, code: int) -> str:
    names = CODE_NAMES.get(column, {})
    return f"{code}: {names[code]}" if code in names else f"Code {code}"


def value_label(name: str, value: object) -> str:
    """How a value shows next to its feature in the reason chart."""
    if value is None:
        return "not recorded"
    if name in CODE_NAMES and isinstance(value, int | float) and float(value).is_integer():
        return code_label(name, int(value)).split(": ", 1)[-1]
    return str(value)
