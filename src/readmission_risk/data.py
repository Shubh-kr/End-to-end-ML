"""Download and load the raw dataset."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from readmission_risk.config import DATASET_ID, GROUP_COLUMN, ID_COLUMN, TARGET_COLUMN

MISSING_TOKENS = ("?",)
"""The source CSV marks missing values with '?'."""


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with clean column names and missing-value tokens turned into NaN."""
    out = df.copy()
    out.columns = [str(c).strip() for c in out.columns]
    return out.replace(list(MISSING_TOKENS), np.nan)


def download(path: Path) -> Path:
    """Fetch the dataset from the UCI repository and save it as Parquet at ``path``."""
    from ucimlrepo import fetch_ucirepo  # imported here so tests never need the network

    dataset = fetch_ucirepo(id=DATASET_ID)
    df = dataset.data.original
    if df is None or GROUP_COLUMN not in df.columns:
        parts = [
            p
            for p in (dataset.data.ids, dataset.data.features, dataset.data.targets)
            if p is not None
        ]
        df = pd.concat(parts, axis=1)
    missing = {ID_COLUMN, GROUP_COLUMN, TARGET_COLUMN} - set(df.columns)
    if missing:
        raise ValueError(f"Downloaded data lacks required columns: {sorted(missing)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    normalize(df).to_parquet(path, index=False)
    return path


def load(path: Path) -> pd.DataFrame:
    """Load the raw Parquet file written by :func:`download`."""
    return normalize(pd.read_parquet(path))


def file_sha256(path: Path) -> str:
    """Return the SHA-256 of a file, recorded with each run so results trace back to their data."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
