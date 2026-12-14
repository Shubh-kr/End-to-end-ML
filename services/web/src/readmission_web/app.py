"""Streamlit entry point. Run it with ``readmission-web`` or ``python -m readmission_web``."""

from __future__ import annotations

import streamlit as st

from readmission_web import pages, runtime

st.set_page_config(page_title="Readmission risk", page_icon="🏥", layout="wide")

settings = runtime.get_settings()
client = runtime.get_client()
signed_in = pages.current_token() is not None

with st.sidebar:
    st.markdown("### Readmission risk")
    choices = (
        ["Score one patient", "Score a CSV file", "About the model"]
        if signed_in
        else ["Sign in", "About the model"]
    )
    # A separate key for each set of pages, so signing in or out never leaves a stale choice.
    page = st.radio(
        "Page",
        choices,
        key="page_in" if signed_in else "page_out",
        label_visibility="collapsed",
    )
    pages.session_box()

if page == "Score one patient":
    pages.single_page(client, settings)
elif page == "Score a CSV file":
    pages.batch_page(client, settings)
elif page == "About the model":
    pages.about_page(client, settings)
else:
    pages.sign_in_page(client, settings)
