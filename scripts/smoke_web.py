"""Smoke test for the web app container, run by scripts/smoke_stack.sh.

    python3 scripts/smoke_web.py WEB_URL

Checks from outside that Streamlit is up and serves its page. Run inside the web container
(``docker exec -i smoke-web python - < scripts/smoke_web.py --inside``) it also signs in and
scores through the app's own client, which proves the container can reach both services.
Standard library only outside the container.
"""

from __future__ import annotations

import os
import sys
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
}


def check(name: str, ok: bool) -> None:
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        sys.exit(1)


def outside(base: str) -> None:
    with urllib.request.urlopen(f"{base}/_stcore/health", timeout=10) as response:  # noqa: S310
        check("web /_stcore/health", response.status == 200)
    with urllib.request.urlopen(f"{base}/", timeout=10) as response:  # noqa: S310
        page = response.read().decode()
        check("web page loads", response.status == 200 and "<title>" in page)


def inside() -> None:
    from readmission_web.client import ApiClient, SessionExpiredError, SignInError
    from readmission_web.settings import WebSettings, base

    settings = WebSettings()
    client = ApiClient(base(settings.auth_url), base(settings.model_url), timeout=10)
    check("web reaches the model service", "model_version" in client.model_info())
    try:
        client.sign_in(os.environ["SMOKE_USER"], "not the password")
        check("web: wrong password refused", False)
    except SignInError:
        check("web: wrong password refused", True)
    token = client.sign_in(os.environ["SMOKE_USER"], os.environ["SMOKE_PASSWORD"])
    check("web signs in", token.scope == "predict")
    result = client.explain(token, EXAMPLE)
    check("web scores and explains", 0 <= result["probability"] <= 1 and result["contributions"])
    try:
        client.predict(None, EXAMPLE)
        check("web: no token, no request", False)
    except SessionExpiredError:
        check("web: no token, no request", True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        inside()
    else:
        outside(sys.argv[1].rstrip("/"))
