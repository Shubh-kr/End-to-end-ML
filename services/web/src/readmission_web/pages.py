"""The app's pages. Each takes the client and settings, so tests can run them with fakes."""

from __future__ import annotations

import hashlib
import time
from typing import Any

import streamlit as st

from readmission_web import csvfile
from readmission_web.charts import reasons_chart, reasons_frame
from readmission_web.client import (
    ApiClient,
    InvalidInputError,
    ServiceError,
    SessionExpiredError,
    SignInError,
    Token,
)
from readmission_web.fields import BY_NAME, CODE_NAMES, DRUGS, FIELDS, FieldSpec, code_label
from readmission_web.settings import WebSettings
from readmission_web.text import plain

NOT_RECORDED = "Not recorded"
DISCLAIMER = (
    "Demo only, not for clinical use. The model was trained on de-identified US hospital data "
    "from 1999 to 2008."
)


# Session ----------------------------------------------------------------------------------------


def current_token() -> Token | None:
    token = st.session_state.get("token")
    if isinstance(token, Token) and not token.expired():
        return token
    return None


def sign_out(reason: str | None = None) -> None:
    for key in ("token", "user", "single_result", "batch_result"):
        st.session_state.pop(key, None)
    if reason:
        st.session_state["sign_in_notice"] = reason


def _show_error(error: ServiceError) -> None:
    if isinstance(error, SessionExpiredError):
        sign_out(str(error))
        st.rerun()
    st.error(plain(error))


def sign_in_page(client: ApiClient, settings: WebSettings) -> None:
    st.title("Sign in")
    st.write(
        "Sign in to score patients. Your session lasts 15 minutes and is kept on the server, "
        "not in your browser."
    )
    notice = st.session_state.pop("sign_in_notice", None)
    if notice:
        st.info(plain(notice))

    locked_until = st.session_state.get("locked_until", 0.0)
    wait = int(locked_until - time.time()) + 1
    locked = wait > 0
    if locked:
        st.warning(f"Too many failed attempts. Try again in {wait} seconds.")

    with st.form("sign_in", clear_on_submit=True):
        username = st.text_input("User name", max_chars=64, autocomplete="username")
        password = st.text_input(
            "Password", type="password", max_chars=128, autocomplete="current-password"
        )
        submitted = st.form_submit_button("Sign in", type="primary", disabled=locked)

    if not submitted or locked:
        return
    try:
        token = client.sign_in(username.strip(), password)
    except SignInError as error:
        failures = st.session_state.get("failures", 0) + 1
        st.session_state["failures"] = failures
        if failures >= settings.sign_in_attempts:
            st.session_state["failures"] = 0
            st.session_state["locked_until"] = time.time() + settings.sign_in_lockout_seconds
            st.rerun()  # show the form locked, with the wait
        else:
            st.error(plain(error))
        return
    except ServiceError as error:
        st.error(plain(error))
        return
    st.session_state["failures"] = 0
    st.session_state["token"] = token
    st.session_state["user"] = username.strip()
    st.rerun()


def session_box() -> None:
    token = current_token()
    if token is None:
        return
    minutes = max(1, round(token.seconds_left() / 60))
    st.caption(f"Signed in as {plain(st.session_state.get('user', ''))}.")
    st.caption(f"Session ends in about {minutes} min.")
    if st.button("Sign out", key="sign_out"):
        sign_out("You are signed out.")
        st.rerun()


# One patient ------------------------------------------------------------------------------------


def _widget(spec: FieldSpec, key_prefix: str = "f_") -> Any:
    key = key_prefix + spec.name
    help_text = spec.help or None
    if spec.kind == "code":
        codes = sorted(CODE_NAMES[spec.name])
        return st.selectbox(
            spec.label,
            codes,
            index=codes.index(spec.default) if spec.default in codes else 0,
            format_func=lambda code, column=spec.name: code_label(column, code),
            key=key,
            help=help_text,
        )
    if spec.kind == "count":
        return st.number_input(
            spec.label,
            min_value=spec.low,
            max_value=spec.high,
            value=int(spec.default or spec.low),
            step=1,
            key=key,
            help=help_text,
        )
    if spec.kind == "text":
        return st.text_input(spec.label, max_chars=64, key=key, help=help_text)
    options = list(spec.options)
    if spec.default is None:
        options = [NOT_RECORDED, *options]
    default = spec.default if spec.default is not None else NOT_RECORDED
    return st.selectbox(spec.label, options, index=options.index(default), key=key, help=help_text)


