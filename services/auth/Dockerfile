# syntax=docker/dockerfile:1
# Auth service image: FastAPI, Argon2 and PyJWT only, run as a non-root user. Build it from the
# repository root, where the uv workspace lives:
#
#   docker build -f services/auth/Dockerfile -t readmission-risk-auth .
#
# At run time it needs a signing key (AUTH_SIGNING_KEY or AUTH_SIGNING_KEY_PATH) and demo users
# (AUTH_DEMO_USERS). See SECURITY.md. Nothing secret is baked into the image.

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
COPY services/auth/pyproject.toml services/auth/
COPY services/web/pyproject.toml services/web/
RUN uv sync --locked --package readmission-auth --no-default-groups --no-install-workspace
COPY services/auth/src services/auth/src
RUN uv sync --locked --package readmission-auth --no-default-groups --no-editable

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.source="https://github.com/Shubh-kr/readmission-risk-ml" \
      org.opencontainers.image.description="Readmission risk auth service"
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
# Docker Compose keeps the signing key in a named volume mounted here; a new volume takes this
# folder's owner, so only the service user can read the key.
RUN mkdir /keys && chown 10001:10001 /keys && chmod 700 /keys
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8001
USER 10001
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ['PORT']}/health\", timeout=4)"]
CMD ["python", "-m", "readmission_auth"]
