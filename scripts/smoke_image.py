"""Check a running model service container: health, model info, one score, one explanation, and
that a bad request is refused. Used by CI after building the image.

Usage: python scripts/smoke_image.py http://127.0.0.1:8000
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

EXAMPLE = {
    "age": "[70-80)",
    "gender": "Female",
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
}


def call(base: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(  # noqa: S310 (the URL is the local container)
        base + path, data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def check(ok: bool, detail: object) -> None:
    if not ok:
        raise SystemExit(f"smoke check failed: {detail}")


def wait_for(base: str, seconds: int = 90) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if call(base, "/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    raise SystemExit("service did not become healthy")


def main(base: str) -> None:
    wait_for(base)
    status, info = call(base, "/model")
    check(status == 200, info)
    print(f"model {info['model_version']} sha256 {info['model_sha256'][:12]}")

    status, score = call(base, "/predict", EXAMPLE)
    check(status == 200 and 0 <= score["probability"] <= 1, score)
    print(f"predict: {score['probability']:.4f} flagged={score['flagged']}")

    status, why = call(base, "/explain", EXAMPLE)
    check(status == 200 and bool(why["contributions"]), why)
    print("explain: " + ", ".join(c["feature"] for c in why["contributions"][:3]))

    status, _ = call(base, "/predict", {**EXAMPLE, "discharge_disposition_id": 11})
    check(status == 422, status)
    print("bad input refused with 422")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
