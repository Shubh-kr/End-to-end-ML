"""Save and load models with skops, which refuses to run arbitrary code on load (unlike pickle)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import skops.io as sio

TRUSTED_PREFIXES = ("sklearn.", "numpy.", "readmission_risk.")


class UntrustedModelError(RuntimeError):
    """Raised when a model file holds types from outside the trusted packages."""


def save_model(model: Any, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sio.dump(model, path)
    return path


def load_model(path: Path) -> Any:
    """Load a model, accepting only types from scikit-learn, NumPy and this package."""
    untrusted = sio.get_untrusted_types(file=path)
    rejected = [name for name in untrusted if not name.startswith(TRUSTED_PREFIXES)]
    if rejected:
        raise UntrustedModelError(f"Refusing to load {path}: untrusted types {rejected}")
    return sio.load(path, trusted=untrusted)
