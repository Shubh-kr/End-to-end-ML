"""Check running auth and model service containers together: sign-in, token checks, one score,
one explanation, and that bad requests are refused. Used by CI after building the images, through
scripts/smoke_stack.sh, which starts both containers with a throwaway key and user.

Usage: SMOKE_USER=... SMOKE_PASSWORD=... python scripts/smoke_services.py AUTH_URL MODEL_URL
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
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


def call(
    base: str, path: str, body: dict | None = None, token: str | None = None
) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(base + path, data=data, headers=headers)  # noqa: S310
    return _send(request)


def sign_in(auth: str, user: str, password: str) -> tuple[int, dict]:
    form = urllib.parse.urlencode({"username": user, "password": password}).encode()
    request = urllib.request.Request(  # noqa: S310 (the URL is the local container)
        auth + "/token",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return _send(request)


def _send(request: urllib.request.Request) -> tuple[int, dict]:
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


def main(auth: str, model: str) -> None:
    user, password = os.environ["SMOKE_USER"], os.environ["SMOKE_PASSWORD"]
    wait_for(auth)
    wait_for(model)

    status, info = call(model, "/model")
    check(status == 200, info)
    print(f"model {info['model_version']} sha256 {info['model_sha256'][:12]}")

    status, _ = call(model, "/predict", EXAMPLE)
    check(status == 401, status)
    print("no token: 401")

    status, _ = sign_in(auth, user, password + "x")
    check(status == 401, status)
    print("wrong password: 401")

    status, issued = sign_in(auth, user, password)
    check(status == 200 and issued.get("scope") == "predict", status)
    token = issued["access_token"]
    print(f"signed in: token for {issued['expires_in']} seconds")

    head, body, signature = token.split(".")
    tampered = f"{head}.{body}.{signature[:-4]}AAAA"
    status, _ = call(model, "/predict", EXAMPLE, token=tampered)
    check(status == 401, status)
    print("tampered token: 401")

    status, score = call(model, "/predict", EXAMPLE, token=token)
    check(status == 200 and 0 <= score["probability"] <= 1, score)
    print(f"predict: {score['probability']:.4f} flagged={score['flagged']}")

    status, batch = call(model, "/predict/batch", {"encounters": [EXAMPLE, EXAMPLE]}, token=token)
    check(status == 200 and len(batch["predictions"]) == 2, batch)
    print("batch: 2 scores")

    status, why = call(model, "/explain", EXAMPLE, token=token)
    check(status == 200 and bool(why["contributions"]), why)
    print("explain: " + ", ".join(c["feature"] for c in why["contributions"][:3]))

    status, _ = call(model, "/predict", {**EXAMPLE, "discharge_disposition_id": 11}, token=token)
    check(status == 422, status)
    print("bad input refused with 422")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
