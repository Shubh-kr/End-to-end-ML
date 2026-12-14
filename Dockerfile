# syntax=docker/dockerfile:1
# Model service image: the package, the API dependencies and one released model, run as a
# non-root user. Training libraries (MLflow, Optuna, pandera, matplotlib) are not installed.
#
# The model is downloaded from a GitHub Release and checked against a pinned SHA-256, so a build
# always serves the exact file that was reviewed. To move to a new release, change the three
# MODEL_* values (see README, "Model service").
#
# At run time it needs AUTH_JWKS_URL, the auth service's /.well-known/jwks.json, to check tokens
# (see SECURITY.md). Without it the service refuses to start.

ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS build
ARG UV_VERSION=0.11.32
RUN pip install --no-cache-dir "uv==${UV_VERSION}"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
COPY pyproject.toml uv.lock README.md ./
# The auth service and web app are members of the uv workspace; uv reads their metadata but
# doesn't install them.
COPY services/auth/pyproject.toml services/auth/
COPY services/web/pyproject.toml services/web/
RUN uv sync --locked --no-default-groups --group api --no-install-project
COPY src ./src
RUN uv sync --locked --no-default-groups --group api --no-editable

FROM ${PYTHON_IMAGE} AS model
ARG MODEL_REPO=Shubh-kr/readmission-risk-ml
ARG MODEL_TAG=v1.0.1-model
ARG MODEL_SHA256=372069363e3145bfa08640ce060433153d16edd8a98a92c4697aa09706a054c2
ARG METRICS_SHA256=375a91bdd2c9fdb63e88928eb0d718ee686ded5c128b7e7f120623875b244cf9
ADD https://github.com/${MODEL_REPO}/releases/download/${MODEL_TAG}/model.skops /model/model.skops
ADD https://github.com/${MODEL_REPO}/releases/download/${MODEL_TAG}/metrics.json /model/metrics.json
RUN printf '%s  %s\n' "$MODEL_SHA256" /model/model.skops "$METRICS_SHA256" /model/metrics.json \
    | sha256sum -c - \
    && chmod 0755 /model && chmod 0444 /model/*

FROM ${PYTHON_IMAGE} AS runtime
ARG MODEL_TAG=v1.0.1-model
LABEL org.opencontainers.image.source="https://github.com/Shubh-kr/readmission-risk-ml" \
      org.opencontainers.image.description="Readmission risk model service"
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
COPY --from=model /model /model
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_PATH=/model/model.skops \
    METRICS_PATH=/model/metrics.json \
    MODEL_VERSION=${MODEL_TAG} \
    HOST=0.0.0.0 \
    PORT=8000
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ['PORT']}/health\", timeout=4)"]
CMD ["python", "-m", "readmission_risk.api"]
