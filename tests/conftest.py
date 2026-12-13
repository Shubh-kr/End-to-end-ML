from __future__ import annotations

import pandas as pd
import pytest

from readmission_risk.synthetic import make_synthetic


@pytest.fixture(scope="session")
def raw_df() -> pd.DataFrame:
    return make_synthetic(1500, seed=7)


@pytest.fixture
def raw(raw_df: pd.DataFrame) -> pd.DataFrame:
    return raw_df.copy()
