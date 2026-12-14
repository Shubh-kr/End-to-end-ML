from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from readmission_risk.api.main import create_app
from readmission_risk.api.schemas import MAX_BATCH_ROWS, Encounter
from readmission_risk.api.service import ModelService, encounters_frame
from readmission_risk.api.settings import Settings
from readmission_risk.config import FEATURE_COLUMNS
from readmission_risk.train import METRICS_FILENAME, MODEL_FILENAME
from tests.api_helpers import EXAMPLE, bearer, load_service, mint, secured_app, train_small


@pytest.fixture(scope="module")
def model_dir(raw_df: pd.DataFrame, tmp_path_factory) -> Path:
    return train_small(raw_df, tmp_path_factory.mktemp("api-model"))


@pytest.fixture(scope="module")
def service(model_dir: Path) -> ModelService:
    return load_service(model_dir)


@pytest.fixture(scope="module")
def client(service: ModelService):
    app = secured_app(service, explain_top_k=5)
    with TestClient(app, headers=bearer(mint())) as test_client:
        yield test_client


def test_health_and_model_info(client: TestClient, service: ModelService) -> None:
    assert client.get("/health").json() == {"status": "ok", "model_version": "test-model"}
    info = client.get("/model").json()
    assert info["model_version"] == "test-model"
    assert info["threshold"] == pytest.approx(service.threshold)
    assert len(info["model_sha256"]) == 64
    assert set(info["test_metrics"]) >= {"roc_auc", "average_precision", "brier"}


def test_predict_returns_a_probability_and_flag(client: TestClient) -> None:
    body = client.post("/predict", json=EXAMPLE).json()
    assert 0 <= body["probability"] <= 1
    assert body["flagged"] == (body["probability"] >= body["threshold"])
    assert body["model_version"] == "test-model"


def test_predict_matches_the_model_directly(client: TestClient, service: ModelService) -> None:
    expected = service.model.predict_proba(encounters_frame([Encounter(**EXAMPLE)]))[0, 1]
    assert client.post("/predict", json=EXAMPLE).json()["probability"] == pytest.approx(expected)


def test_batch_keeps_order_and_matches_single_scores(client: TestClient) -> None:
    rows = [
        EXAMPLE,
        {**EXAMPLE, "number_inpatient": 0, "discharge_disposition_id": 1},
        {**EXAMPLE, "age": "[30-40)", "diag_1": None, "A1Cresult": "None"},
    ]
    batch = client.post("/predict/batch", json={"encounters": rows}).json()["predictions"]
    singles = [client.post("/predict", json=row).json()["probability"] for row in rows]
    assert [p["probability"] for p in batch] == pytest.approx(singles)


def test_batch_size_limits(client: TestClient) -> None:
    assert client.post("/predict/batch", json={"encounters": []}).status_code == 422
    too_many = {"encounters": [EXAMPLE] * (MAX_BATCH_ROWS + 1)}
    assert client.post("/predict/batch", json=too_many).status_code == 422


def test_explain_adds_up_to_the_model_score(client: TestClient, service: ModelService) -> None:
    result = service.explain(Encounter(**EXAMPLE), top_k=1000)
    X = encounters_frame([Encounter(**EXAMPLE)])
    logit = service.pipeline.decision_function(X)[0]
    total = result["base_value"] + sum(c["contribution"] for c in result["contributions"])
    assert total == pytest.approx(logit, abs=1e-6)

    body = client.post("/explain", json=EXAMPLE).json()
    assert len(body["contributions"]) == 5
    sizes = [abs(c["contribution"]) for c in body["contributions"]]
    assert sizes == sorted(sizes, reverse=True)
    names = {c["feature"] for c in body["contributions"]}
    assert not any(name.startswith(("race_", "insulin_")) for name in names)


