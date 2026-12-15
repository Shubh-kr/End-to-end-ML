"""Password checks and token signing."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import SecretStr

from readmission_auth.keys import SigningKey
from readmission_auth.settings import DEMO_USER, AuthSettings, DemoUser

# pwdlib's Argon2id defaults (argon2-cffi's RFC 9106 low-memory profile).
PASSWORD_HASH = PasswordHash((Argon2Hasher(),))


def hash_password(password: str) -> str:
    return PASSWORD_HASH.hash(password)


@dataclass(frozen=True)
class IssuedToken:
    token: str
    expires_in: int
    scopes: list[str]


class TokenIssuer:
    """Checks a user's password and signs a short-lived token for the scopes they may use."""

    def __init__(self, settings: AuthSettings, key: SigningKey) -> None:
        self._users: dict[str, DemoUser] = dict(settings.auth_demo_users)
        if settings.auth_demo_password is not None:
            # Hashed once at start; the plain password is not kept on this object.
            hashed = hash_password(settings.auth_demo_password.get_secret_value())
            self._users[DEMO_USER] = DemoUser(password_hash=SecretStr(hashed))
        self._key = key
        self._ttl = timedelta(minutes=settings.auth_token_ttl_minutes)
        self._issuer = settings.auth_issuer
        self._audience = settings.auth_audience
        # Checked against when the user name is unknown, so a wrong name takes as long as a
        # wrong password and doesn't reveal which names exist.
        self._dummy_hash = hash_password(secrets.token_urlsafe(16))

    def authenticate(self, username: str, password: str) -> DemoUser | None:
        user = self._users.get(username)
        stored = user.password_hash.get_secret_value() if user else self._dummy_hash
        valid = PASSWORD_HASH.verify(password, stored)
        return user if valid and user is not None else None

    def issue(self, username: str, scopes: list[str], now: datetime | None = None) -> IssuedToken:
        now = now or datetime.now(UTC)
        claims = {
            "iss": self._issuer,
            "aud": self._audience,
            "sub": username,
            "scope": " ".join(scopes),
            "iat": now,
            "nbf": now,
            "exp": now + self._ttl,
            "jti": uuid.uuid4().hex,
        }
        token = jwt.encode(
            claims, self._key.signer, algorithm="EdDSA", headers={"kid": self._key.kid}
        )
        return IssuedToken(token=token, expires_in=int(self._ttl.total_seconds()), scopes=scopes)
