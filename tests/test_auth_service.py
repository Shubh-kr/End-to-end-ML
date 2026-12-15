"""The auth service: sign-in, tokens, public keys, settings and the key and password commands."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from readmission_auth.cli import main as auth_cli
from readmission_auth.keys import SigningKey, new_private_key_pem
from readmission_auth.main import create_app
from readmission_auth.settings import AuthSettings
from readmission_auth.tokens import PASSWORD_HASH, hash_password
from readmission_risk.api.auth import StaticKeys, TokenVerifier
from tests.api_helpers import AUDIENCE, ISSUER

PASSWORD = "correct horse battery"  # made up for the tests
PEM = new_private_key_pem().decode()
DEMO_HASH = hash_password(PASSWORD)


def settings(**overrides) -> AuthSettings:
    values = {
        "auth_signing_key": PEM,
        "auth_demo_users": {"demo": {"password_hash": DEMO_HASH}},
        "auth_token_rate_limit": "1000/minute",
        **overrides,
    }
    return AuthSettings(**values)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(settings())) as test_client:
        yield test_client


def sign_in(client: TestClient, **form) -> object:
    return client.post("/token", data={"username": "demo", "password": PASSWORD, **form})


def test_sign_in_issues_a_short_lived_eddsa_token(client: TestClient) -> None:
    response = sign_in(client)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["scope"] == "predict"
    assert response.headers["Cache-Control"] == "no-store"

    jwks = client.get("/.well-known/jwks.json").json()
    header = jwt.get_unverified_header(body["access_token"])
    assert header["alg"] == "EdDSA"
    assert header["kid"] == jwks["keys"][0]["kid"]
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == 900
    assert (claims["iss"], claims["aud"], claims["sub"]) == (ISSUER, AUDIENCE, "demo")


def test_model_service_accepts_the_auth_services_tokens(client: TestClient) -> None:
    token = sign_in(client).json()["access_token"]
    jwks = client.get("/.well-known/jwks.json").json()
    principal = TokenVerifier(StaticKeys(jwks), issuer=ISSUER, audience=AUDIENCE).verify(token)
    assert principal.subject == "demo"
    assert principal.scopes == frozenset({"predict"})


@pytest.mark.parametrize(
    ("username", "password"), [("demo", "wrong password"), ("nobody", PASSWORD)]
)
def test_wrong_password_or_user_gets_the_same_401(
    client: TestClient, username: str, password: str
) -> None:
    response = client.post("/token", data={"username": username, "password": password})
    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong user name or password."}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_unknown_users_still_cost_a_hash_check(client: TestClient, monkeypatch) -> None:
    calls = []
    real_verify = PASSWORD_HASH.verify
    monkeypatch.setattr(
        PASSWORD_HASH, "verify", lambda pw, h: calls.append(h) or real_verify(pw, h)
    )
    client.post("/token", data={"username": "nobody", "password": PASSWORD})
    assert len(calls) == 1
    assert calls[0].startswith("$argon2id$")


def test_scopes_cannot_be_widened(client: TestClient) -> None:
    assert sign_in(client, scope="predict").json()["scope"] == "predict"
    response = sign_in(client, scope="predict admin")
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_scope"


@pytest.mark.parametrize(
    "form",
    [
        {"password": "x" * 129},
        {"username": "x" * 65},
        {"grant_type": "client_credentials"},
        {"password": ""},
    ],
)
def test_oversized_or_odd_forms_are_rejected(client: TestClient, form: dict) -> None:
    assert sign_in(client, **form).status_code == 422


def test_json_bodies_are_not_accepted(client: TestClient) -> None:
    response = client.post("/token", json={"username": "demo", "password": PASSWORD})
    assert response.status_code == 422


def test_sign_in_is_rate_limited() -> None:
    with TestClient(create_app(settings(auth_token_rate_limit="3/minute"))) as test_client:
        codes = [sign_in(test_client, password="wrong password").status_code for _ in range(3)]
        assert codes == [401, 401, 401]
        # Even the right password waits once the limit is reached.
        assert sign_in(test_client).status_code == 429
        assert test_client.get("/health").status_code == 200


def test_jwks_publishes_only_the_public_key(client: TestClient) -> None:
    [key] = client.get("/.well-known/jwks.json").json()["keys"]
    assert set(key) == {"kty", "crv", "x", "kid", "use", "alg"}
    assert (key["kty"], key["crv"], key["alg"]) == ("OKP", "Ed25519", "EdDSA")
    assert client.get("/health").json() == {"status": "ok", "key_id": key["kid"]}


def test_key_id_is_the_rfc7638_thumbprint() -> None:
    key = SigningKey.from_pem(PEM.encode())
    public = jwt.PyJWK.from_dict(key.public_jwk)
    assert public.key_id == key.kid
    assert len(key.kid) == 43  # base64url SHA-256


def test_cors_is_off_unless_origins_are_set() -> None:
    preflight = {"Origin": "https://app.example", "Access-Control-Request-Method": "POST"}
    with TestClient(create_app(settings())) as test_client:
        response = test_client.options("/token", headers=preflight)
        assert "access-control-allow-origin" not in response.headers
    with TestClient(create_app(settings(cors_origins="https://app.example"))) as test_client:
        response = test_client.options("/token", headers=preflight)
        assert response.headers["access-control-allow-origin"] == "https://app.example"


def test_settings_come_from_the_environment(monkeypatch, tmp_path: Path) -> None:
    key_file = tmp_path / "signing.pem"
    key_file.write_text(PEM)
    monkeypatch.setenv("AUTH_SIGNING_KEY_PATH", str(key_file))
    monkeypatch.setenv(
        "AUTH_DEMO_USERS", json.dumps({"demo": {"password_hash": DEMO_HASH, "scopes": ["predict"]}})
    )
    monkeypatch.setenv("AUTH_TOKEN_TTL_MINUTES", "5")
    monkeypatch.setenv("CORS_ORIGINS", '["https://a.example"]')
    loaded = AuthSettings()
    assert loaded.auth_token_ttl_minutes == 5
    assert loaded.cors_origins == ["https://a.example"]
    with TestClient(create_app(loaded)) as test_client:
        assert sign_in(test_client).json()["expires_in"] == 300


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"auth_signing_key": None}, "exactly one"),
        ({"auth_signing_key_path": "/tmp/also.pem"}, "exactly one"),  # noqa: S108
        ({"auth_ephemeral_key": True}, "exactly one"),
        ({"auth_demo_password": "short"}, "12 to 128"),
        ({"auth_demo_password": "x" * 129}, "12 to 128"),
        ({"auth_demo_password": PASSWORD}, "both AUTH_DEMO_USERS and AUTH_DEMO_PASSWORD"),
        ({"auth_demo_users": {"demo": {"password_hash": "plain-text"}}}, "Argon2id"),
        (
            {"auth_demo_users": {"demo": {"password_hash": DEMO_HASH, "scopes": ["admin"]}}},
            "unknown scopes",
        ),
        ({"auth_demo_users": {"no spaces": {"password_hash": DEMO_HASH}}}, "bad user name"),
        ({"auth_token_ttl_minutes": 0}, "greater than or equal"),
        ({"auth_token_ttl_minutes": 61}, "less than or equal"),
    ],
)
def test_bad_settings_are_refused(overrides: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        settings(**overrides)


def test_signing_key_may_be_given_on_one_line() -> None:
    one_line = PEM.strip().replace("\n", "\\n")
    assert "\n" not in one_line
    assert settings(auth_signing_key=one_line).signing_key_pem() == PEM.strip().encode()
    assert SigningKey.from_pem(settings(auth_signing_key=one_line).signing_key_pem())


def test_the_hash_never_shows_in_settings_output() -> None:
    assert DEMO_HASH not in repr(settings())
    assert PEM not in repr(settings())


def test_only_ed25519_keys_are_accepted() -> None:
    rsa_pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    with pytest.raises(ValueError, match="Ed25519"):
        SigningKey.from_pem(rsa_pem)
    with pytest.raises(ValueError, match="PEM"):
        SigningKey.from_pem(b"not a key")


def test_gen_key_writes_a_private_file_and_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "signing.pem"
    auth_cli(["gen-key", "--out", str(path)])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    SigningKey.from_pem(path.read_bytes())
    with pytest.raises(FileExistsError):
        auth_cli(["gen-key", "--out", str(path)])


def test_hash_password_prints_a_checkable_argon2id_hash(monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", _Lines(PASSWORD + "\n"))
    auth_cli(["hash-password", "--stdin"])
    printed = capsys.readouterr().out.strip()
    assert printed.startswith("$argon2id$")
    assert PASSWORD_HASH.verify(PASSWORD, printed)


def test_hash_password_refuses_short_passwords(monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin", _Lines("short\n"))
    with pytest.raises(SystemExit, match="12 characters"):
        auth_cli(["hash-password", "--stdin"])


def test_auth_service_imports_no_model_libraries() -> None:
    code = (
        "import sys, readmission_auth.main; "
        "print(sorted(m for m in ('numpy', 'pandas', 'sklearn', 'shap', 'readmission_risk') "
        "if m in sys.modules))"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUTH_")}
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env
    )
    assert result.stdout.strip() == "[]"


class _Lines:
    def __init__(self, text: str) -> None:
        self._text = text

    def readline(self) -> str:
        return self._text


def render_settings(**overrides) -> AuthSettings:
    """The Render setup: a key made at start and the demo password in the environment."""
    values = {
        "auth_ephemeral_key": True,
        "auth_demo_password": PASSWORD,
        "auth_token_rate_limit": "1000/minute",
        **overrides,
    }
    return AuthSettings(**values)


def test_ephemeral_key_and_demo_password_sign_in() -> None:
    with TestClient(create_app(render_settings())) as test_client:
        response = sign_in(test_client)
        assert response.status_code == 200
        jwks = test_client.get("/.well-known/jwks.json").json()
        assert test_client.get("/health").json()["key_id"] == jwks["keys"][0]["kid"]
        assert set(jwks["keys"][0]) == {"kty", "crv", "x", "kid", "use", "alg"}  # public parts only
        verifier = TokenVerifier(StaticKeys(jwks), issuer=ISSUER, audience=AUDIENCE)
        assert verifier.verify(response.json()["access_token"]).subject == "demo"
        assert sign_in(test_client, password="wrong password here").status_code == 401


def test_each_start_makes_a_new_ephemeral_key() -> None:
    kids = set()
    for _ in range(2):
        with TestClient(create_app(render_settings())) as test_client:
            kids.add(test_client.get("/health").json()["key_id"])
    assert len(kids) == 2
    with pytest.raises(ValueError, match="no signing key"):
        render_settings().signing_key_pem()


def test_render_settings_come_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("AUTH_EPHEMERAL_KEY", "true")
    monkeypatch.setenv("AUTH_DEMO_PASSWORD", PASSWORD)
    # Render may keep a left-over setting with an empty value; empty counts as not set.
    monkeypatch.setenv("AUTH_SIGNING_KEY", "")
    monkeypatch.setenv("AUTH_DEMO_USERS", "")
    loaded = AuthSettings()
    assert loaded.auth_signing_key is None
    assert loaded.auth_demo_users == {}
    with TestClient(create_app(loaded)) as test_client:
        assert sign_in(test_client).status_code == 200


def test_the_demo_password_never_shows() -> None:
    loaded = render_settings()
    assert PASSWORD not in repr(loaded)
    assert PASSWORD not in str(loaded.model_dump())
