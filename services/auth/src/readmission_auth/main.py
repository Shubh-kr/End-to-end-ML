"""FastAPI app for the auth service.

``POST /token`` checks a demo user's password and returns a 15-minute token signed with Ed25519.
``GET /.well-known/jwks.json`` publishes the public key the model service checks tokens with.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import FastAPI, Form, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from readmission_auth import __version__
from readmission_auth.keys import SigningKey, new_private_key_pem
from readmission_auth.settings import AuthSettings
from readmission_auth.tokens import TokenIssuer

DESCRIPTION = """
Signs in the demo users of the readmission risk project and issues short-lived tokens for the
model service. Tokens are JWTs signed with Ed25519 (`EdDSA`); the public key is at
`/.well-known/jwks.json`.
"""

BAD_LOGIN = "Wrong user name or password."


class TokenForm(BaseModel):
    """OAuth 2.0 password grant, sent as an HTML form."""

    model_config = {"extra": "forbid"}

    grant_type: Literal["password"] | None = None
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    scope: str = Field(
        default="", max_length=256, description="Space-separated scopes; empty asks for all."
    )


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (the OAuth token type, not a secret)
    expires_in: int = Field(description="Seconds until the token stops working.")
    scope: str


class Health(BaseModel):
    status: Literal["ok"]
    key_id: str


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


def create_app(settings: AuthSettings | None = None) -> FastAPI:
    settings = settings or AuthSettings()
    # An ephemeral key lives only in this process: a restart makes a new one, which signs out
    # everyone; the model service fetches the new public key when it first sees it.
    pem = new_private_key_pem() if settings.auth_ephemeral_key else settings.signing_key_pem()
    key = SigningKey.from_pem(pem)
    issuer = TokenIssuer(settings, key)
    limiter = Limiter(key_func=get_remote_address)

    app = FastAPI(
        title="Readmission risk auth service", version=__version__, description=DESCRIPTION
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
    app.add_middleware(SecurityHeaders)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
            allow_credentials=False,
            max_age=600,
        )

    @app.get("/health", tags=["service"])
    def health() -> Health:
        """Liveness check, with the id of the key tokens are signed with."""
        return Health(status="ok", key_id=key.kid)

    @app.get("/.well-known/jwks.json", tags=["keys"])
    def jwks(response: Response) -> dict[str, list[dict[str, str]]]:
        """The public key set. Only public parts are published."""
        response.headers["Cache-Control"] = "public, max-age=300"
        return key.jwks()

    @app.post(
        "/token",
        tags=["sign-in"],
        responses={
            400: {"description": "A scope was asked for that the user doesn't have."},
            401: {"description": BAD_LOGIN},
            429: {"description": "Too many sign-in attempts from this address."},
        },
    )
    @limiter.limit(settings.auth_token_rate_limit)
    def token(request: Request, form: Annotated[TokenForm, Form()]) -> TokenResponse:
        """Sign in with a user name and password and get a bearer token."""
        user = issuer.authenticate(form.username, form.password)
        if user is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                detail=BAD_LOGIN,
                headers={"WWW-Authenticate": "Bearer"},
            )
        asked = sorted(set(form.scope.split())) or user.scopes
        if not set(asked) <= set(user.scopes):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid_scope")
        issued = issuer.issue(form.username, asked)
        return TokenResponse(
            access_token=issued.token, expires_in=issued.expires_in, scope=" ".join(issued.scopes)
        )

    return app
