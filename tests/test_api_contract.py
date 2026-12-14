"""Schemathesis contract tests: generated requests must get documented, well-formed answers."""

from __future__ import annotations

import pandas as pd
import pytest
import schemathesis
from hypothesis import HealthCheck, settings

from readmission_risk.api.main import create_app
from readmission_risk.api.settings import Settings
from tests.api_helpers import load_service, train_small


@pytest.fixture(scope="module")
def api_app(raw_df: pd.DataFrame, tmp_path_factory):
    service = load_service(train_small(raw_df, tmp_path_factory.mktemp("contract-model")))
    return create_app(Settings(), service=service)


schema = schemathesis.pytest.from_fixture("api_schema")


@pytest.fixture(scope="module")
def api_schema(api_app):
    return schemathesis.openapi.from_asgi("/openapi.json", api_app)


@schema.parametrize()
@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
def test_api_contract(case) -> None:
    case.call_and_validate()
