"""Token checks for the model service.

Tokens are issued by the auth service (``services/auth``) and signed with Ed25519. The model
service only holds public keys: it reads them from the auth service's JWKS address, caches them,
and fetches again when a token names a key it hasn't seen (after a key change).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

import jwt

ALGORITHM = "EdDSA"
LEEWAY_SECONDS = 10
REQUIRED_CLAIMS = ["exp", "iat", "nbf", "iss", "aud", "sub"]
PREDICT_SCOPE = "predict"


class InvalidTokenError(Exception):
    """The token is missing a part, malformed, tampered with, expired or from the wrong issuer."""


class KeysUnavailableError(Exception):
    """The auth service's public keys could not be fetched."""


@dataclass(frozen=True)
class Principal:
    subject: str
    scopes: frozenset[str]


class KeySource(Protocol):
    def key_for(self, kid: str) -> Any: ...


class StaticKeys:
    """Public keys from a JWKS document already in hand (tests, or a key mounted as a file)."""

    def __init__(self, jwks: dict[str, Any]) -> None:
        self._keys = {key.key_id: key.key for key in jwt.PyJWKSet.from_dict(jwks).keys}

    def key_for(self, kid: str) -> Any:
        try:
            return self._keys[kid]
        except KeyError as error:
            raise InvalidTokenError("unknown key id") from error


class RemoteKeys:
    """Public keys from the auth service's JWKS address.

    The set is cached for ``cache_seconds``. A token with a key id that isn't in the cache causes
    one early fetch (the auth service may have a new key), but at most once every
    ``refresh_floor_seconds``, so made-up key ids can't make this service hammer the auth service.
    """

    def __init__(
        self,
        url: str,
        cache_seconds: int = 300,
        refresh_floor_seconds: float = 30.0,
        timeout: float = 5.0,
    ) -> None:
        self._client = jwt.PyJWKClient(url, cache_keys=False, cache_jwk_set=False, timeout=timeout)
        self._cache_seconds = cache_seconds
        self._refresh_floor = refresh_floor_seconds
        self._keys: dict[str, Any] = {}
        self._fetched_at = float("-inf")
        self._lock = threading.Lock()

    def _fetch(self) -> None:
        try:
            jwk_set = self._client.get_jwk_set(refresh=True)
        except jwt.PyJWKClientConnectionError as error:
            raise KeysUnavailableError(str(error)) from error
        except jwt.PyJWTError as error:
            raise KeysUnavailableError(f"bad key set: {error}") from error
        self._keys = {key.key_id: key.key for key in jwk_set.keys if key.key_id}
        self._fetched_at = time.monotonic()

    def key_for(self, kid: str) -> Any:
        with self._lock:
            age = time.monotonic() - self._fetched_at
            if age > self._cache_seconds or (kid not in self._keys and age > self._refresh_floor):
                self._fetch()
            try:
                return self._keys[kid]
            except KeyError as error:
                raise InvalidTokenError("unknown key id") from error


class TokenVerifier:
    def __init__(self, keys: KeySource, issuer: str, audience: str) -> None:
        self._keys = keys
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise InvalidTokenError("malformed token") from error
        # Refuse anything but EdDSA before looking at keys, so "none" or HMAC tricks never run.
        if header.get("alg") != ALGORITHM or not isinstance(header.get("kid"), str):
            raise InvalidTokenError("wrong algorithm or no key id")
        key = self._keys.key_for(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError as error:
            raise InvalidTokenError("token expired") from error
        except jwt.PyJWTError as error:
            raise InvalidTokenError("token rejected") from error
        scope = claims.get("scope", "")
        if not isinstance(scope, str) or not isinstance(claims["sub"], str):
            raise InvalidTokenError("bad claims")
        return Principal(subject=claims["sub"], scopes=frozenset(scope.split()))
