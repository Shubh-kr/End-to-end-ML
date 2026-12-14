"""Patient-grouped splits. A patient's encounters never land on both sides of a split."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit


class LeakageError(RuntimeError):
    """Raised when the same patient appears in two sides of a split."""


def assert_no_group_overlap(left: Iterable[object], right: Iterable[object]) -> None:
    overlap = set(left) & set(right)
    if overlap:
        raise LeakageError(f"{len(overlap)} patients appear on both sides of the split")


def patient_split(
    groups: pd.Series, y: pd.Series, test_size: float, seed: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return positional train and test indices with no patient in both."""
    splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
    train_idx, test_idx = next(splitter.split(np.zeros(len(groups)), y, groups))
    assert_no_group_overlap(groups.iloc[train_idx], groups.iloc[test_idx])
    return train_idx, test_idx


def sample_patients(groups: pd.Series, fraction: float, seed: int) -> np.ndarray:
    """Positional indices of all encounters for a random ``fraction`` of patients."""
    if not 0 < fraction <= 1:
        raise ValueError("fraction must be in (0, 1]")
    patients = np.sort(groups.unique())
    rng = np.random.default_rng(seed)
    n_keep = max(1, round(len(patients) * fraction))
    chosen = rng.choice(patients, size=n_keep, replace=False)
    return np.flatnonzero(groups.isin(chosen).to_numpy())
