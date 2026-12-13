from __future__ import annotations

import pandas as pd
import pytest

from readmission_risk.cohort import build_cohort
from readmission_risk.split import (
    LeakageError,
    assert_no_group_overlap,
    patient_split,
    sample_patients,
)


def test_patient_split_keeps_patients_together(raw: pd.DataFrame) -> None:
    cohort = build_cohort(raw)
    train_idx, test_idx = patient_split(cohort.groups, cohort.y, 0.2, seed=1)
    train_patients = set(cohort.groups.iloc[train_idx])
    test_patients = set(cohort.groups.iloc[test_idx])
    assert not train_patients & test_patients
    assert len(train_idx) + len(test_idx) == len(cohort.groups)


def test_overlap_is_caught() -> None:
    with pytest.raises(LeakageError):
        assert_no_group_overlap([1, 2, 3], [3, 4])


def test_sample_keeps_whole_patients(raw: pd.DataFrame) -> None:
    cohort = build_cohort(raw)
    keep = sample_patients(cohort.groups, 0.3, seed=0)
    kept_patients = set(cohort.groups.iloc[keep])
    assert cohort.groups.isin(kept_patients).sum() == len(keep)
    assert 0 < len(keep) < len(cohort.groups)


def test_sample_rejects_bad_fraction(raw: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="fraction"):
        sample_patients(build_cohort(raw).groups, 0, seed=0)
