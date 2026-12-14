"""Token, scope, rate-limit, CORS and header checks on the model service."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import jwt
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from readmission_auth.keys import SigningKey, new_private_key_pem
from readmission_risk.api.auth import (
    InvalidTokenError,
    KeysUnavailableError,
    RemoteKeys,
    TokenVerifier,
)
from readmission_risk.api.main import create_app
from readmission_risk.api.service import ModelService
from readmission_risk.api.settings import Settings
from tests.api_helpers import (
    AUDIENCE,
    EXAMPLE,
    ISSUER,
    JWKS_URL,
    TEST_KEY,
    bearer,
    load_service,
    mint,
    secured_app,
    train_small,
)

SCORING = [
    ("/predict", EXAMPLE),
    ("/predict/batch", {"encounters": [EXAMPLE]}),
    ("/explain", EXAMPLE),
]
OTHER_KEY = SigningKey.from_pem(new_private_key_pem())


@pytest.fixture(scope="module")
def service(raw_df: pd.DataFrame, tmp_path_factory) -> ModelService:
    return load_service(train_small(raw_df, tmp_path_factory.mktemp("security-model")))


@pytest.fixture(scope="module")
def client(service: ModelService) -> Iterator[TestClient]:
    with TestClient(secured_app(service, rate_limit="100000/minute")) as test_client:
        yield test_client


@pytest.mark.parametrize(("path", "body"), SCORING)
def test_scoring_needs_a_token(client: TestClient, path: str, body: dict) -> None:
    response = client.post(path, json=body)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert client.post(path, json=body, headers=bearer(mint())).status_code == 200


def test_health_and_model_stay_open(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/model").status_code == 200


def test_other_auth_schemes_are_refused(client: TestClient) -> None:
    response = client.post("/predict", json=EXAMPLE, headers={"Authorization": "Basic ZGVtbzp4"})
    assert response.status_code == 401


def _refused(client: TestClient, token: str) -> str:
    response = client.post("/predict", json=EXAMPLE, headers=bearer(token))
    assert response.status_code == 401, response.text
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    return response.json()["detail"]


def test_expired_token_is_refused(client: TestClient) -> None:
    an_hour_ago = datetime.now(UTC) - timedelta(hours=1)
    assert "expired" in _refused(client, mint(now=an_hour_ago))


def test_token_just_inside_the_leeway_still_works(client: TestClient) -> None:
    now = datetime.now(UTC) - timedelta(minutes=15, seconds=3)
    assert client.post("/predict", json=EXAMPLE, headers=bearer(mint(now=now))).status_code == 200


def test_not_yet_valid_token_is_refused(client: TestClient) -> None:
    _refused(client, mint(now=datetime.now(UTC) + timedelta(minutes=5)))


def test_tampered_token_is_refused(client: TestClient) -> None:
    header, payload, signature = mint(scope="").split(".")
    claims = json.loads(jwt.utils.base64url_decode(payload))
    claims["scope"] = "predict"
    forged = jwt.utils.base64url_encode(json.dumps(claims).encode()).decode()
    _refused(client, f"{header}.{forged}.{signature}")


def test_token_from_another_key_is_refused(client: TestClient) -> None:
    _refused(client, mint(key=OTHER_KEY))
    # Another key that claims to be ours fails the signature check.
    _refused(client, mint(key=OTHER_KEY, headers={"kid": TEST_KEY.kid}))


@pytest.mark.parametrize(
    "claims", [{"iss": "someone-else"}, {"aud": "another-api"}, {"sub": 42}, {"scope": ["predict"]}]
)
def test_wrong_issuer_audience_or_claim_types_are_refused(client: TestClient, claims: dict) -> None:
    _refused(client, mint(**claims))


@pytest.mark.parametrize("claim", ["exp", "iat", "nbf", "iss", "aud", "sub"])
def test_tokens_missing_a_required_claim_are_refused(client: TestClient, claim: str) -> None:
    _refused(client, mint(drop=(claim,)))


def test_unsigned_and_hmac_tokens_are_refused(client: TestClient) -> None:
    claims = jwt.decode(mint(), options={"verify_signature": False})
    unsigned = jwt.encode(claims, key=None, algorithm="none", headers={"kid": TEST_KEY.kid})
    _refused(client, unsigned)
    # The classic confusion attack: sign with HMAC using the public key as the secret.
    hmac = jwt.encode(
        claims, TEST_KEY.public_jwk["x"], algorithm="HS256", headers={"kid": TEST_KEY.kid}
    )
    _refused(client, hmac)


def test_garbage_is_refused(client: TestClient) -> None:
    _refused(client, "not-a-token")


@pytest.mark.parametrize(("path", "body"), SCORING)
def test_token_without_the_predict_scope_is_forbidden(
    client: TestClient, path: str, body: dict
) -> None:
    for scope in ("", "read"):
        response = client.post(path, json=body, headers=bearer(mint(scope=scope)))
        assert response.status_code == 403
        assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


def test_unreachable_key_service_gives_503(service: ModelService) -> None:
    # Port 9 (discard) is closed on the test machine, so the fetch fails at once.
    keys = RemoteKeys("http://127.0.0.1:9/.well-known/jwks.json", timeout=1)
    verifier = TokenVerifier(keys, issuer=ISSUER, audience=AUDIENCE)
    app = create_app(Settings(auth_jwks_url=JWKS_URL), service=service, verifier=verifier)
    with TestClient(app) as test_client:
        response = test_client.post("/predict", json=EXAMPLE, headers=bearer(mint()))
    assert response.status_code == 503


def test_settings_need_a_jwks_address_unless_disabled(monkeypatch) -> None:
    for name in ("AUTH_JWKS_URL", "AUTH_DISABLED"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError, match="AUTH_JWKS_URL"):
        Settings()
    monkeypatch.setenv("AUTH_JWKS_URL", "http://auth:8001/.well-known/jwks.json")
    assert Settings().auth_jwks_url == "http://auth:8001/.well-known/jwks.json"


def test_disabled_checks_let_requests_through(service: ModelService) -> None:
    with TestClient(create_app(Settings(auth_disabled=True), service=service)) as test_client:
        assert test_client.post("/predict", json=EXAMPLE).status_code == 200


def test_rate_limit_answers_429(service: ModelService) -> None:
    with TestClient(secured_app(service, rate_limit="3/minute")) as test_client:
        codes = [
            test_client.post("/predict", json=EXAMPLE, headers=bearer(mint())).status_code
            for _ in range(4)
        ]
        assert codes == [200, 200, 200, 429]
        # Requests without a token count too, so they can't be used to flood the key checks.
        assert test_client.post("/predict", json=EXAMPLE).status_code == 429
        assert test_client.get("/health").status_code == 200


def test_cors_is_off_unless_origins_are_set(service: ModelService, monkeypatch) -> None:
    preflight = {
        "Origin": "https://app.example",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    with TestClient(secured_app(service)) as test_client:
        response = test_client.options("/predict", headers=preflight)
        assert "access-control-allow-origin" not in response.headers

    monkeypatch.setenv("CORS_ORIGINS", "https://app.example, https://other.example")
    with TestClient(secured_app(service)) as test_client:
        allowed = test_client.options("/predict", headers=preflight)
        assert allowed.headers["access-control-allow-origin"] == "https://app.example"
        assert "access-control-allow-credentials" not in allowed.headers
        other = test_client.options(
            "/predict", headers={**preflight, "Origin": "https://evil.example"}
        )
        assert "access-control-allow-origin" not in other.headers


def test_security_headers(client: TestClient) -> None:
    response = client.post("/predict", json=EXAMPLE, headers=bearer(mint()))
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"


def test_openapi_documents_the_token_errors(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    operation = spec["paths"]["/predict"]["post"]
    assert {"401", "403", "429"} <= set(operation["responses"])
    assert operation["security"] == [{"HTTPBearer": []}]
    assert "security" not in spec["paths"]["/model"]["get"]


class _JwksHandler(BaseHTTPRequestHandler):
    jwks: ClassVar[dict] = {}
    hits: ClassVar[int] = 0

    def do_GET(self) -> None:
        type(self).hits += 1
        body = json.dumps(type(self).jwks).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def jwks_server() -> Iterator[tuple[str, type[_JwksHandler]]]:
    handler = type("Handler", (_JwksHandler,), {"jwks": TEST_KEY.jwks(), "hits": 0})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/.well-known/jwks.json", handler
    finally:
        server.shutdown()


def test_remote_keys_are_cached_and_unknown_ids_refetch_rarely(jwks_server) -> None:
    url, handler = jwks_server
    keys = RemoteKeys(url, cache_seconds=300, refresh_floor_seconds=60)
    verifier = TokenVerifier(keys, issuer=ISSUER, audience=AUDIENCE)
    for _ in range(3):
        assert verifier.verify(mint()).subject == "demo"
    assert handler.hits == 1
    for _ in range(5):
        with pytest.raises(InvalidTokenError, match="unknown key id"):
            verifier.verify(mint(key=OTHER_KEY))
    assert handler.hits == 1  # made-up key ids don't cause a fetch each time


def test_remote_keys_pick_up_a_new_key(jwks_server) -> None:
    url, handler = jwks_server
    keys = RemoteKeys(url, cache_seconds=300, refresh_floor_seconds=0)
    verifier = TokenVerifier(keys, issuer=ISSUER, audience=AUDIENCE)
    verifier.verify(mint())
    handler.jwks = {"keys": [*TEST_KEY.jwks()["keys"], *OTHER_KEY.jwks()["keys"]]}
    assert verifier.verify(mint(key=OTHER_KEY)).subject == "demo"
    assert handler.hits == 2


def test_remote_keys_report_a_bad_key_set(jwks_server) -> None:
    url, handler = jwks_server
    handler.jwks = {"not": "a key set"}
    with pytest.raises(KeysUnavailableError):
        RemoteKeys(url).key_for(TEST_KEY.kid)


def test_static_docs_page_explains_sign_in(tmp_path: Path) -> None:
    from readmission_risk.apidocs import build_api_docs

    page = build_api_docs(tmp_path).read_text()
    assert 'id="sign-in"' in page
    assert "Authorization: Bearer" in page
