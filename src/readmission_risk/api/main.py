"""FastAPI app for the model service.

Run it with ``python -m readmission_risk.api`` or
``uvicorn --factory readmission_risk.api.main:create_app``.

There is no sign-in yet. Phase 4 adds token checks, so don't expose this service publicly before
then.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from readmission_risk import __version__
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


# Starlette answers 400 when the body can't be decoded at all, before validation runs.
BAD_BODY: dict[int | str, dict[str, object]] = {400: {"description": "The body could not be read."}}


def create_app(settings: Settings | None = None, service: ModelService | None = None) -> FastAPI:
    """Build the app. Pass ``service`` to skip loading files, as the tests do."""
    settings = settings or Settings()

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

    def get_service(request: Request) -> ModelService:
        return request.app.state.service

    @app.get("/health", tags=["service"])
    def health(request: Request) -> Health:
        """Liveness check. Answers once the model has loaded."""
        return Health(status="ok", model_version=get_service(request).version)

    @app.get("/model", tags=["service"])
    def model_info(request: Request) -> ModelInfo:
        """Which model is loaded, its decision threshold and its test results."""
        return ModelInfo(**get_service(request).info())

    @app.post("/predict", tags=["scoring"], responses=BAD_BODY)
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

    @app.post("/predict/batch", tags=["scoring"], responses=BAD_BODY)
    async def predict_batch(batch: BatchRequest, request: Request) -> BatchResponse:
        """Score up to 1,000 encounters in one call, in the order sent."""
        service = get_service(request)
        scores = await run_in_threadpool(service.predict, batch.encounters)
        return BatchResponse(
            predictions=[Prediction(probability=p, flagged=f) for p, f in scores],
            threshold=service.threshold,
            model_version=service.version,
        )

    @app.post("/explain", tags=["scoring"], responses=BAD_BODY)
    async def explain(encounter: Encounter, request: Request) -> ExplainResponse:
        """Score one encounter and list the features that moved its score the most."""
        service = get_service(request)
        result = await run_in_threadpool(service.explain, encounter, settings.explain_top_k)
        return ExplainResponse(**result)

    return app
