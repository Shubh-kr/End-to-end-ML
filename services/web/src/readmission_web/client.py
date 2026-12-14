"""HTTP client for the auth and model services.

The web app never sees the model itself: it signs in at the auth service, keeps the short-lived
token in the server-side session, and sends it to the model service with each request. Every
failure becomes one of the errors below, with a message that is safe to show as plain text.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

TOKEN_PATH = "/token"  # noqa: S105 (a URL path, not a password)
MODEL_PATHS = {
    "info": "/model",
    "predict": "/predict",
    "batch": "/predict/batch",
    "explain": "/explain",
}


class ServiceError(Exception):
    """Something went wrong talking to a service. ``str(error)`` is safe to show to the user."""


class SignInError(ServiceError):
    pass


class SessionExpiredError(ServiceError):
    """The token is missing, expired or no longer accepted: sign in again."""


class NotAllowedError(ServiceError):
    pass


class TooManyRequestsError(ServiceError):
    def __init__(self, message: str, retry_after: int | None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class UnavailableError(ServiceError):
    pass


@dataclass(frozen=True)
class FieldError:
    row: int | None
    field: str | None
    message: str


class InvalidInputError(ServiceError):
    """The model service refused the input (HTTP 422). ``errors`` says where and why."""

    def __init__(self, errors: list[FieldError]) -> None:
        super().__init__(f"The model service refused {len(errors)} value(s).")
        self.errors = errors


@dataclass(frozen=True)
class Token:
    value: str = field(repr=False)
    expires_at: float
    scope: str

    def seconds_left(self, now: float | None = None) -> float:
        return self.expires_at - (time.time() if now is None else now)

    def expired(self, now: float | None = None, margin: float = 5) -> bool:
        return self.seconds_left(now) <= margin


def _retry_after(response: httpx.Response) -> int | None:
    value = response.headers.get("Retry-After", "")
    return int(value) if value.isdigit() else None


def _field_errors(body: Any) -> list[FieldError]:
    """Turn FastAPI's 422 ``detail`` list into row, field and message triples.

    Locations look like ``["body", "age"]`` for one encounter and
    ``["body", "encounters", 3, "age"]`` for a batch, where 3 is the row's position.
    """
    detail = body.get("detail") if isinstance(body, dict) else None
    if not isinstance(detail, list):
        return [FieldError(None, None, "The input was not accepted.")]
    errors = []
    for item in detail:
        if not isinstance(item, dict):
            continue
        loc = [part for part in item.get("loc", []) if part != "body"]
        row = None
        if loc[:1] == ["encounters"]:
            loc = loc[1:]
            if loc and isinstance(loc[0], int):
                row, loc = loc[0], loc[1:]
        name = ".".join(str(part) for part in loc) or None
        message = str(item.get("msg", "invalid value"))[:300]
        errors.append(FieldError(row, name, message))
    return errors or [FieldError(None, None, "The input was not accepted.")]


class ApiClient:
    """Talks to the two services. Pass ready-made ``httpx.Client`` objects in tests."""

    def __init__(
        self,
        auth_url: str,
        model_url: str,
        timeout: float = 30,
        auth_http: httpx.Client | None = None,
        model_http: httpx.Client | None = None,
    ) -> None:
        limits = httpx.Timeout(timeout)
        self._auth = auth_http or httpx.Client(base_url=auth_url, timeout=limits)
        self._model = model_http or httpx.Client(base_url=model_url, timeout=limits)

    def close(self) -> None:
        self._auth.close()
        self._model.close()

    # Requests -----------------------------------------------------------------------------------

    def _send(self, http: httpx.Client, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return http.request(method, path, follow_redirects=False, **kwargs)
        except httpx.TimeoutException as error:
            raise UnavailableError(
                "The service took too long to answer. On the free hosting plan it may be "
                "waking up; try again in a minute."
            ) from error
        except httpx.HTTPError as error:
            raise UnavailableError("Could not reach the service. Try again in a minute.") from error

    def _check(self, response: httpx.Response) -> Any:
        status = response.status_code
        if status == 401:
            raise SessionExpiredError("Your session has ended. Please sign in again.")
        if status == 403:
            raise NotAllowedError("This account is not allowed to score patients.")
        if status == 422:
            raise InvalidInputError(_field_errors(_json(response)))
        if status == 429:
            wait = _retry_after(response)
            hint = f" Try again in {wait} seconds." if wait else " Try again shortly."
            raise TooManyRequestsError("Too many requests." + hint, wait)
        if status >= 500:
            raise UnavailableError(f"The service had a problem (HTTP {status}). Try again shortly.")
        if status != 200:
            raise ServiceError(f"Unexpected answer from the service (HTTP {status}).")
        body = _json(response)
        if body is None:
            raise ServiceError("The service sent an answer that is not JSON.")
        return body

    # Auth service -------------------------------------------------------------------------------

    def sign_in(self, username: str, password: str) -> Token:
        response = self._send(
            self._auth,
            "POST",
            TOKEN_PATH,
            data={"grant_type": "password", "username": username, "password": password},
        )
        if response.status_code in (400, 401):
            raise SignInError("Wrong user name or password.")
        if response.status_code == 422:
            raise SignInError("Enter a user name and a password.")
        body = self._check(response)
        try:
            return Token(
                value=str(body["access_token"]),
                expires_at=time.time() + float(body["expires_in"]),
                scope=str(body.get("scope", "")),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ServiceError("The auth service sent an unexpected answer.") from error

    # Model service ------------------------------------------------------------------------------

    def model_info(self) -> dict[str, Any]:
        return self._check(self._send(self._model, "GET", MODEL_PATHS["info"]))

    def _authorized(self, token: Token | None, path: str, payload: Any) -> dict[str, Any]:
        if token is None or token.expired():
            raise SessionExpiredError("Your session has ended. Please sign in again.")
        headers = {"Authorization": f"Bearer {token.value}"}
        return self._check(self._send(self._model, "POST", path, json=payload, headers=headers))

    def predict(self, token: Token | None, encounter: dict[str, Any]) -> dict[str, Any]:
        return self._authorized(token, MODEL_PATHS["predict"], encounter)

    def explain(self, token: Token | None, encounter: dict[str, Any]) -> dict[str, Any]:
        return self._authorized(token, MODEL_PATHS["explain"], encounter)

    def predict_batch(self, token: Token | None, rows: list[dict[str, Any]]) -> dict[str, Any]:
        return self._authorized(token, MODEL_PATHS["batch"], {"encounters": rows})


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None
