"""Dataset ingestion: formats, column detection, normalisation, validation."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from shared.dataset_loader import DatasetLoadError, inspect_dataset, validate_mapping
from shared.preprocessing import build_document_text, normalise_dataset, parse_requisites
from tests.conftest import to_bytes


def mapping_of(inspection) -> dict[str, str]:
    return {s.column: s.target for s in inspection.suggestions}


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "xls", "json"])
def test_formats_detect_the_same_mapping(renamed_columns, fmt):
    df, insp = inspect_dataset(f"catalog.{fmt}", to_bytes(renamed_columns, fmt))
    m = mapping_of(insp)
    assert insp.row_count == 4
    assert m["ModuleCode"] == "course_code"
    assert m["ModuleTitle"] == "course_title"
    assert m["Summary"] == "description"
    assert m["Prereq"] == "prerequisites"
    assert m["Units"] == "credits"
    assert m["Faculty"] == "department"
    assert m["Term"] == "academic_period"
    assert m["Delivery mode"] == "extra"
    records, report = normalise_dataset(df, m)
    assert report.valid_records == 4
    codes = {r.course_code for r in records}
    assert codes == {"ENG 101", "ENG 201", "ENG 301", "PHY 110"}


def test_uiuc_layout_numbered_prerequisite_columns(uiuc_style):
    df, insp = inspect_dataset("u.csv", to_bytes(uiuc_style, "csv"))
    m = mapping_of(insp)
    assert m["Course"] == "course_code"
    assert m["PrerequisiteNumber"] == "prerequisite_count"
    assert m["0"] == m["1"] == "prerequisite_item"
    records, report = normalise_dataset(df, m)
    cs225 = next(r for r in records if r.course_code == "CS 225")
    # A list of codes in separate columns says nothing about AND/OR: kept as unspecified, flagged ambiguous.
    assert {i.relationship_type for i in cs225.items("prerequisite")} == {"unspecified"}
    assert cs225.requisites_ambiguous
    assert "without saying whether all are required" in build_document_text(cs225, [])
    assert set(report.fields_not_provided) >= {"course_title", "description", "credits"}


def test_and_or_text_is_parsed_into_groups():
    items, ambiguous = parse_requisites("CS 125 and (CS 173 or MATH 213)")
    assert not ambiguous
    assert [(i.course_code, i.relationship_type, i.group_id) for i in items] == [
        ("CS 125", "required", 1), ("CS 173", "alternative", 2), ("MATH 213", "alternative", 2)]


def test_nested_and_inside_or_is_not_guessed():
    items, ambiguous = parse_requisites("(CS 125 and CS 173) or MATH 213")
    assert ambiguous and {i.relationship_type for i in items} == {"unspecified"}


def test_text_without_codes_is_preserved_not_invented():
    items, ambiguous = parse_requisites("Consent of instructor")
    assert items == [] and not ambiguous


def test_missing_optional_fields_are_reported():
    df = pd.DataFrame({"Course Code": ["BIO 100", "BIO 200"], "Title": ["Biology", None]})
    df2, insp = inspect_dataset("b.csv", to_bytes(df, "csv"))
    records, report = normalise_dataset(df2, mapping_of(insp))
    assert report.valid_records == 2
    assert "description" in report.fields_not_provided
    assert any(w["type"] == "missing_values" and w["field"] == "course_title" for w in report.warnings)
    doc = build_document_text(next(r for r in records if r.course_code == "BIO 200"), [])
    assert "Not provided in the dataset for this course: title, description" in doc


def test_duplicates_and_invalid_rows():
    df = pd.DataFrame({
        "Course": ["CS 101", "cs101", "CS 102", None, "CS 102"],
        "Title": ["Intro", "Intro", "Data", "Orphan", "Different title"],
    })
    df2, insp = inspect_dataset("d.csv", to_bytes(df, "csv"))
    records, report = normalise_dataset(df2, mapping_of(insp))
    assert report.valid_records == 2
    assert report.rejected_rows == 1 and report.errors[0]["issue"] == "Missing course code"
    assert report.duplicate_rows == 2
    assert report.conflicting_duplicates == 1
    assert {d["kind"] for d in report.duplicates} == {"identical", "conflicting"}
    assert next(r for r in records if r.course_code == "CS 102").course_title == "Data"  # first occurrence kept


def test_subject_and_number_columns_are_combined():
    df = pd.DataFrame({"Subject": ["CS", "MATH"], "Number": ["225", "241"], "Name": ["Data Structures", "Calculus III"]})
    df2, insp = inspect_dataset("s.csv", to_bytes(df, "csv"))
    m = mapping_of(insp)
    assert m["Subject"] == "course_subject" and m["Number"] == "course_number"
    records, _ = normalise_dataset(df2, m)
    assert {r.course_code for r in records} == {"CS 225", "MATH 241"}


def test_unknown_columns_need_review_and_mapping_is_validated():
    df = pd.DataFrame({"Kode": ["AB 100", "AB 200"], "Omschrijving": ["Een", "Twee"]})
    _, insp = inspect_dataset("x.csv", to_bytes(df, "csv"))
    assert insp.needs_review  # not silently guessed
    problems = validate_mapping({"Kode": "extra", "Omschrijving": "extra"}, ["Kode", "Omschrijving"])
    assert any("course code is required" in p for p in problems)
    assert validate_mapping({"Kode": "course_code", "Omschrijving": "description"}, ["Kode", "Omschrijving"]) == []
    assert any("more than one column" in p for p in validate_mapping({"Kode": "course_code", "Omschrijving": "course_code"}, ["Kode", "Omschrijving"]))


def test_nested_json_with_list_prerequisites():
    data = {"institution": "X", "courses": [
        {"code": "AB 100", "title": "One", "prerequisites": []},
        {"code": "AB 200", "title": "Two", "prerequisites": ["AB 100"]},
    ]}
    df, insp = inspect_dataset("c.json", json.dumps(data).encode())
    assert any("courses" in n for n in insp.notes)
    records, _ = normalise_dataset(df, mapping_of(insp))
    assert [i.course_code for i in next(r for r in records if r.course_code == "AB 200").items("prerequisite")] == ["AB 100"]


def test_prerequisites_read_from_description_when_no_column():
    df = pd.DataFrame({"Course": ["CS 225"], "Description": ["Data structures. Prerequisite: CS 125 or ECE 220; CS 173 or MATH 213."]})
    df2, insp = inspect_dataset("p.csv", to_bytes(df, "csv"))
    records, report = normalise_dataset(df2, mapping_of(insp))
    groups = {i.group_id for i in records[0].items("prerequisite")}
    assert groups == {1, 2}
    assert any(w["type"] == "derived_from_description" for w in report.warnings)


@pytest.mark.parametrize("name,raw", [("a.txt", b"x"), ("a.csv", b""), ("a.json", b"{not json"), ("a.csv", b"Course\n")])
def test_unreadable_files_are_rejected(name, raw):
    with pytest.raises(DatasetLoadError):
        inspect_dataset(name, raw)


def test_html_entities_are_decoded():
    df = pd.DataFrame({"Course": ["CS 374"], "Title": ["Algorithms &amp; Models of Computation"], "Description": ["Uses &quot;proofs&quot;."]})
    df2, insp = inspect_dataset("h.csv", to_bytes(df, "csv"))
    records, _ = normalise_dataset(df2, mapping_of(insp))
    assert records[0].course_title == "Algorithms & Models of Computation"
    assert records[0].description == 'Uses "proofs".'


def test_uw_layout_split_code_with_spaced_prefixes():
    """UW catalog: Department holds prefixes like 'E E' / 'B BIO' and Code holds only the number."""
    csv_text = (
        "Campus,Department,Code,Name,Credits,Areas of Knowledge,Prerequisites,Offered\n"
        "Seattle,BIO,180,Introductory Biology,5,NW,,\"A,W\"\n"
        "Bothell,B BIO,180,Introductory Biology,5,NW,,A\n"
        "Bothell,B BIO,200,Cell Biology,5,NW,B BIO 180,W\n"
        "Seattle,E E,215,Fundamentals of Electrical Engineering,4,,,A\n"
        "Seattle,E E,235,Continuous Time Linear Systems,5,,\"E E 215,MATH 136\",\"A,W,Sp\"\n"
        "Seattle,CS&SS,221,Statistical Concepts,5,,,A\n"
    )
    df, ins = inspect_dataset("uw.csv", csv_text.encode())
    mapping = {s.column: s.target for s in ins.suggestions}
    assert mapping["Department"] == "course_subject" and mapping["Code"] == "course_number"
    assert not ins.missing_required
    recs, report = normalise_dataset(df, mapping)
    by = {r.course_code: r for r in recs}
    assert report.rejected_rows == 0 and {"E E 235", "B BIO 200", "CS&SS 221", "BIO 180", "B BIO 180"} <= set(by)
    assert [i.course_code for i in by["B BIO 200"].requisites] == ["B BIO 180"]  # not Seattle's BIO 180
    assert [i.course_code for i in by["E E 235"].requisites] == ["E E 215", "MATH 136"]


def test_department_names_are_not_mistaken_for_prefixes():
    csv_text = "Department,Code,Name\nComputer Science,101,Intro\nMathematics,221,Calculus\n"
    df, ins = inspect_dataset("x.csv", csv_text.encode())
    assert {s.column: s.target for s in ins.suggestions}["Department"] == "department"


def test_hyphenated_codes_in_requisite_text_resolve_to_dataset_codes():
    """Codes like 'LTU-ENG101' must not be read as 'ENG 101' in prerequisite text."""
    csv_text = ("Module Code;Module Title;ECTS;Requires\n"
                "LTU-ENG101;Maths I;6;\n"
                "LTU-ENG102;Maths II;6;LTU-ENG101\n"
                "LTU-CSC310;Algorithms;5;LTU-ENG101 or LTU-ENG 102\n")
    df, ins = inspect_dataset("modules.csv", csv_text.encode())
    mapping = {s.column: s.target for s in ins.suggestions}
    mapping["Module Code"] = "course_code"
    recs, report = normalise_dataset(df, mapping)
    by = {r.course_code: r for r in recs}
    assert [(i.course_code, i.relationship_type) for i in by["LTU-CSC310"].requisites] == [
        ("LTU-ENG101", "alternative"), ("LTU-ENG102", "alternative")]
    assert report.requisite_summary["unknown_codes"] == 0
