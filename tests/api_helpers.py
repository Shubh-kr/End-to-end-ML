"""A small model trained on synthetic rows and a throwaway signing key, shared by the API tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pandas as pd
from fastapi import FastAPI

from readmission_auth.keys import SigningKey, new_private_key_pem
from readmission_risk.api.auth import StaticKeys, TokenVerifier
from readmission_risk.api.main import create_app
from readmission_risk.api.service import ModelService
from readmission_risk.api.settings import Settings
from readmission_risk.train import METRICS_FILENAME, MODEL_FILENAME, TrainConfig, train

EXAMPLE = {
    "age": "[70-80)",
    "gender": "Female",
    "race": "Caucasian",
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
    "diag_2": "250.83",
    "diag_3": "V57",
    "medical_specialty": "InternalMedicine",
    "payer_code": "MC",
    "A1Cresult": ">8",
    "insulin": "Up",
}


def train_small(raw_df: pd.DataFrame, out: Path) -> Path:
    config = TrainConfig(seed=3, trials=2, cv_folds=2, out_dir=out, use_mlflow=False)
    train(raw_df, config)
    assert (out / MODEL_FILENAME).exists()
    return out


def load_service(out: Path) -> ModelService:
    return ModelService.from_files(out / MODEL_FILENAME, out / METRICS_FILENAME, "test-model")


# Token helpers. The key pair is made fresh for each test run and never written to disk.
TEST_KEY = SigningKey.from_pem(new_private_key_pem())
ISSUER = "readmission-risk-auth"
AUDIENCE = "readmission-risk-api"
# Placeholder only: tests pass their own verifier, so this address is never fetched.
JWKS_URL = "https://auth.invalid/.well-known/jwks.json"


def verifier_for(key: SigningKey = TEST_KEY) -> TokenVerifier:
    return TokenVerifier(StaticKeys(key.jwks()), issuer=ISSUER, audience=AUDIENCE)


def mint(
    scope: str = "predict",
    key: SigningKey = TEST_KEY,
    lifetime: timedelta = timedelta(minutes=15),
    now: datetime | None = None,
    headers: dict[str, Any] | None = None,
    drop: tuple[str, ...] = (),
    **claims: Any,
) -> str:
    """A token like the auth service's, with any claim overridden or dropped."""
    now = now or datetime.now(UTC)
    body: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "demo",
        "scope": scope,
        "iat": now,
        "nbf": now,
        "exp": now + lifetime,
        "jti": "test",
        **claims,
    }
    for name in drop:
        body.pop(name, None)
    return jwt.encode(
        body, key.signer, algorithm="EdDSA", headers={"kid": key.kid, **(headers or {})}
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def secured_app(service: ModelService, **settings: Any) -> FastAPI:
    """The model service with token checks on, trusting ``TEST_KEY``."""
    return create_app(
        Settings(auth_disabled=False, auth_jwks_url=JWKS_URL, **settings),
        service=service,
        verifier=verifier_for(),
    )
