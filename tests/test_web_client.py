"""The web app's client against the real auth and model services, run in-process."""

from __future__ import annotations

import time
from collections.abc import Iterator

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from readmission_auth.keys import new_private_key_pem
from readmission_auth.main import create_app as create_auth_app
from readmission_auth.settings import AuthSettings
from readmission_auth.tokens import hash_password
from readmission_risk.api.auth import StaticKeys, TokenVerifier
from readmission_risk.api.main import create_app as create_model_app
from readmission_risk.api.settings import Settings
from readmission_web.client import (
    ApiClient,
    InvalidInputError,
    NotAllowedError,
    ServiceError,
    SessionExpiredError,
    SignInError,
    Token,
    TooManyRequestsError,
    UnavailableError,
)
from tests.api_helpers import AUDIENCE, EXAMPLE, ISSUER, JWKS_URL, load_service, train_small

PASSWORD = "correct horse battery"  # made up for the tests
HASH = hash_password(PASSWORD)


def auth_settings(**overrides) -> AuthSettings:
    values = {
        "auth_signing_key": new_private_key_pem().decode(),
        "auth_demo_users": {"demo": {"password_hash": HASH}},
        "auth_token_rate_limit": "1000/minute",
        **overrides,
    }
    return AuthSettings(**values)


@pytest.fixture(scope="module")
def client(raw_df: pd.DataFrame, tmp_path_factory) -> Iterator[ApiClient]:
    service = load_service(train_small(raw_df, tmp_path_factory.mktemp("web-model")))
    with TestClient(create_auth_app(auth_settings())) as auth_http:
        jwks = auth_http.get("/.well-known/jwks.json").json()
        verifier = TokenVerifier(StaticKeys(jwks), issuer=ISSUER, audience=AUDIENCE)
        settings = Settings(
            auth_disabled=False, auth_jwks_url=JWKS_URL, rate_limit="1000/minute", explain_top_k=5
        )
        app = create_model_app(settings, service=service, verifier=verifier)
        with TestClient(app) as model_http:
            yield ApiClient(
                "http://auth", "http://model", auth_http=auth_http, model_http=model_http
            )


@pytest.fixture(scope="module")
def token(client: ApiClient) -> Token:
    return client.sign_in("demo", PASSWORD)


def test_sign_in_gives_a_15_minute_token(token: Token) -> None:
    assert token.scope == "predict"
    assert 890 < token.seconds_left() <= 900
    assert not token.expired()
    assert token.value not in repr(token)


@pytest.mark.parametrize(("user", "password"), [("demo", "wrong password"), ("nobody", PASSWORD)])
def test_wrong_user_or_password(client: ApiClient, user: str, password: str) -> None:
    with pytest.raises(SignInError, match="Wrong user name or password"):
        client.sign_in(user, password)


def test_empty_sign_in_is_refused(client: ApiClient) -> None:
    with pytest.raises(SignInError):
        client.sign_in("", "")


def test_predict_explain_and_batch(client: ApiClient, token: Token) -> None:
    single = client.predict(token, EXAMPLE)
    assert 0 <= single["probability"] <= 1
    assert single["model_version"] == "test-model"

    explained = client.explain(token, EXAMPLE)
    assert explained["probability"] == pytest.approx(single["probability"])
    assert 1 <= len(explained["contributions"]) <= 5

    batch = client.predict_batch(token, [EXAMPLE, {**EXAMPLE, "age": "[40-50)"}])
    assert len(batch["predictions"]) == 2
    assert batch["predictions"][0]["probability"] == pytest.approx(single["probability"])


def test_model_info_needs_no_token(client: ApiClient) -> None:
    info = client.model_info()
    assert info["model_version"] == "test-model"
    assert "roc_auc" in info["test_metrics"]


def test_missing_or_expired_token_is_not_sent(client: ApiClient, token: Token) -> None:
    with pytest.raises(SessionExpiredError):
        client.predict(None, EXAMPLE)
    old = Token(value=token.value, expires_at=time.time() - 1, scope="predict")
    with pytest.raises(SessionExpiredError):
        client.predict(old, EXAMPLE)


def test_token_the_service_refuses_ends_the_session(client: ApiClient, token: Token) -> None:
    tampered = Token(value=token.value[:-4] + "AAAA", expires_at=token.expires_at, scope="predict")
    with pytest.raises(SessionExpiredError, match="sign in again"):
        client.explain(tampered, EXAMPLE)


def test_refused_values_say_where(client: ApiClient, token: Token) -> None:
    with pytest.raises(InvalidInputError) as single:
        client.predict(token, {**EXAMPLE, "age": "old", "discharge_disposition_id": 11})
    fields = {(e.row, e.field) for e in single.value.errors}
    assert (None, "age") in fields
    assert (None, "discharge_disposition_id") in fields

    with pytest.raises(InvalidInputError) as batch:
        client.predict_batch(token, [EXAMPLE, {**EXAMPLE, "time_in_hospital": 99}])
    assert [(e.row, e.field) for e in batch.value.errors] == [(1, "time_in_hospital")]


def test_sign_in_rate_limit(raw_df: pd.DataFrame) -> None:
    with TestClient(create_auth_app(auth_settings(auth_token_rate_limit="2/minute"))) as http:
        api = ApiClient("http://auth", "http://model", auth_http=http, model_http=http)
        for _ in range(2):
            api.sign_in("demo", PASSWORD)
        with pytest.raises(TooManyRequestsError, match="Too many requests"):
            api.sign_in("demo", PASSWORD)


def _mock(handler) -> ApiClient:
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport, base_url="http://svc")
    return ApiClient("http://svc", "http://svc", auth_http=http, model_http=http)


def test_unreachable_slow_and_broken_services() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="bad gateway")

    with pytest.raises(UnavailableError, match="Could not reach"):
        _mock(refuse).model_info()
    with pytest.raises(UnavailableError, match="waking up"):
        _mock(slow).model_info()
    with pytest.raises(UnavailableError, match="HTTP 502"):
        _mock(broken).model_info()


def test_account_without_the_predict_scope() -> None:
    def forbid(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "insufficient scope"})

    token = Token(value="t", expires_at=time.time() + 600, scope="")
    with pytest.raises(NotAllowedError, match="not allowed"):
        _mock(forbid).predict(token, EXAMPLE)


def test_redirects_and_non_json_answers_are_refused() -> None:
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://elsewhere.invalid/"})

    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    with pytest.raises(ServiceError, match="HTTP 302"):
        _mock(redirect).model_info()
    with pytest.raises(ServiceError, match="not JSON"):
        _mock(html).model_info()


def test_password_is_sent_as_a_form_and_never_in_the_address() -> None:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"access_token": "t", "expires_in": 900, "scope": "predict"}
        )

    _mock(record).sign_in("demo", PASSWORD)
    request = seen[0]
    assert request.method == "POST"
    assert PASSWORD.split()[0] not in str(request.url)
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