def encounter_from_form(values: dict[str, Any]) -> dict[str, Any]:
    """Form values to the JSON the model service takes. Blank optional fields are left out."""
    encounter: dict[str, Any] = {}
    for name, value in values.items():
        spec = BY_NAME[name]
        if isinstance(value, str):
            value = value.strip()
            if value in ("", NOT_RECORDED):
                if spec.required:
                    encounter[name] = value
                continue
        if spec.kind in ("count", "code"):
            value = int(value)
        encounter[name] = value
    return encounter


GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Patient", ("age", "gender", "race")),
    (
        "Admission and discharge",
        ("admission_type_id", "admission_source_id", "discharge_disposition_id"),
    ),
    (
        "This stay",
        (
            "time_in_hospital",
            "num_lab_procedures",
            "num_procedures",
            "num_medications",
            "number_diagnoses",
        ),
    ),
    ("The year before", ("number_outpatient", "number_emergency", "number_inpatient")),
    ("Diagnoses", ("diag_1", "diag_2", "diag_3", "medical_specialty", "payer_code")),
    (
        "Diabetes care",
        ("max_glu_serum", "A1Cresult", "change", "diabetesMed", "insulin", "metformin"),
    ),
)
SHOWN = {name for _, names in GROUPS for name in names}


def single_page(client: ApiClient, settings: WebSettings) -> None:
    st.title("Score one patient")
    st.caption(DISCLAIMER)
    values: dict[str, Any] = {}
    with st.form("patient"):
        for title, names in GROUPS:
            st.subheader(title)
            columns = st.columns(3)
            for i, name in enumerate(names):
                with columns[i % 3]:
                    values[name] = _widget(BY_NAME[name])
        with st.expander("Other diabetes drugs (all default to No)"):
            others = [spec for spec in FIELDS if spec.name in DRUGS and spec.name not in SHOWN]
            columns = st.columns(4)
            for i, spec in enumerate(others):
                with columns[i % 4]:
                    values[spec.name] = _widget(spec)
        submitted = st.form_submit_button("Score this patient", type="primary")

    if submitted:
        encounter = encounter_from_form(values)
        try:
            st.session_state["single_result"] = client.explain(current_token(), encounter)
        except InvalidInputError as error:
            st.session_state.pop("single_result", None)
            st.error("The model service could not score these values:")
            for item in error.errors:
                label = BY_NAME[item.field].label if item.field in BY_NAME else item.field
                where = f"{plain(label)}: " if label else ""
                st.markdown(f"- {where}{plain(item.message)}")
            return
        except ServiceError as error:
            _show_error(error)
            return

    result = st.session_state.get("single_result")
    if result:
        show_result(result)


def show_result(result: dict[str, Any]) -> None:
    probability = float(result["probability"])
    threshold = float(result["threshold"])
    st.divider()
    left, middle, right = st.columns(3)
    left.metric("Chance of readmission within 30 days", f"{probability:.1%}")
    middle.metric("Follow-up threshold", f"{threshold:.1%}")
    with right:
        if result["flagged"]:
            st.warning("At or above the threshold: flag for follow-up.", icon="⚠️")
        else:
            st.success("Below the threshold.", icon="✅")

    frame = reasons_frame(result.get("contributions", []))
    if not frame.empty:
        st.subheader("What drove this score")
        st.altair_chart(reasons_chart(frame), width="stretch")
        with st.expander("Show as a table"):
            table = frame[["Input", "Value", "Direction", "Effect"]].copy()
            table["Effect"] = table["Effect"].map(lambda v: f"{v:+.3f}")
            st.dataframe(table, hide_index=True, width="stretch")
        st.caption(
            "Bars are SHAP values for the model before calibration, in log-odds. Calibration "
            "only rescales the score, so the direction and order of the effects are the same. "
            f"Model {plain(result.get('model_version', ''))}."
        )


# CSV --------------------------------------------------------------------------------------------


