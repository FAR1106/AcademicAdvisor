"""Read uploaded academic datasets (CSV / XLSX / XLS / JSON / PDF) into a table and
suggest how its columns map onto the canonical schema.

Nothing here is specific to one institution: detection uses column-name aliases plus
the values in each column, and every suggestion carries a confidence so that uncertain
ones are put in front of the college administrator instead of being applied silently.
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from shared.utilities import clean_text, looks_like_course_code

SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".xls", ".json", ".pdf"}

# Canonical single-value fields a column can be mapped to.
CANONICAL_FIELDS = [
    "course_code",
    "course_subject",
    "course_number",
    "course_title",
    "description",
    "prerequisites",
    "corequisites",
    "credits",
    "department",
    "academic_period",
    "prerequisite_count",
]
# Targets that several columns may share.
MULTI_TARGETS = ["prerequisite_item", "corequisite_item", "extra", "ignore"]
ALL_TARGETS = CANONICAL_FIELDS + MULTI_TARGETS

FIELD_LABELS = {
    "course_code": "Course code",
    "course_subject": "Subject prefix (combined with course number)",
    "course_number": "Course number (combined with subject prefix)",
    "course_title": "Course title",
    "description": "Description",
    "prerequisites": "Prerequisites (text or list)",
    "corequisites": "Corequisites (text or list)",
    "credits": "Credits",
    "department": "Department",
    "academic_period": "Academic period",
    "prerequisite_count": "Prerequisite count (used for cross-checking)",
    "prerequisite_item": "One prerequisite per column",
    "corequisite_item": "One corequisite per column",
    "extra": "Keep as additional information",
    "ignore": "Ignore",
}

_ALIASES: dict[str, list[str]] = {
    "course_code": ["course", "coursecode", "courseid", "subjectcode", "code", "courseno", "modulecode", "unitcode", "catalognumber", "coursekey"],
    "course_subject": ["subject", "subj", "prefix", "subjectarea", "subjectprefix", "deptcode"],
    "course_number": ["number", "num", "coursenumber", "coursenum", "catalognbr"],
    "course_title": ["coursename", "title", "subjectname", "name", "coursetitle", "modulename", "moduletitle", "unitname", "longtitle"],
    "description": ["description", "coursedescription", "details", "desc", "summary", "overview", "synopsis", "about"],
    "prerequisites": ["prerequisites", "prerequisite", "prereq", "prereqs", "prerequisitecourses", "requires", "requirements", "prerequisitelist", "prerequisitetext"],
    "corequisites": ["corequisites", "corequisite", "coreq", "coreqs", "corequisitecourses"],
    "credits": ["credits", "credit", "credithours", "units", "hours", "creditunits", "ects", "creditpoints", "credithrs"],
    "department": ["department", "dept", "faculty", "school", "division", "departmentname"],
    "academic_period": ["semester", "term", "academicperiod", "yearterm", "session", "period", "offered", "termoffered", "academicterm"],
    "prerequisite_count": ["prerequisitenumber", "prerequisitecount", "prereqcount", "numprerequisites", "numprereqs", "numberofprerequisites"],
}
_ALIAS_LOOKUP = {alias: fld for fld, aliases in _ALIASES.items() for alias in aliases}
_NUMBERED_REQ_RE = re.compile(r"^(?:(co)?(?:pre)?req(?:uisite)?s?)?[\s_\-]*(\d{1,2})$", re.I)

AUTO_CONFIDENCE = 0.9  # at or above this a suggestion is considered confident


class DatasetLoadError(ValueError):
    """The file could not be read as a dataset."""


@dataclass
class ColumnSuggestion:
    column: str
    target: str
    confidence: float
    reason: str
    sample_values: list[str] = field(default_factory=list)
    filled_ratio: float = 0.0

    @property
    def needs_review(self) -> bool:
        return self.confidence < AUTO_CONFIDENCE


@dataclass
class DatasetInspection:
    file_format: str
    row_count: int
    columns: list[str]
    suggestions: list[ColumnSuggestion]
    preview: list[dict]
    notes: list[str]
    needs_review: bool
    missing_required: list[str]
    unmapped_fields: list[str]

    def to_dict(self) -> dict:
        data = asdict(self)
        for s, obj in zip(data["suggestions"], self.suggestions):
            s["needs_review"] = obj.needs_review
        return data


# --------------------------------------------------------------------------- reading


def _norm_name(name: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DatasetLoadError("Could not decode the file as text.")


def _read_csv(raw: bytes) -> pd.DataFrame:
    text = _decode(raw)
    first = text.split("\n", 1)[0]
    sep = max([",", ";", "\t", "|"], key=first.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise DatasetLoadError("The file is empty.")
    header = [h.strip() for h in rows[0]]
    width = max(len(r) for r in rows)
    # Rows may be shorter than the header (ragged) or longer (unnamed trailing cells).
    header += [f"column_{i + 1}" for i in range(len(header), width)]
    header = _dedupe([h or f"column_{i + 1}" for i, h in enumerate(header)])
    body = [r + [""] * (width - len(r)) for r in rows[1:]]
    return pd.DataFrame(body, columns=header, dtype=str)


def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        if n in seen:
            seen[n] += 1
            out.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 1
            out.append(n)
    return out


def _read_excel(raw: bytes, ext: str, notes: list[str]) -> pd.DataFrame:
    engine = "openpyxl" if ext == ".xlsx" else "xlrd"
    try:
        sheets = pd.read_excel(io.BytesIO(raw), sheet_name=None, dtype=str, engine=engine)
    except Exception as exc:  # corrupt or mislabelled workbook
        raise DatasetLoadError(f"Could not read the spreadsheet: {exc}") from exc
    sheets = {k: v for k, v in sheets.items() if not v.dropna(how="all").empty}
    if not sheets:
        raise DatasetLoadError("The workbook has no data.")
    name, df = max(sheets.items(), key=lambda kv: len(kv[1]))
    if len(sheets) > 1:
        notes.append(f"Workbook has {len(sheets)} sheets with data; using '{name}' (the largest).")
    df.columns = _dedupe([str(c).strip() for c in df.columns])
    return df.dropna(how="all")


def _flatten_json_value(value):
    if isinstance(value, list):
        if all(not isinstance(v, (dict, list)) for v in value):
            return "; ".join(str(v) for v in value if v is not None and str(v).strip())
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


def _read_json(raw: bytes, notes: list[str]) -> pd.DataFrame:
    try:
        data = json.loads(_decode(raw))
    except json.JSONDecodeError as exc:
        raise DatasetLoadError(f"Invalid JSON: {exc}") from exc
    records = None
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        list_values = [(k, v) for k, v in data.items() if isinstance(v, list) and v and all(isinstance(i, dict) for i in v)]
        if list_values:
            key, records = max(list_values, key=lambda kv: len(kv[1]))
            notes.append(f"Using the list under '{key}' as the course records.")
        elif data and all(isinstance(v, dict) for v in data.values()):
            records = [{"record_key": k, **v} for k, v in data.items()]
            notes.append("JSON object is keyed by record; the keys are in the 'record_key' column.")
    if not records or not all(isinstance(r, dict) for r in records):
        raise DatasetLoadError("JSON must be a list of course objects, or an object containing one.")
    flat = []
    for rec in records:
        row = {}
        for k, v in rec.items():
            if isinstance(v, dict) and all(not isinstance(x, (dict, list)) for x in v.values()):
                for k2, v2 in v.items():
                    row[f"{k}.{k2}"] = v2
            else:
                row[k] = _flatten_json_value(v)
        flat.append(row)
    return pd.DataFrame(flat).astype(object)


_PDF_HEAD_RE = re.compile(r"^([A-Z]{2,6}[\s\-]?\d{2,4}[A-Z]{0,2})\s*[:\-–—.]?\s+(.{3,120})$")
_PDF_FIELD_RE = re.compile(r"^(prerequisites?|pre-?req(?:uisite)?s?|corequisites?|co-?reqs?|credits?|credit hours|units)\s*[:\-]\s*(.*)$", re.I)


def _read_pdf(raw: bytes, notes: list[str]) -> pd.DataFrame:
    """Heuristic catalog-PDF pathway: a line starting with a course code opens a record."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        lines: list[str] = []
        for page in reader.pages:
            lines.extend((page.extract_text() or "").splitlines())
    except Exception as exc:
        raise DatasetLoadError(f"Could not read the PDF: {exc}") from exc
    records: list[dict] = []
    current: dict | None = None
    target = "description"
    for raw_line in lines:
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        head = _PDF_HEAD_RE.match(line)
        fld = _PDF_FIELD_RE.match(line)
        if head and not fld:
            current = {"course_code": head.group(1), "course_title": head.group(2).strip(), "description": "", "prerequisites": "", "corequisites": "", "credits": ""}
            records.append(current)
            target = "description"
        elif current is not None and fld:
            label = fld.group(1).lower()
            target = "corequisites" if label.startswith("co") else "credits" if label.startswith(("credit", "unit")) else "prerequisites"
            current[target] = fld.group(2).strip()
        elif current is not None:
            current[target] = (current[target] + " " + line).strip()
    if not records:
        raise DatasetLoadError(
            "No course records were recognised in the PDF. The PDF pathway expects text (not scanned) "
            "catalog pages where each course starts with its code on a new line."
        )
    notes.append(
        "PDF records are extracted heuristically from the page text. Check the preview carefully before publishing."
    )
    return pd.DataFrame(records, dtype=str)


