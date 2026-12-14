"""Reading uploaded CSV files and writing results back out."""

from __future__ import annotations

import csv
import io

import pandas as pd
import pytest

from readmission_risk.api.schemas import BatchRequest
from readmission_risk.synthetic import make_synthetic
from readmission_web.csvfile import MAX_BYTES, read_csv, results_csv, safe_cell, sample_csv


def _csv(rows: list[dict]) -> bytes:
    frame = pd.DataFrame(rows)
    return frame.to_csv(index=False).encode()


def test_sample_file_is_accepted_by_the_model_service() -> None:
    parsed = read_csv(sample_csv(), max_rows=1000)
    assert parsed.ok, (parsed.problems, parsed.errors)
    assert len(parsed.rows) == 3
    BatchRequest.model_validate({"encounters": parsed.rows})


def test_rows_in_the_source_table_format_are_accepted() -> None:
    raw = make_synthetic(50, seed=1)
    raw = raw[~raw["discharge_disposition_id"].isin([11, 13, 14, 19, 20, 21])]
    raw = raw[raw["gender"] != "Unknown/Invalid"]
    parsed = read_csv(raw.to_csv(index=False).encode(), max_rows=1000)
    assert not parsed.problems
    assert not parsed.errors
    assert len(parsed.rows) == len(raw)
    assert "readmitted" not in parsed.ignored_columns  # known source column, skipped quietly
    BatchRequest.model_validate({"encounters": parsed.rows})


def test_missing_markers_become_null_or_default() -> None:
    sample = next(csv.DictReader(io.StringIO(sample_csv().decode())))
    row = {**sample, "race": "?", "diag_2": "", "max_glu_serum": "None", "insulin": ""}
    parsed = read_csv(_csv([row]), max_rows=10)
    encounter = parsed.rows[0]
    assert encounter["race"] is None
    assert encounter["diag_2"] is None
    assert encounter["max_glu_serum"] is None
    assert "insulin" not in encounter  # the service fills in "No"
    assert encounter["time_in_hospital"] == 5
    assert isinstance(encounter["admission_type_id"], int)


def test_bad_values_are_reported_by_row_and_column() -> None:
    sample = next(csv.DictReader(io.StringIO(sample_csv().decode())))
    rows = [sample, {**sample, "time_in_hospital": "five"}, {**sample, "age": ""}]
    parsed = read_csv(_csv(rows), max_rows=10)
    assert not parsed.ok
    assert [e.describe() for e in parsed.errors] == [
        "Row 2, column time_in_hospital: is not a whole number",
        "Row 3, column age: is empty",
    ]


def test_whole_numbers_written_as_decimals_are_accepted() -> None:
    sample = next(csv.DictReader(io.StringIO(sample_csv().decode())))
    parsed = read_csv(_csv([{**sample, "num_medications": "18.0"}]), max_rows=10)
    assert parsed.rows[0]["num_medications"] == 18
    parsed = read_csv(_csv([{**sample, "num_medications": "18.5"}]), max_rows=10)
    assert parsed.errors


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b"age,gender\n", "Missing required columns"),
        (b"\xff\xfe\x00", "not UTF-8"),
        (b"a" * (MAX_BYTES + 1), "larger than"),
    ],
)
def test_file_problems(data: bytes, message: str) -> None:
    parsed = read_csv(data, max_rows=10)
    assert not parsed.ok
    assert any(message in problem for problem in parsed.problems)


def test_header_only_and_duplicate_columns() -> None:
    header = sample_csv().decode().splitlines()[0]
    assert "no rows" in read_csv((header + "\n").encode(), 10).problems[0]
    assert "twice" in read_csv((header + ",age\n").encode(), 10).problems[0]


def test_row_limit_and_extra_cells() -> None:
    lines = sample_csv().decode().splitlines()
    many = "\n".join([lines[0], *(lines[1:2] * 4)]).encode()
    assert "more than 3 rows" in read_csv(many, max_rows=3).problems[0]
    extra = "\n".join([lines[0], lines[1] + ",surprise"]).encode()
    assert read_csv(extra, 10).errors[0].message == "has more cells than the header"


def test_unknown_columns_are_skipped_and_named() -> None:
    sample = next(csv.DictReader(io.StringIO(sample_csv().decode())))
    parsed = read_csv(_csv([{**sample, "favourite_colour": "blue", "patient_nbr": 1}]), 10)
    assert parsed.ok
    assert parsed.ignored_columns == ["favourite_colour"]
    assert "favourite_colour" not in parsed.rows[0]


def test_results_file_is_safe_to_open_in_a_spreadsheet() -> None:
    rows = [{"age": "[70-80)", "medical_specialty": '=HYPERLINK("x")', "time_in_hospital": 5}]
    out = results_csv(rows, [{"probability": 0.12345, "flagged": False}]).decode()
    lines = out.splitlines()
    assert lines[0].startswith("row,age,time_in_hospital,medical_specialty")
    assert lines[0].endswith("probability,flagged")
    assert "'=HYPERLINK" in out
    assert lines[1].endswith("0.1235,False")
    assert safe_cell("-1") == "'-1"
    assert safe_cell(5) == 5
