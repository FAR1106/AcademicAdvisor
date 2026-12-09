"""Shared fixtures. Integration tests use a separate MySQL database (DB_TEST_NAME) that is
created and dropped by the suite; they are skipped when MySQL is not reachable."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def to_bytes(df: pd.DataFrame, fmt: str) -> bytes:
    if fmt == "csv":
        return df.to_csv(index=False).encode("utf-8")
    if fmt == "json":
        return json.dumps(df.where(df.notna(), None).to_dict(orient="records")).encode("utf-8")
    buf = io.BytesIO()
    if fmt == "xlsx":
        df.to_excel(buf, index=False, engine="openpyxl")
    elif fmt == "xls":
        import xlwt

        book = xlwt.Workbook()
        sheet = book.add_sheet("catalog")
        for c, name in enumerate(df.columns):
            sheet.write(0, c, name)
        for r, row in enumerate(df.itertuples(index=False), start=1):
            for c, value in enumerate(row):
                if value is not None and value == value:
                    sheet.write(r, c, str(value))
        book.save(buf)
    return buf.getvalue()


@pytest.fixture
def uiuc_style() -> pd.DataFrame:
    return pd.DataFrame({
        "Course": ["CS 101", "CS 125", "CS 225", "MATH 213"],
        "PrerequisiteNumber": ["0", "0", "2", "0"],
        "0": [None, None, "CS 125", None],
        "1": [None, None, "MATH 213", None],
    })


@pytest.fixture
def renamed_columns() -> pd.DataFrame:
    """A different college: different names, text prerequisites with AND/OR, extra fields."""
    return pd.DataFrame({
        "ModuleCode": ["ENG101", "ENG201", "ENG301", "PHY110"],
        "ModuleTitle": ["Writing I", "Writing II", "Rhetoric", "Mechanics"],
        "Summary": ["Basic writing.", "More writing.", "Argument.", "Motion and forces."],
        "Prereq": [None, "ENG101", "ENG201 and (PHY110 or ENG101)", None],
        "Units": ["3", "3", "4", "4"],
        "Faculty": ["Arts", "Arts", "Arts", "Science"],
        "Term": ["Fall", "Spring", "Fall", "Fall"],
        "Delivery mode": ["Online", "Campus", "Campus", "Campus"],
    })
