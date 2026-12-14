"""The web app's copy of the request fields matches the model service, and needs no model code."""

from __future__ import annotations

import subprocess
import sys

import pytest

from readmission_risk import config
from readmission_risk.api.schemas import Encounter
from readmission_web.fields import (
    BY_NAME,
    CODE_NAMES,
    DISCHARGE_NAMES,
    DRUGS,
    EXCLUDED_DISCHARGE_IDS,
    FIELDS,
    code_label,
    feature_label,
    value_label,
)

SCHEMA = Encounter.model_json_schema(by_alias=True)
PROPS = SCHEMA["properties"]


def _choices(name: str) -> set[str]:
    prop = PROPS[name]
    options = prop.get("enum") or []
    for branch in prop.get("anyOf", []):
        options += branch.get("enum", [])
        if "const" in branch:
            options.append(branch["const"])
    return {option for option in options if option is not None}


def _bounds(name: str) -> tuple[int, int]:
    prop = PROPS[name]
    return prop["minimum"], prop["maximum"]


def test_same_columns_and_required_columns() -> None:
    assert sorted(spec.name for spec in FIELDS) == sorted(PROPS)
    assert len(FIELDS) == len(PROPS)
    assert {spec.name for spec in FIELDS if spec.required} == set(SCHEMA["required"])


@pytest.mark.parametrize("spec", [s for s in FIELDS if s.kind == "choice"], ids=lambda s: s.name)
def test_choices_match(spec) -> None:
    assert set(spec.options) == _choices(spec.name)


@pytest.mark.parametrize(
    "spec", [s for s in FIELDS if s.kind in ("count", "code")], ids=lambda s: s.name
)
def test_number_ranges_match(spec) -> None:
    assert (spec.low, spec.high) == _bounds(spec.name)
    if spec.default is not None:
        assert spec.low <= spec.default <= spec.high


def test_defaults_match_the_service() -> None:
    for spec in FIELDS:
        if not spec.required and spec.default is not None:
            assert PROPS[spec.name].get("default") == spec.default, spec.name


def test_code_names_match_the_training_config() -> None:
    assert DISCHARGE_NAMES == config.DISCHARGE_NAMES
    assert EXCLUDED_DISCHARGE_IDS == config.EXCLUDED_DISCHARGE_IDS
    assert tuple(DRUGS) == config.DRUG_COLUMNS
    assert not set(CODE_NAMES["discharge_disposition_id"]) & EXCLUDED_DISCHARGE_IDS
    for column, names in CODE_NAMES.items():
        low, high = _bounds(column)
        assert all(low <= code <= high for code in names), column


def test_every_model_input_has_a_plain_name() -> None:
    for column in (*config.FEATURE_COLUMNS, *config.ENGINEERED_COLUMNS):
        if column in config.DRUG_COLUMNS:
            continue
        assert feature_label(column) != column, column


def test_labels() -> None:
    assert code_label("discharge_disposition_id", 3) == "3: Skilled nursing facility"
    assert code_label("admission_source_id", 16) == "Code 16"
    assert value_label("discharge_disposition_id", 1) == "Home"
    assert value_label("discharge_disposition_id", 1.0) == "Home"
    assert value_label("diag_1", None) == "not recorded"
    assert value_label("number_inpatient", 2) == "2"
    assert BY_NAME["age"].label == "Age"


def test_web_package_imports_no_model_libraries() -> None:
    code = (
        "import sys, readmission_web.client, readmission_web.csvfile, readmission_web.charts, "
        "readmission_web.fields, readmission_web.settings\n"
        "bad = [m for m in ('sklearn', 'shap', 'skops', 'readmission_risk', 'jwt') "
        "if m in sys.modules]\n"
        "print(','.join(bad))"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == ""
