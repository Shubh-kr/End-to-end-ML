"""Schemathesis contract tests: generated requests must get documented, well-formed answers."""

from __future__ import annotations

import pandas as pd
import pytest
import schemathesis
from hypothesis import HealthCheck, settings

from tests.api_helpers import bearer, load_service, mint, secured_app, train_small


@pytest.fixture(scope="module")
def api_app(raw_df: pd.DataFrame, tmp_path_factory):
    service = load_service(train_small(raw_df, tmp_path_factory.mktemp("contract-model")))
    return secured_app(service, rate_limit="100000/minute")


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
    case.call_and_validate(headers=bearer(mint()))
