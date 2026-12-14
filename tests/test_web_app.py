"""The Streamlit pages, run headless with Streamlit's AppTest and a fake service client."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from readmission_web import runtime
from readmission_web.client import (
    FieldError,
    InvalidInputError,
    SessionExpiredError,
    SignInError,
    Token,
    UnavailableError,
)
from readmission_web.csvfile import sample_csv
from readmission_web.settings import WebSettings

APP = Path(runtime.__file__).with_name("app.py")
PASSWORD = "correct horse battery"  # made up for the tests

INFO = {
    "model_version": "v9.9.9-model",
    "threshold": 0.1554,
    "trained_at": "2026-12-14T10:00:00Z",
    "test_metrics": {"roc_auc": 0.6817, "average_precision": 0.2398, "brier": 0.0951},
    "test_at_threshold": {"flagged_rate": 0.31, "precision": 0.19, "recall": 0.52},
}
EXPLAINED = {
    "probability": 0.2412,
    "flagged": True,
    "threshold": 0.1554,
    "model_version": "v9.9.9-model",
    "base_value": -2.1,
    "contributions": [
        {"feature": "number_inpatient", "value": 2, "contribution": 0.41},
        {"feature": "discharge_disposition_id", "value": 3, "contribution": 0.22},
        {"feature": "age_bracket", "value": "[70-80)", "contribution": -0.05},
    ],
}


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.fail_with: Exception | None = None

    def _maybe_fail(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def sign_in(self, username: str, password: str) -> Token:
        self.calls.append(("sign_in", username))
        if (username, password) != ("demo", PASSWORD):
            raise SignInError("Wrong user name or password.")
        return Token(value="fake-token", expires_at=time.time() + 900, scope="predict")

    def model_info(self) -> dict[str, Any]:
        self._maybe_fail()
        return INFO

    def explain(self, token: Token | None, encounter: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("explain", encounter))
        assert token is not None
        self._maybe_fail()
        return EXPLAINED

    def predict_batch(self, token: Token | None, rows: list[dict[str, Any]]) -> dict[str, Any]:
        self.calls.append(("batch", rows))
        self._maybe_fail()
        predictions = [{"probability": 0.1 * (i + 1), "flagged": i > 0} for i in range(len(rows))]
        return {"predictions": predictions, "threshold": 0.1554, "model_version": "v9.9.9-model"}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient()
    settings = WebSettings(
        auth_url="http://auth.test",
        model_url="http://model.test",
        sign_in_attempts=2,
        sign_in_lockout_seconds=60,
    )
    monkeypatch.setattr(runtime, "get_client", lambda: client)
    monkeypatch.setattr(runtime, "get_settings", lambda: settings)
    return client


def start() -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=30)
    app.run()
    assert not app.exception, app.exception
    return app


def sign_in(app: AppTest, user: str = "demo", password: str = PASSWORD) -> AppTest:
    app.text_input[0].input(user)
    app.text_input[1].input(password)
    app.button[0].click()
    app.run()
    assert not app.exception, app.exception
    return app


def go(app: AppTest, page: str) -> AppTest:
    app.sidebar.radio[0].set_value(page)
    app.run()
    assert not app.exception, app.exception
    return app


def texts(elements) -> str:
    return " ".join(str(element.value) for element in elements)


def test_signed_out_users_see_only_sign_in_and_about(fake: FakeClient) -> None:
    app = start()
    assert list(app.sidebar.radio[0].options) == ["Sign in", "About the model"]
    assert app.title[0].value == "Sign in"
    assert app.text_input[1].proto.type == app.text_input[1].proto.PASSWORD


def test_wrong_password_then_lockout(fake: FakeClient) -> None:
    app = sign_in(start(), password="wrong password")
    assert "Wrong user name or password" in texts(app.error)
    app = sign_in(app, password="still wrong")
    assert "Too many failed attempts" in texts(app.warning)
    assert app.button[0].disabled
    # Even the right password is not sent while locked out.
    calls = len(fake.calls)
    app.run()
    assert len(fake.calls) == calls


def test_sign_in_keeps_no_password_in_the_session(fake: FakeClient) -> None:
    app = sign_in(start())
    assert list(app.sidebar.radio[0].options) == [
        "Score one patient",
        "Score a CSV file",
        "About the model",
    ]
    assert "Signed in as demo" in texts(app.sidebar.caption)
    # Once the sign-in form is gone, so is the password: Streamlit drops the state of widgets
    # that are no longer drawn.
    stored = [str(value) for value in app.session_state.values()]
    stored += [str(widget) for widget in app.session_state._state.get_widget_states()]
    assert any("Score one patient" in value for value in stored)
    assert not any(PASSWORD in value for value in stored)


def test_score_one_patient_shows_the_score_and_reasons(fake: FakeClient) -> None:
    app = sign_in(start())
    assert app.title[0].value == "Score one patient"
    app.number_input(key="f_time_in_hospital").set_value(9)
    app.text_input(key="f_diag_1").input(" 428 ")
    app.button[0].click()  # Score this patient
    app.run()
    assert not app.exception, app.exception

    name, encounter = fake.calls[-1]
    assert name == "explain"
    assert encounter["time_in_hospital"] == 9
    assert encounter["diag_1"] == "428"
    assert "diag_2" not in encounter  # blank optional fields are left out
    assert "race" not in encounter  # "Not recorded"
    assert encounter["discharge_disposition_id"] == 1
    assert encounter["insulin"] == "No"

    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Chance of readmission within 30 days"] == "24.1%"
    assert metrics["Follow-up threshold"] == "15.5%"
    assert "flag for follow-up" in texts(app.warning)
    assert app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")
    table = app.dataframe[0].value
    assert list(table["Input"]) == ["Inpatient stays, past year", "Discharged to", "Age"]
    assert list(table["Value"]) == ["2", "Skilled nursing facility", "[70-80)"]


def test_refused_values_are_listed_by_field(fake: FakeClient) -> None:
    app = sign_in(start())
    fake.fail_with = InvalidInputError([FieldError(None, "diag_1", "String should match")])
    app.button[0].click()
    app.run()
    assert "could not score" in texts(app.error)
    assert "Main diagnosis \\(ICD\\-9\\): String should match" in texts(app.markdown)


def test_expired_session_returns_to_sign_in(fake: FakeClient) -> None:
    app = sign_in(start())
    fake.fail_with = SessionExpiredError("Your session has ended. Please sign in again.")
    app.button[0].click()
    app.run()
    assert not app.exception, app.exception
    assert app.title[0].value == "Sign in"
    assert "session has ended" in texts(app.info)
    assert "token" not in app.session_state


def test_csv_upload_scores_and_offers_results(fake: FakeClient) -> None:
    app = go(sign_in(start()), "Score a CSV file")
    assert app.title[0].value == "Score a CSV file"
    app.file_uploader[0].set_value(("rows.csv", sample_csv(), "text/csv"))
    app.run()
    assert not app.error
    score = next(b for b in app.button if b.label.startswith("Score 3"))
    score.click()
    app.run()
    assert not app.exception, app.exception

    name, rows = fake.calls[-1]
    assert name == "batch"
    assert len(rows) == 3
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Rows scored"] == "3"
    assert metrics["At or above the 15.5% threshold"] == "2"
    assert len(app.dataframe[0].value) == 3


def test_csv_with_bad_rows_is_not_sent(fake: FakeClient) -> None:
    app = go(sign_in(start()), "Score a CSV file")
    bad = sample_csv().replace(b"[50-60),Male", b"[50-60),Male", 1).replace(b",2,30,", b",two,30,")
    app.file_uploader[0].set_value(("rows.csv", bad, "text/csv"))
    app.run()
    assert "need fixing" in texts(app.error)
    assert "Row 2, column time\\_in\\_hospital" in texts(app.markdown)
    assert not any(b.label.startswith("Score") for b in app.button)
    assert not [c for c in fake.calls if c[0] == "batch"]


def test_about_page_shows_metrics_and_links(fake: FakeClient) -> None:
    app = go(start(), "About the model")
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Test ROC AUC"] == "0.682"
    assert metrics["Follow-up threshold"] == "15.5%"
    links = texts(app.markdown)
    assert "shubh-kr.github.io/readmission-risk-ml" in links
    assert "github.com/Shubh-kr/readmission-risk-ml/releases" in links


def test_about_page_when_the_model_service_is_down(fake: FakeClient) -> None:
    from readmission_web import pages

    pages._model_info.clear()
    fake.fail_with = UnavailableError("Could not reach the service. Try again in a minute.")
    app = go(start(), "About the model")
    assert "Could not reach the service" in texts(app.warning)
    pages._model_info.clear()


def test_sign_out_clears_the_session(fake: FakeClient) -> None:
    app = sign_in(start())
    app.sidebar.button(key="sign_out").click()
    app.run()
    assert app.title[0].value == "Sign in"
    assert "token" not in app.session_state
    assert "You are signed out" in texts(app.info)
