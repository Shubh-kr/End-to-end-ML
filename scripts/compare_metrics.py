"""Fail if two training runs with the same seed produced different results."""

from __future__ import annotations

import json
import sys
from pathlib import Path

KEYS = ("test", "test_uncalibrated", "model", "baseline", "splits", "cohort")


def main(first: str, second: str) -> int:
    a, b = (json.loads(Path(p).read_text()) for p in (first, second))
    differing = [key for key in KEYS if a.get(key) != b.get(key)]
    if differing:
        print(f"Runs differ in: {', '.join(differing)}")
        return 1
    print("Both runs produced identical metrics.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:3]))