def load_table(filename: str, raw: bytes) -> tuple[pd.DataFrame, str, list[str]]:
    """Return (dataframe of strings/None, format, notes)."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DatasetLoadError(f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}.")
    if not raw:
        raise DatasetLoadError("The file is empty.")
    notes: list[str] = []
    if ext == ".csv":
        df = _read_csv(raw)
    elif ext in (".xlsx", ".xls"):
        df = _read_excel(raw, ext, notes)
    elif ext == ".json":
        df = _read_json(raw, notes)
    else:
        df = _read_pdf(raw, notes)
    df.columns = [str(c) for c in df.columns]
    df = df.apply(lambda col: col.map(clean_text))
    df = df.dropna(how="all").reset_index(drop=True)
    if df.empty:
        raise DatasetLoadError("The file contains a header but no data rows.")
    return df, ext.lstrip("."), notes


# ----------------------------------------------------------------------- detection


def _column_stats(series: pd.Series) -> tuple[list[str], float, float, float, float]:
    values = [v for v in series.tolist() if v is not None]
    filled = len(values) / max(len(series), 1)
    sample = values[:400]
    n = max(len(sample), 1)
    code_like = sum(looks_like_course_code(v) for v in sample) / n
    numeric = sum(bool(re.fullmatch(r"\d{1,4}[A-Za-z]?", v)) for v in sample) / n
    short_alpha = sum(bool(re.fullmatch(r"[A-Za-z]{2,6}", v)) for v in sample) / n
    return values[:3], filled, code_like, numeric, short_alpha


def suggest_mapping(df: pd.DataFrame) -> list[ColumnSuggestion]:
    stats = {c: _column_stats(df[c]) for c in df.columns}
    out: list[ColumnSuggestion] = []
    for col in df.columns:
        sample, filled, code_like, numeric, short_alpha = stats[col]
        norm = _norm_name(col)
        target, conf, reason = "extra", 0.5, "Column name not recognised; kept as additional information unless you choose otherwise."

        numbered = _NUMBERED_REQ_RE.match(str(col).strip())
        if numbered and (norm.isdigit() or "req" in norm):
            kind = "corequisite_item" if numbered.group(1) else "prerequisite_item"
            if code_like >= 0.8:
                target, conf, reason = kind, 0.95, "Numbered column whose values are course codes."
            elif not sample:
                target, conf, reason = kind, 0.75, "Numbered column in a series of requisite columns, but it has no values."
            else:
                target, conf, reason = kind, 0.6, "Numbered column, but its values do not all look like course codes."
        elif norm in _ALIAS_LOOKUP:
            target, conf, reason = _ALIAS_LOOKUP[norm], 1.0, f"Column name '{col}' is a known name for this field."
        else:
            best, score = None, 0.0
            for alias, fld in _ALIAS_LOOKUP.items():
                ratio = difflib.SequenceMatcher(None, norm, alias).ratio()
                if len(alias) >= 5 and alias in norm:
                    ratio = max(ratio, 0.86)
                if ratio > score:
                    best, score = fld, ratio
            if best and score >= 0.8:
                target, conf, reason = best, round(min(score, 0.88), 2), f"Column name '{col}' resembles a known name for this field."

        # Refine using the values.
        if target == "course_code" and sample and code_like < 0.5:
            if numeric >= 0.8:
                target, conf, reason = "course_number", 0.8, "Named like a course code, but the values are numbers only."
            else:
                conf, reason = min(conf, 0.7), "Named like a course code, but the values do not look like typical course codes."
        elif target == "course_number" and code_like >= 0.8:
            target, conf, reason = "course_code", 0.9, "Values are complete course codes."
        elif target == "course_subject" and sample and short_alpha < 0.8:
            target, conf, reason = "course_title", 0.6, "Named 'subject', but the values are not short prefixes; could be the course title."
        elif target == "extra" and code_like >= 0.9 and filled >= 0.9:
            target, conf, reason = "course_code", 0.7, "Values look like course codes, but the column name is not recognised."
        out.append(ColumnSuggestion(col, target, conf, reason, sample, round(filled, 3)))

    # A single-value field can only come from one column: keep the strongest, demote the rest.
    for fld in CANONICAL_FIELDS:
        rivals = [s for s in out if s.target == fld]
        if len(rivals) > 1:
            rivals.sort(key=lambda s: (s.confidence, s.filled_ratio), reverse=True)
            tie = rivals[0].confidence == rivals[1].confidence
            if tie:
                rivals[0].confidence = min(rivals[0].confidence, 0.8)
                rivals[0].reason += f" Other columns could also be this field: {', '.join(r.column for r in rivals[1:])}."
            for r in rivals[1:]:
                r.target, r.confidence = "extra", 0.6
                r.reason = f"Also looks like '{fld}', but '{rivals[0].column}' was chosen; kept as additional information."

    _promote_department_prefix(df, out)

    has_code = any(s.target == "course_code" for s in out)
    has_parts = {s.target for s in out} >= {"course_subject", "course_number"}
    if has_code and has_parts:
        for s in out:
            if s.target in ("course_subject", "course_number"):
                s.target, s.confidence = "extra", 0.7
                s.reason = "A full course-code column exists, so this part is kept as additional information."
    elif not has_code:
        for s in out:
            # A lone subject or number column is not enough to identify a course.
            if s.target in ("course_subject", "course_number") and not has_parts:
                s.confidence = min(s.confidence, 0.6)
    return out


# Subject prefixes as some catalogs write them: "CSE", "E E", "B BIO", "CS&SS" (University of Washington style).
_PREFIX_VALUE_RE = re.compile(r"^[A-Z][A-Z&]*(?: [A-Z&]+){0,2}$")


def is_prefix_like(value: str) -> bool:
    letters = re.sub(r"[^A-Z]", "", value)
    return bool(_PREFIX_VALUE_RE.match(value)) and 1 <= len(letters) <= 8 and len(value) <= 12


def _promote_department_prefix(df: pd.DataFrame, out: list[ColumnSuggestion]) -> None:
    """A 'Department' column holding subject prefixes next to a numbers-only 'Code' column is a split course code.

    Without this, catalogs such as UW's (Department='E E', Code='235') have no course code at all.
    """
    targets = {s.target for s in out}
    if "course_code" in targets or "course_subject" in targets:
        return
    number = next((s for s in out if s.target == "course_number"), None)
    dept = next((s for s in out if s.target == "department"), None)
    if number is None or dept is None:
        return
    values = [v for v in df[dept.column].tolist()[:2000] if v is not None]
    if not values or sum(is_prefix_like(v) for v in values) / len(values) < 0.95:
        return
    dept.target, dept.confidence = "course_subject", 0.9
    dept.reason = "Values are short subject prefixes (e.g. 'E E', 'CSE'); combined with the course number to form the course code."
    number.confidence = max(number.confidence, 0.9)
    number.reason = f"Numbers only; combined with the subject prefix in '{dept.column}' to form the course code."


def inspect_dataset(filename: str, raw: bytes, preview_rows: int = 15) -> tuple[pd.DataFrame, DatasetInspection]:
    df, fmt, notes = load_table(filename, raw)
    suggestions = suggest_mapping(df)
    targets = {s.target for s in suggestions}
    missing_required = []
    if "course_code" not in targets and not {"course_subject", "course_number"} <= targets:
        missing_required.append("course_code")
    unmapped = [f for f in ("course_title", "description", "prerequisites", "corequisites", "credits", "department", "academic_period")
                if f not in targets and not (f == "prerequisites" and "prerequisite_item" in targets)
                and not (f == "corequisites" and "corequisite_item" in targets)]
    inspection = DatasetInspection(
        file_format=fmt,
        row_count=len(df),
        columns=list(df.columns),
        suggestions=suggestions,
        preview=df.head(preview_rows).where(df.head(preview_rows).notna(), None).to_dict(orient="records"),
        notes=notes,
        needs_review=bool(missing_required) or any(s.needs_review for s in suggestions),
        missing_required=missing_required,
        unmapped_fields=unmapped,
    )
    return df, inspection


def validate_mapping(mapping: dict[str, str], columns: list[str]) -> list[str]:
    """Structural problems with an administrator-supplied mapping (empty list = usable)."""
    problems = []
    for col, target in mapping.items():
        if col not in columns:
            problems.append(f"Column '{col}' is not in the file.")
        if target not in ALL_TARGETS:
            problems.append(f"'{target}' is not a valid field for column '{col}'.")
    for col in columns:
        if col not in mapping:
            problems.append(f"Column '{col}' has no mapping. Choose a field, 'extra' or 'ignore'.")
    for fld in CANONICAL_FIELDS:
        cols = [c for c, t in mapping.items() if t == fld]
        if len(cols) > 1:
            problems.append(f"Field '{fld}' is mapped from more than one column: {', '.join(cols)}.")
    targets = set(mapping.values())
    if "course_code" not in targets and not {"course_subject", "course_number"} <= targets:
        problems.append("A course code is required: map a course-code column, or both a subject prefix and a course number.")
    return problems
