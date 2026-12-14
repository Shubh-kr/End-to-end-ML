"""Read an uploaded CSV into encounters the model service accepts, and write results back out.

The reader checks what it can before anything is sent: the size, the columns, and that numbers
are whole numbers. The model service checks the rest (ranges, codes and allowed values) and its
answers are mapped back to row numbers.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any

from readmission_web.fields import BY_NAME, FIELDS, SOURCE_ONLY_COLUMNS

MAX_BYTES = 2 * 1024 * 1024
MISSING = {"", "?", "None", "NULL", "null", "NaN", "nan"}
WHOLE_NUMBER = re.compile(r"^[+-]?\d+(?:\.0+)?$")
# A cell starting with one of these may run as a formula when the results open in a spreadsheet.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class RowError:
    row: int
    column: str | None
    message: str

    def describe(self) -> str:
        where = f"Row {self.row}" + (f", column {self.column}" if self.column else "")
        return f"{where}: {self.message}"


@dataclass
class Parsed:
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and not self.problems and bool(self.rows)


def read_csv(data: bytes, max_rows: int) -> Parsed:
    """Parse ``data``. Rows are numbered from 1, not counting the header."""
    parsed = Parsed()
    if len(data) > MAX_BYTES:
        parsed.problems.append(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
        return parsed
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        parsed.problems.append("The file is not UTF-8 text. Save it as CSV UTF-8 and try again.")
        return parsed

    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [name.strip() for name in (reader.fieldnames or [])]
    if not header:
        parsed.problems.append("The file is empty.")
        return parsed
    reader.fieldnames = header
    if len(set(header)) != len(header):
        parsed.problems.append("Some column names appear twice.")
        return parsed

    required = [spec.name for spec in FIELDS if spec.required]
    missing = [name for name in required if name not in header]
    if missing:
        parsed.problems.append("Missing required columns: " + ", ".join(missing) + ".")
        return parsed
    parsed.ignored_columns = [
        name for name in header if name not in BY_NAME and name not in SOURCE_ONLY_COLUMNS
    ]

    try:
        for number, record in enumerate(reader, start=1):
            if number > max_rows:
                parsed.problems.append(f"The file has more than {max_rows} rows.")
                return parsed
            if None in record:
                parsed.errors.append(RowError(number, None, "has more cells than the header"))
                continue
            parsed.rows.append(_encounter(number, record, parsed.errors))
    except csv.Error as error:
        parsed.problems.append(f"The file is not valid CSV: {error}.")
        return parsed

    if not parsed.rows and not parsed.errors:
        parsed.problems.append("The file has a header but no rows.")
    return parsed


def _encounter(number: int, record: dict[str, str | None], errors: list[RowError]) -> dict:
    encounter: dict[str, Any] = {}
    for spec in FIELDS:
        raw = record.get(spec.name)
        if raw is None:
            continue  # optional column not in the file; the service uses its default
        value = raw.strip()
        if value in MISSING:
            if spec.required:
                errors.append(RowError(number, spec.name, "is empty"))
            elif spec.kind in ("text", "choice") and spec.default is None:
                encounter[spec.name] = None
            continue
        if spec.kind in ("count", "code"):
            if not WHOLE_NUMBER.match(value):
                errors.append(RowError(number, spec.name, "is not a whole number"))
                continue
            encounter[spec.name] = int(float(value))
        else:
            encounter[spec.name] = value
    return encounter


def safe_cell(value: Any) -> Any:
    """Make a value safe to open in a spreadsheet: text that looks like a formula gets a quote."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def results_csv(rows: list[dict[str, Any]], predictions: list[dict[str, Any]]) -> bytes:
    """The uploaded columns the model read, plus each row's probability and flag."""
    columns = [spec.name for spec in FIELDS if any(spec.name in row for row in rows)]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["row", *columns, "probability", "flagged"])
    for number, (row, prediction) in enumerate(zip(rows, predictions, strict=True), start=1):
        cells = [safe_cell(row.get(name)) for name in columns]
        writer.writerow([number, *cells, f"{prediction['probability']:.4f}", prediction["flagged"]])
    return out.getvalue().encode("utf-8")


def sample_csv() -> bytes:
    """A small made-up file showing the expected columns."""
    rows = [
        [
            "[70-80)",
            "Female",
            "Caucasian",
            1,
            3,
            7,
            5,
            45,
            1,
            18,
            0,
            1,
            2,
            9,
            "428",
            "250.02",
            "401",
            "InternalMedicine",
            "MC",
            "None",
            ">8",
            "Ch",
            "Yes",
            "Steady",
            "Up",
        ],
        [
            "[50-60)",
            "Male",
            "AfricanAmerican",
            3,
            1,
            1,
            2,
            30,
            0,
            10,
            0,
            0,
            0,
            5,
            "414",
            "250",
            "",
            "Cardiology",
            "",
            "None",
            "None",
            "No",
            "Yes",
            "No",
            "Steady",
        ],
        [
            "[80-90)",
            "Female",
            "",
            1,
            6,
            7,
            9,
            60,
            2,
            24,
            1,
            2,
            4,
            9,
            "486",
            "428",
            "V58",
            "",
            "MC",
            ">200",
            "Norm",
            "Ch",
            "Yes",
            "No",
            "Down",
        ],
    ]
    header = [
        "age",
        "gender",
        "race",
        "admission_type_id",
        "discharge_disposition_id",
        "admission_source_id",
        "time_in_hospital",
        "num_lab_procedures",
        "num_procedures",
        "num_medications",
        "number_outpatient",
        "number_emergency",
        "number_inpatient",
        "number_diagnoses",
        "diag_1",
        "diag_2",
        "diag_3",
        "medical_specialty",
        "payer_code",
        "max_glu_serum",
        "A1Cresult",
        "change",
        "diabetesMed",
        "metformin",
        "insulin",
    ]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")