def batch_page(client: ApiClient, settings: WebSettings) -> None:
    st.title("Score a CSV file")
    st.caption(DISCLAIMER)
    st.write(
        f"Upload up to {settings.max_csv_rows:,} rows in the source table's format. Required: "
        "age, gender, the three code columns and the eight counts. Other columns are optional, "
        "and the source table's id, patient and outcome columns are skipped."
    )
    st.download_button(
        "Download a sample file", csvfile.sample_csv(), "sample_encounters.csv", "text/csv"
    )
    upload = st.file_uploader("CSV file", type=["csv"], max_upload_size=2)
    if upload is None:
        st.session_state.pop("batch_result", None)
        return

    data = upload.getvalue()
    parsed = csvfile.read_csv(data, settings.max_csv_rows)
    for problem in parsed.problems:
        st.error(plain(problem))
    if parsed.errors:
        st.error(f"{len(parsed.errors)} value(s) need fixing before scoring:")
        for item in parsed.errors[:20]:
            st.markdown(f"- {plain(item.describe())}")
        if len(parsed.errors) > 20:
            st.markdown(f"- and {len(parsed.errors) - 20} more")
    if not parsed.ok:
        return
    if parsed.ignored_columns:
        skipped = ", ".join(parsed.ignored_columns)
        st.info("Skipped columns the model doesn't read: " + plain(skipped))

    digest = hashlib.sha256(data).hexdigest()
    rows = parsed.rows
    if st.button(f"Score {len(rows):,} row(s)", type="primary"):
        try:
            answer = client.predict_batch(current_token(), rows)
        except InvalidInputError as error:
            st.error("The model service could not score some rows:")
            for item in error.errors[:20]:
                row = f"Row {item.row + 1}" if item.row is not None else "The file"
                column = f", column {item.field}" if item.field else ""
                st.markdown(f"- {plain(row + column + ': ' + item.message)}")
            return
        except ServiceError as error:
            _show_error(error)
            return
        st.session_state["batch_result"] = (digest, answer)

    stored = st.session_state.get("batch_result")
    if stored and stored[0] == digest:
        show_batch(rows, stored[1])


def show_batch(rows: list[dict[str, Any]], answer: dict[str, Any]) -> None:
    predictions = answer["predictions"]
    flagged = sum(1 for p in predictions if p["flagged"])
    st.divider()
    left, right = st.columns(2)
    left.metric("Rows scored", f"{len(predictions):,}")
    right.metric(f"At or above the {answer['threshold']:.1%} threshold", f"{flagged:,}")
    table = [
        {
            "Row": number,
            "Age": row.get("age"),
            "Gender": row.get("gender"),
            "Chance of readmission": prediction["probability"],
            "Flag for follow-up": "Yes" if prediction["flagged"] else "No",
        }
        for number, (row, prediction) in enumerate(zip(rows, predictions, strict=True), start=1)
    ]
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "Chance of readmission": st.column_config.ProgressColumn(
                format="percent", min_value=0.0, max_value=1.0
            ),
        },
    )
    st.download_button(
        "Download results",
        csvfile.results_csv(rows, predictions),
        "readmission_scores.csv",
        "text/csv",
    )
    st.caption(f"Model {plain(answer.get('model_version', ''))}.")


# About ------------------------------------------------------------------------------------------


@st.cache_data(ttl=300, show_spinner=False)
def _model_info(_client: ApiClient, model_url: str) -> dict[str, Any]:
    return _client.model_info()


def about_page(client: ApiClient, settings: WebSettings) -> None:
    st.title("About the model")
    st.write(
        "Predicts whether a patient with diabetes is readmitted to hospital within 30 days of "
        "discharge. Trained on the UCI Diabetes 130-US Hospitals dataset (CC BY 4.0), split by "
        "patient so no one appears in both training and test data."
    )
    st.caption(DISCLAIMER)
    try:
        info = _model_info(client, str(settings.model_url))
    except ServiceError as error:
        st.warning(plain(error))
        info = None

    if info:
        test = info.get("test_metrics", {})
        cols = st.columns(4)
        cols[0].metric("Test ROC AUC", _number(test.get("roc_auc")))
        cols[1].metric("Average precision", _number(test.get("average_precision")))
        cols[2].metric("Brier score", _number(test.get("brier")))
        cols[3].metric("Follow-up threshold", _percent(info.get("threshold")))
        at = info.get("test_at_threshold") or {}
        if at:
            st.write(
                f"At the threshold the model flags {_percent(at.get('flagged_rate'))} of test "
                f"stays. Of those, {_percent(at.get('precision'))} were readmitted within 30 "
                f"days, and they include {_percent(at.get('recall'))} of all readmissions."
            )
        st.caption(
            f"Model {plain(info.get('model_version', ''))}, trained "
            f"{plain(info.get('trained_at') or 'at an unknown time')}."
        )

    st.subheader("More detail")
    st.markdown(
        f"- [Latest run report]({settings.report_url}): metrics, calibration, fairness and "
        "leakage checks\n"
        f"- [Model releases]({settings.releases_url}): the model file and its model card\n"
        f"- [API reference]({settings.api_docs_url})"
    )


def _number(value: Any) -> str:
    return f"{float(value):.3f}" if isinstance(value, int | float) else "n/a"


def _percent(value: Any) -> str:
    return f"{float(value):.1%}" if isinstance(value, int | float) else "n/a"
