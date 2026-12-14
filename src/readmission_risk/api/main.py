"""FastAPI app for the model service.

Run it with ``python -m readmission_risk.api`` or
``uvicorn --factory readmission_risk.api.main:create_app``.

The scoring endpoints need a bearer token with the ``predict`` scope from the auth service
(``services/auth``). ``/health`` and ``/model`` are open.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from readmission_risk import __version__
from readmission_risk.api.auth import (
    PREDICT_SCOPE,
    InvalidTokenError,
    KeysUnavailableError,
    Principal,
    RemoteKeys,
    TokenVerifier,
)
from readmission_risk.api.schemas import (
    BatchRequest,
    BatchResponse,
    Encounter,
    ExplainResponse,
    Health,
    ModelInfo,
    Prediction,
    PredictResponse,
)
from readmission_risk.api.service import ModelService
from readmission_risk.api.settings import Settings

DESCRIPTION = """
Scores the chance that a hospital stay of a patient with diabetes ends in a readmission within
30 days, using a model trained on the UCI Diabetes 130-US Hospitals data (1999-2008).

This is a portfolio project, not a medical device. Don't use it for decisions about real patients.
"""


log = logging.getLogger(__name__)

# Starlette answers 400 when the body can't be decoded at all, before validation runs.
BAD_BODY: dict[int | str, dict[str, Any]] = {400: {"description": "The body could not be read."}}
TOO_MANY: dict[int | str, dict[str, Any]] = {
    429: {"description": "Too many requests from this address; try again in a minute."}
}
TOKEN_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "No token, or the token is expired, tampered with or not ours."},
    403: {"description": "The token doesn't carry the `predict` scope."},
    503: {"description": "The auth service's public keys couldn't be fetched."},
}


BEARER = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="A token from the auth service's `POST /token`, with the `predict` scope.",
)
INSUFFICIENT_SCOPE = f'Bearer error="insufficient_scope", scope="{PREDICT_SCOPE}"'


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


def _unauthorized(detail: str, error: str | None = None) -> HTTPException:
    challenge = "Bearer" if error is None else f'Bearer error="{error}"'
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": challenge}
    )


def create_app(
    settings: Settings | None = None,
    service: ModelService | None = None,
    verifier: TokenVerifier | None = None,
) -> FastAPI:
    """Build the app. Pass ``service`` and ``verifier`` to skip files and network, as tests do."""
    settings = settings or Settings()
    if settings.auth_disabled:
        log.warning("AUTH_DISABLED=true: scoring endpoints accept requests without a token")
        verifier = None
    elif verifier is None:
        assert settings.auth_jwks_url is not None  # noqa: S101 (checked by Settings)
        verifier = TokenVerifier(
            RemoteKeys(settings.auth_jwks_url, cache_seconds=settings.auth_jwks_cache_seconds),
            issuer=settings.auth_issuer,
            audience=settings.auth_audience,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.service = service or ModelService.from_files(
            settings.model_path, settings.metrics_path, settings.model_version
        )
        yield

    app = FastAPI(
        title="Readmission risk model service",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    limiter = Limiter(key_func=get_remote_address, default_limits=[settings.rate_limit])
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(SecurityHeaders)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )

    async def require_predict(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
    ) -> Principal:
        assert verifier is not None  # noqa: S101 (only added when checks are on)
        if credentials is None:
            raise _unauthorized("Sign in first: send a bearer token from the auth service.")
        try:
            principal = await run_in_threadpool(verifier.verify, credentials.credentials)
        except InvalidTokenError as error:
            raise _unauthorized(f"Token refused: {error}.", "invalid_token") from error
        except KeysUnavailableError as error:
            log.error("could not fetch the auth service's keys: %s", error)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, detail="Token check unavailable; try later."
            ) from error
        if PREDICT_SCOPE not in principal.scopes:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail="This token doesn't allow scoring.",
                headers={"WWW-Authenticate": INSUFFICIENT_SCOPE},
            )
        return principal

    scoring_dependencies = [] if verifier is None else [Depends(require_predict)]
    scoring_responses = {**BAD_BODY, **TOO_MANY, **({} if verifier is None else TOKEN_ERRORS)}

    def get_service(request: Request) -> ModelService:
        return request.app.state.service

    @app.get("/health", tags=["service"])
    @limiter.exempt
    def health(request: Request) -> Health:
        """Liveness check. Answers once the model has loaded."""
        return Health(status="ok", model_version=get_service(request).version)

    @app.get("/model", tags=["service"])
    def model_info(request: Request) -> ModelInfo:
        """Which model is loaded, its decision threshold and its test results."""
        return ModelInfo(**get_service(request).info())

    @app.post(
        "/predict",
        tags=["scoring"],
        responses=scoring_responses,
        dependencies=scoring_dependencies,
    )
    async def predict(encounter: Encounter, request: Request) -> PredictResponse:
        """Score one encounter."""
        service = get_service(request)
        [(probability, flagged)] = await run_in_threadpool(service.predict, [encounter])
        return PredictResponse(
            probability=probability,
            flagged=flagged,
            threshold=service.threshold,
            model_version=service.version,
        )

    @app.post(
        "/predict/batch",
        tags=["scoring"],
        responses=scoring_responses,
        dependencies=scoring_dependencies,
    )
    async def predict_batch(batch: BatchRequest, request: Request) -> BatchResponse:
        """Score up to 1,000 encounters in one call, in the order sent."""
        service = get_service(request)
        scores = await run_in_threadpool(service.predict, batch.encounters)
        return BatchResponse(
            predictions=[Prediction(probability=p, flagged=f) for p, f in scores],
            threshold=service.threshold,
            model_version=service.version,
        )

    @app.post(
        "/explain",
        tags=["scoring"],
        responses=scoring_responses,
        dependencies=scoring_dependencies,
    )
    async def explain(encounter: Encounter, request: Request) -> ExplainResponse:
        """Score one encounter and list the features that moved its score the most."""
        service = get_service(request)
        result = await run_in_threadpool(service.explain, encounter, settings.explain_top_k)
        return ExplainResponse(**result)

    return app
