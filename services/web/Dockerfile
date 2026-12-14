# syntax=docker/dockerfile:1
# Web app image: Streamlit and an HTTP client only, run as a non-root user. Build it from the
# repository root, where the uv workspace lives:
#
#   docker build -f services/web/Dockerfile -t readmission-risk-web .
#
# At run time it needs the addresses of the two services (AUTH_URL and MODEL_URL). It holds no
# keys or passwords: users sign in through the auth service.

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
RUN uv sync --locked --package readmission-web --no-default-groups --no-install-workspace
COPY services/web/src services/web/src
RUN uv sync --locked --package readmission-web --no-default-groups --no-editable

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.source="https://github.com/Shubh-kr/readmission-risk-ml" \
      org.opencontainers.image.description="Readmission risk web app"
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8501
USER 10001
WORKDIR /home/app
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ['PORT']}/_stcore/health\", timeout=4)"]
CMD ["python", "-m", "readmission_web"]
