"""Request and response models.

The request fields mirror the raw UCI columns the model reads, with the same names, so a row of the
source table can be sent as is (minus the id, patient and outcome columns). Ranges and allowed
values come from the training data schema. Anything outside them, or of the
wrong JSON type (a string or boolean for a number, say), is rejected with a 422.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from readmission_risk.config import EXCLUDED_DISCHARGE_IDS

MAX_BATCH_ROWS = 1000

AgeBracket = Literal[
    "[0-10)",
    "[10-20)",
    "[20-30)",
    "[30-40)",
    "[40-50)",
    "[50-60)",
    "[60-70)",
    "[70-80)",
    "[80-90)",
    "[90-100)",
]
Drug = Literal["No", "Steady", "Up", "Down"]


def _none_text_to_null(value: object) -> object:
    """The source table writes "None" for a lab test that was not done. Treat it as null."""
    return None if value == "None" else value


def _whole_number(value: object) -> object:
    """JSON Schema counts 5.0 as an integer, so accept it as 5. Booleans and text stay invalid."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


WholeNumber = Annotated[int, BeforeValidator(_whole_number)]

DiagCode = Annotated[
    str,
    Field(
        pattern=r"^(?:[0-9]{1,3}|V[0-9]{2}|E[0-9]{3})(?:\.[0-9]{1,2})?$",
        description="ICD-9 code as written in the source table, for example 250.83, 428 or V57.",
        examples=["428"],
    ),
]


def _count(lo: int, hi: int, description: str) -> object:
    return Field(ge=lo, le=hi, description=description)


def _drug() -> object:
    return Field(default="No", description="Dose change for this drug during the stay.")


class Encounter(BaseModel):
    """One hospital stay of a patient with diabetes, as recorded at discharge."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        populate_by_name=True,
        json_schema_extra={
            "examples": [
                {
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
                    "diag_2": "250.02",
                    "diag_3": "401",
                    "medical_specialty": "InternalMedicine",
                    "payer_code": "MC",
                    "A1Cresult": ">8",
                    "change": "Ch",
                    "diabetesMed": "Yes",
                    "insulin": "Up",
                    "metformin": "Steady",
                }
            ]
        },
    )

    age: AgeBracket
    gender: Literal["Female", "Male"]
    race: Literal["AfricanAmerican", "Asian", "Caucasian", "Hispanic", "Other"] | None = None

    admission_type_id: WholeNumber = _count(1, 8, "Admission type code, 1 to 8.")
    discharge_disposition_id: WholeNumber = Field(
        ge=1,
        le=30,
        description="Where the patient went after discharge. Codes for death or hospice "
        f"({', '.join(map(str, sorted(EXCLUDED_DISCHARGE_IDS)))}) are refused.",
        json_schema_extra={"not": {"enum": sorted(EXCLUDED_DISCHARGE_IDS)}},
    )
    admission_source_id: WholeNumber = _count(
        1, 26, "Where the patient was admitted from, 1 to 26."
    )

    time_in_hospital: WholeNumber = _count(1, 14, "Days in hospital.")
    num_lab_procedures: WholeNumber = _count(0, 200, "Lab tests during the stay.")
    num_procedures: WholeNumber = _count(0, 20, "Procedures other than lab tests.")
    num_medications: WholeNumber = _count(0, 200, "Distinct medications given.")
    number_outpatient: WholeNumber = _count(0, 100, "Outpatient visits in the year before.")
    number_emergency: WholeNumber = _count(0, 100, "Emergency visits in the year before.")
    number_inpatient: WholeNumber = _count(0, 100, "Inpatient stays in the year before.")
    number_diagnoses: WholeNumber = _count(1, 30, "Diagnoses recorded.")

    diag_1: DiagCode | None = None
    diag_2: DiagCode | None = None
    diag_3: DiagCode | None = None
    medical_specialty: (
        Annotated[str, Field(pattern=r"^[A-Za-z&/\-]{1,64}$", examples=["InternalMedicine"])] | None
    ) = None
    payer_code: Annotated[str, Field(pattern=r"^[A-Z]{2}$", examples=["MC"])] | None = None

    max_glu_serum: Annotated[
        Literal["Norm", ">200", ">300"] | None, BeforeValidator(_none_text_to_null)
    ] = Field(default=None, description='Glucose serum test result; null or "None" if not done.')
    a1c_result: Annotated[
        Literal["Norm", ">7", ">8"] | None, BeforeValidator(_none_text_to_null)
    ] = Field(
        default=None, alias="A1Cresult", description='A1C result; null or "None" if not done.'
    )
    change: Literal["No", "Ch"] = Field(default="No", description="Any diabetes drug changed.")
    diabetes_med: Literal["No", "Yes"] = Field(default="No", alias="diabetesMed")

    metformin: Drug = _drug()
    repaglinide: Drug = _drug()
    nateglinide: Drug = _drug()
    chlorpropamide: Drug = _drug()
    glimepiride: Drug = _drug()
    acetohexamide: Drug = _drug()
    glipizide: Drug = _drug()
    glyburide: Drug = _drug()
    tolbutamide: Drug = _drug()
    pioglitazone: Drug = _drug()
    rosiglitazone: Drug = _drug()
    acarbose: Drug = _drug()
    miglitol: Drug = _drug()
    troglitazone: Drug = _drug()
    tolazamide: Drug = _drug()
    examide: Drug = _drug()
    citoglipton: Drug = _drug()
    insulin: Drug = _drug()
    glyburide_metformin: Drug = Field(default="No", alias="glyburide-metformin")
    glipizide_metformin: Drug = Field(default="No", alias="glipizide-metformin")
    glimepiride_pioglitazone: Drug = Field(default="No", alias="glimepiride-pioglitazone")
    metformin_rosiglitazone: Drug = Field(default="No", alias="metformin-rosiglitazone")
    metformin_pioglitazone: Drug = Field(default="No", alias="metformin-pioglitazone")

    @field_validator("discharge_disposition_id")
    @classmethod
    def _scored_discharge(cls, value: int) -> int:
        if value in EXCLUDED_DISCHARGE_IDS:
            raise ValueError(
                "this code means the patient died or went to hospice; "
                "the model excludes those stays and does not score them"
            )
        return value


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    encounters: list[Encounter] = Field(min_length=1, max_length=MAX_BATCH_ROWS)


class Prediction(BaseModel):
    probability: float = Field(
        ge=0, le=1, description="Calibrated chance of readmission within 30 days."
    )
    flagged: bool = Field(description="True when the probability is at or above the threshold.")


class PredictResponse(Prediction):
    threshold: float
    model_version: str


class BatchResponse(BaseModel):
    predictions: list[Prediction]
    threshold: float
    model_version: str


class Contribution(BaseModel):
    feature: str
    value: str | int | float | None = Field(description="The value the model saw.")
    contribution: float = Field(
        description="SHAP value in log-odds. Positive raises the risk, negative lowers it."
    )


class ExplainResponse(PredictResponse):
    base_value: float = Field(description="Average model output in log-odds, before any feature.")
    contributions: list[Contribution] = Field(description="Largest effects first.")
    note: str = (
        "Contributions explain the model before calibration. Calibration only rescales the "
        "score, so the direction and order of effects are the same."
    )


class ModelInfo(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_version: str
    model_sha256: str
    name: str
    threshold: float
    trained_at: str | None
    sklearn_version: str | None
    data_sha256: str | None
    test_metrics: dict[str, float]
    test_at_threshold: dict[str, object]
    top_features: list[dict[str, object]]


class Health(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    status: Literal["ok"]
    model_version: str
