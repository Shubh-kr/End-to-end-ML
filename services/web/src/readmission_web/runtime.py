"""Shared objects for the Streamlit app: settings and the service client, made once per process."""

from __future__ import annotations

import streamlit as st

from readmission_web.client import ApiClient
from readmission_web.settings import WebSettings, base


@st.cache_resource
def get_settings() -> WebSettings:
    return WebSettings()


@st.cache_resource
def _default_client() -> ApiClient:
    settings = get_settings()
    return ApiClient(
        base(settings.auth_url),
        base(settings.model_url),
        timeout=settings.request_timeout_seconds,
    )


def get_client() -> ApiClient:
    """The client the pages use. Tests replace this function."""
    return _default_client()