def test_explain_shows_values_as_sent(service: ModelService) -> None:
    result = service.explain(Encounter(**EXAMPLE), top_k=1000)
    values = {c["feature"]: c["value"] for c in result["contributions"]}
    assert values["age_bracket"] == "[70-80)"
    assert values["discharge_disposition_id"] == 3
    assert values["total_prior_visits"] == 3


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("discharge_disposition_id", 11),
        ("discharge_disposition_id", 13),
        ("time_in_hospital", 0),
        ("number_inpatient", 101),
        ("age", "[70-80]"),
        ("gender", "Unknown/Invalid"),
        ("diag_1", "250.833"),
        ("diag_1", "DROP TABLE"),
        ("payer_code", "mc"),
        ("insulin", "Maybe"),
        ("readmitted", "<30"),
        ("patient_nbr", 12),
    ],
)
def test_bad_input_is_rejected(client: TestClient, field: str, value: object) -> None:
    response = client.post("/predict", json={**EXAMPLE, field: value})
    assert response.status_code == 422
    assert field in {err["loc"][-1] for err in response.json()["detail"]}


def test_missing_required_field_is_rejected(client: TestClient) -> None:
    body = {k: v for k, v in EXAMPLE.items() if k != "number_inpatient"}
    assert client.post("/predict", json=body).status_code == 422


def test_none_lab_results_mean_not_measured() -> None:
    encounter = Encounter(**{**EXAMPLE, "A1Cresult": "None", "max_glu_serum": "None"})
    assert encounter.a1c_result is None
    assert encounter.max_glu_serum is None


def test_frame_has_training_columns_in_order() -> None:
    frame = encounters_frame([Encounter(**EXAMPLE)])
    assert list(frame.columns) == list(FEATURE_COLUMNS)
    assert frame.loc[0, "A1Cresult"] == ">8"
    assert frame.loc[0, "glyburide-metformin"] == "No"
    assert pd.isna(frame.loc[0, "max_glu_serum"])


def test_settings_come_from_the_environment(monkeypatch, model_dir: Path) -> None:
    monkeypatch.setenv("MODEL_PATH", str(model_dir / MODEL_FILENAME))
    monkeypatch.setenv("METRICS_PATH", str(model_dir / METRICS_FILENAME))
    monkeypatch.setenv("MODEL_VERSION", "v9.9.9-model")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    with TestClient(create_app()) as test_client:
        assert test_client.get("/health").json()["model_version"] == "v9.9.9-model"


def test_service_refuses_a_missing_model(tmp_path: Path) -> None:
    settings = Settings(
        model_path=tmp_path / "nope.skops", metrics_path=tmp_path / "nope.json", auth_disabled=True
    )
    with pytest.raises(FileNotFoundError), TestClient(create_app(settings)):
        pass


def test_openapi_lists_every_endpoint() -> None:
    paths = create_app(Settings(auth_disabled=True)).openapi()["paths"]
    assert set(paths) == {"/health", "/model", "/predict", "/predict/batch", "/explain"}


def test_api_does_not_import_training_packages() -> None:
    code = (
        "import sys, readmission_risk.api.main; "
        "print(sorted(m for m in ('mlflow', 'optuna', 'pandera', 'jinja2', 'ucimlrepo') "
        "if m in sys.modules))"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"


def test_probabilities_are_finite(service: ModelService) -> None:
    scores = service.predict([Encounter(**EXAMPLE)] * 3)
    assert all(np.isfinite(p) for p, _ in scores)


def test_api_docs_page_lists_endpoints_and_fields(tmp_path: Path) -> None:
    from readmission_risk.apidocs import build_api_docs

    page = build_api_docs(tmp_path, model_version="v0.0.0-test").read_text()
    for path in ("/health", "/model", "/predict", "/predict/batch", "/explain"):
        assert f"<code>{path}</code>" in page
    for field in ("A1Cresult", "glyburide-metformin", "discharge_disposition_id"):
        assert f"<code>{field}</code>" in page
    assert "except 11, 13, 14, 19, 20, 21" in page
    assert "<script" not in page
    assert (tmp_path / "openapi.json").exists()
