"""Normalise a mapped dataset into canonical course records, validate it, and turn
records into text documents for embedding.

Prerequisite semantics are only recorded when the source states them. A bare list of
codes is stored with relationship_type 'unspecified' rather than being read as
"all required".
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

import pandas as pd
from pydantic import BaseModel, Field

from shared.utilities import clean_text, code_key, find_course_codes, normalize_course_code, sha256_text

MAX_CODE_LENGTH = 32
OPTIONAL_FIELDS = ["course_title", "description", "credits", "department", "academic_period", "prerequisites", "corequisites"]
_FIELD_NAMES = {
    "course_title": "title",
    "description": "description",
    "credits": "credits",
    "department": "department",
    "academic_period": "academic period",
    "prerequisites": "prerequisites",
    "corequisites": "corequisites",
}


class RequisiteItem(BaseModel):
    kind: str  # prerequisite | corequisite
    course_code: str
    code_key: str
    relationship_type: str  # required | alternative | unspecified
    group_id: int | None = None
    source_text: str | None = None


class CourseRecord(BaseModel):
    course_code: str
    code_key: str
    course_title: str | None = None
    description: str | None = None
    credits: str | None = None
    department: str | None = None
    academic_period: str | None = None
    prerequisite_text: str | None = None
    corequisite_text: str | None = None
    requisites: list[RequisiteItem] = Field(default_factory=list)
    requisites_ambiguous: bool = False
    extra: dict[str, str] = Field(default_factory=dict)
    source_record: str
    content_hash: str = ""

    def items(self, kind: str) -> list[RequisiteItem]:
        return [r for r in self.requisites if r.kind == kind]


class ValidationReport(BaseModel):
    status: str  # valid | valid_with_warnings | invalid
    total_rows: int
    valid_records: int
    rejected_rows: int
    duplicate_rows: int
    conflicting_duplicates: int
    errors: list[dict] = Field(default_factory=list)  # row-level, record rejected
    warnings: list[dict] = Field(default_factory=list)  # dataset-level summaries
    duplicates: list[dict] = Field(default_factory=list)
    field_coverage: dict[str, float] = Field(default_factory=dict)
    fields_not_provided: list[str] = Field(default_factory=list)
    requisite_summary: dict[str, int] = Field(default_factory=dict)
    truncated: bool = False


# ------------------------------------------------------------ requisite parsing

_OR_RE = re.compile(r"\bor\b|/|\beither\b", re.I)
_AND_RE = re.compile(r"\band\b|;|&|\+|\bplus\b", re.I)
_ONE_OF_RE = re.compile(r"\b(one of|any of|either of|one from|any one of|choose one)\b", re.I)
_CODE_SPAN_RE = re.compile(r"\b([A-Za-z]{2,6})[\s\-_]?(\d{2,4}[A-Za-z]{0,2})\b")


_CODE_PARTS_RE = re.compile(r"^(.*?[A-Za-z&])[\s\-_]*(\d{2,4}[A-Za-z]{0,2})$")


@dataclass
class DatasetCodes:
    """How this dataset writes course codes, for finding them in requisite text.

    The generic pattern only sees 'ABC 123'. Catalogs also use prefixes with spaces ('E E 235', 'B BIO 180'),
    symbols ('CS&SS 221') or hyphens ('LTU-ENG101'); `pattern` matches the dataset's own prefixes and `display`
    turns a match back into the code exactly as the dataset writes it.
    """
    pattern: re.Pattern
    display: dict[str, str]


def code_prefix(code: str) -> str | None:
    m = _CODE_PARTS_RE.match(re.sub(r"\s+", " ", str(code or "")).strip())
    return m.group(1).upper() if m else None


def dataset_codes(codes) -> DatasetCodes | None:
    """DatasetCodes for the given course codes, or None when every prefix is an ordinary 2-6 letter one."""
    codes = [normalize_course_code(c) for c in codes if c]
    irregular = {p for p in (code_prefix(c) for c in codes) if p and not re.fullmatch(r"[A-Z]{2,6}", p)}
    if not irregular:
        return None
    sep = r"[\s\-_]*"
    alts = "|".join(sep.join(re.escape(t) for t in re.split(r"[\s\-_]+", pre) if t)
                    for pre in sorted(irregular, key=len, reverse=True))
    pattern = re.compile(rf"(?<![A-Za-z0-9&])({alts}){sep}(\d{{2,4}}[A-Za-z]{{0,2}})(?![A-Za-z0-9])", re.I)
    return DatasetCodes(pattern, {code_key(c): c for c in codes})


def subject_code_pattern(subjects) -> DatasetCodes | None:
    """Kept for callers that only have subject prefixes (e.g. 'E E', 'CS&SS')."""
    return dataset_codes(f"{s} 100" for s in subjects if s)


def _code_spans(text: str, codes: DatasetCodes | None) -> list[tuple[int, int, str]]:
    known = set(find_course_codes(text))
    generic = [(m.start(), m.end(), f"{m.group(1).upper()} {m.group(2).upper()}") for m in _CODE_SPAN_RE.finditer(text)]
    generic = [s for s in generic if s[2] in known]
    if codes is None:
        return generic
    special = []
    for m in codes.pattern.finditer(text):
        written = normalize_course_code(re.sub(r"\s+", " ", m.group(1)) + " " + m.group(2))
        special.append((m.start(), m.end(), codes.display.get(code_key(written), written)))
    # Dataset prefixes win where they overlap a generic match ('B BIO 180' is not 'BIO 180').
    kept = special + [g for g in generic if not any(g[0] < e and s < g[1] for s, e, _ in special)]
    return sorted(kept)


def parse_requisites(text: str | None, kind: str = "prerequisite",
                     subject_pattern: DatasetCodes | None = None) -> tuple[list[RequisiteItem], bool]:
    """Parse free text such as 'CS 125 and (CS 173 or MATH 213)'.

    Returns (items, ambiguous). Items in the same OR-group share a group_id and are
    'alternative'; single-member groups are 'required'. When the text does not say how
    the courses relate, every item is 'unspecified' and ambiguous is True.
    """
    text = clean_text(text)
    if not text:
        return [], False
    spans = _code_spans(text, subject_pattern)
    # De-duplicate repeated mentions, keeping first position.
    seen: set[str] = set()
    spans = [s for s in spans if not (s[2] in seen or seen.add(s[2]))]
    if not spans:
        return [], False

    def make(code: str, rel: str, group: int | None) -> RequisiteItem:
        return RequisiteItem(kind=kind, course_code=code, code_key=code_key(code), relationship_type=rel, group_id=group, source_text=text)

    if len(spans) == 1:
        return [make(spans[0][2], "required", 1)], False

    def unspecified() -> tuple[list[RequisiteItem], bool]:
        return [make(s[2], "unspecified", None) for s in spans], True

    links: list[str] = []
    one_of_active = bool(_ONE_OF_RE.search(text[: spans[0][0]]))
    for (_, end, _), (start, _, _) in zip(spans, spans[1:]):
        gap = text[end:start]
        has_or, has_and = bool(_OR_RE.search(gap)), bool(_AND_RE.search(gap))
        if _ONE_OF_RE.search(gap):
            # "... A; one of B, C": a new alternatives group starts here.
            links.append("AND")
            one_of_active = True
            continue
        residue = re.sub(r"[\s,()\[\]]", "", _AND_RE.sub("", _OR_RE.sub("", gap)))
        if has_or and has_and:
            return unspecified()
        if has_or:
            links.append("OR")
        elif has_and:
            links.append("AND")
            one_of_active = False
        elif residue == "":
            links.append("OR" if one_of_active else "COMMA")
        else:
            return unspecified()  # other words between the codes: do not guess
    # Resolve comma runs from the connective that ends the run ("A, B, or C" / "A, B and C").
    resolved = list(links)
    i = 0
    while i < len(resolved):
        if resolved[i] == "COMMA":
            j = i
            while j < len(resolved) and resolved[j] == "COMMA":
                j += 1
            closing = resolved[j] if j < len(resolved) else None
            opening = resolved[i - 1] if i > 0 else None
            fill = closing or opening
            if fill is None:
                return unspecified()
            for k in range(i, j):
                resolved[k] = fill
            i = j
        else:
            i += 1

    # A parenthesised AND combined with an outer OR cannot be expressed as required/alternative groups.
    if "OR" in resolved and "AND" in resolved:
        for m in re.finditer(r"\(([^()]*)\)", text):
            if _AND_RE.search(m.group(1)) and not _OR_RE.search(m.group(1)):
                return unspecified()
        if text.count("(") != text.count(")"):
            return unspecified()

    groups: list[list[str]] = [[spans[0][2]]]
    for link, span in zip(resolved, spans[1:]):
        if link == "OR":
            groups[-1].append(span[2])
        else:
            groups.append([span[2]])
    items = []
    for gid, members in enumerate(groups, start=1):
        rel = "alternative" if len(members) > 1 else "required"
        items.extend(make(code, rel, gid) for code in members)
    return items, False


_DESC_PREREQ_RE = re.compile(r"\b(?:pre-?requisites?|prereqs?)\s*[:\-]\s*([^.]*(?:\.(?!\s|$)[^.]*)*)\.?", re.I)
_DESC_COREQ_RE = re.compile(r"\b(?:co-?requisites?|coreqs?)\s*[:\-]\s*([^.]*(?:\.(?!\s|$)[^.]*)*)\.?", re.I)


# ---------------------------------------------------------------- normalisation


def _columns_for(mapping: dict[str, str], target: str) -> list[str]:
    return [c for c, t in mapping.items() if t == target]


def normalise_dataset(df: pd.DataFrame, mapping: dict[str, str], max_listed: int = 200) -> tuple[list[CourseRecord], ValidationReport]:
    """Apply a confirmed column mapping. Returns valid records plus a validation report."""
    single = {t: (_columns_for(mapping, t) or [None])[0] for t in (
        "course_code", "course_subject", "course_number", "course_title", "description",
        "prerequisites", "corequisites", "credits", "department", "academic_period", "prerequisite_count")}
    prereq_cols = _columns_for(mapping, "prerequisite_item")
    coreq_cols = _columns_for(mapping, "corequisite_item")
    extra_cols = _columns_for(mapping, "extra")
    for part in ("course_subject", "course_number"):
        # Parts not used to build the code are still worth keeping.
        if single["course_code"] and single[part]:
            extra_cols.append(single[part])

    # This dataset's own code shapes ('E E 235', 'LTU-ENG101'), so requisite text that uses them is read correctly.
    if single["course_code"]:
        raw_codes = df[single["course_code"]].dropna().tolist()
    elif single["course_subject"] and single["course_number"]:
        raw_codes = [f"{a} {b}" for a, b in zip(df[single["course_subject"]], df[single["course_number"]]) if a and b]
    else:
        raw_codes = []
    subject_pattern = dataset_codes(raw_codes)

    records: dict[str, CourseRecord] = {}
    errors: list[dict] = []
    duplicates: list[dict] = []
    dup_rows = conflict_rows = 0
    count_mismatch = derived_from_description = self_reference = 0
    total = len(df)

    for idx, row in enumerate(df.to_dict(orient="records")):
        row_no = idx + 2  # 1-based, after the header row
        get = lambda fld: clean_text(row.get(single[fld])) if single[fld] else None  # noqa: E731

        if single["course_code"]:
            raw_code = get("course_code")
        else:
            subject, number = get("course_subject"), get("course_number")
            raw_code = f"{subject} {number}" if subject and number else None
        if not raw_code:
            errors.append({"row": row_no, "issue": "Missing course code", "value": None})
            continue
        code = normalize_course_code(raw_code)
        key = code_key(code)
        if not key or len(code) > MAX_CODE_LENGTH:
            errors.append({"row": row_no, "issue": "Course code is not usable (empty after cleaning or too long)", "value": raw_code[:60]})
            continue

        description = get("description")
        prereq_text, coreq_text = get("prerequisites"), get("corequisites")
        requisites: list[RequisiteItem] = []
        ambiguous = False

        listed_pre = [clean_text(row.get(c)) for c in prereq_cols]
        listed_pre = [normalize_course_code(v) for v in listed_pre if v]
        listed_co = [normalize_course_code(v) for v in (clean_text(row.get(c)) for c in coreq_cols) if v]

        if prereq_text:
            items, amb = parse_requisites(prereq_text, "prerequisite", subject_pattern)
            requisites += items
            ambiguous |= amb
        elif not prereq_cols and not single["prerequisites"] and description:
            m = _DESC_PREREQ_RE.search(description)
            if m and find_course_codes(m.group(1)):
                prereq_text = clean_text(m.group(1))
                items, amb = parse_requisites(prereq_text, "prerequisite", subject_pattern)
                requisites += items
                ambiguous |= amb
                derived_from_description += 1
        if listed_pre:
            # One code per column: the layout carries no AND/OR information.
            src = ", ".join(listed_pre)
            requisites += [RequisiteItem(kind="prerequisite", course_code=c, code_key=code_key(c), relationship_type="unspecified" if len(listed_pre) > 1 else "required", group_id=None if len(listed_pre) > 1 else 1, source_text=src) for c in dict.fromkeys(listed_pre)]
            ambiguous |= len(listed_pre) > 1
            prereq_text = prereq_text or src

        if coreq_text:
            items, amb = parse_requisites(coreq_text, "corequisite", subject_pattern)
            requisites += items
            ambiguous |= amb
        elif not coreq_cols and not single["corequisites"] and description:
            m = _DESC_COREQ_RE.search(description)
            if m and find_course_codes(m.group(1)):
                coreq_text = clean_text(m.group(1))
                items, amb = parse_requisites(coreq_text, "corequisite", subject_pattern)
                requisites += items
                ambiguous |= amb
        if listed_co:
            src = ", ".join(listed_co)
            requisites += [RequisiteItem(kind="corequisite", course_code=c, code_key=code_key(c), relationship_type="unspecified" if len(listed_co) > 1 else "required", group_id=None if len(listed_co) > 1 else 1, source_text=src) for c in dict.fromkeys(listed_co)]
            coreq_text = coreq_text or src

        if any(r.code_key == key for r in requisites):
            self_reference += 1
            requisites = [r for r in requisites if r.code_key != key]

        declared = get("prerequisite_count")
        if declared is not None:
            try:
                if int(float(declared)) != len([r for r in requisites if r.kind == "prerequisite"]):
                    count_mismatch += 1
            except ValueError:
                pass

        extra = {c: v for c in extra_cols if (v := clean_text(row.get(c))) is not None}
        record = CourseRecord(
            course_code=code, code_key=key,
            course_title=get("course_title"), description=description, credits=get("credits"),
            department=get("department"), academic_period=get("academic_period"),
            prerequisite_text=prereq_text, corequisite_text=coreq_text,
            requisites=requisites, requisites_ambiguous=ambiguous, extra=extra, source_record=f"row {row_no}",
        )
        record.content_hash = sha256_text(build_document_text(record, []))

        if key in records:
            first = records[key]
            identical = first.content_hash == record.content_hash
            dup_rows += 1
            conflict_rows += 0 if identical else 1
            if len(duplicates) < max_listed:
                duplicates.append({"row": row_no, "course_code": code, "first_seen": first.source_record,
                                   "kind": "identical" if identical else "conflicting",
                                   "resolution": "Dropped (same content)" if identical else "Kept the first occurrence; this row differs and was not used"})
            continue
        records[key] = record

    recs = list(records.values())
    n = max(len(recs), 1)
    coverage = {
        "course_title": sum(r.course_title is not None for r in recs) / n,
        "description": sum(r.description is not None for r in recs) / n,
        "credits": sum(r.credits is not None for r in recs) / n,
        "department": sum(r.department is not None for r in recs) / n,
        "academic_period": sum(r.academic_period is not None for r in recs) / n,
        "prerequisites": sum(bool(r.items("prerequisite")) or r.prerequisite_text is not None for r in recs) / n,
        "corequisites": sum(bool(r.items("corequisite")) or r.corequisite_text is not None for r in recs) / n,
    }
    targets = set(mapping.values())
    provided = {
        "prerequisites": bool({"prerequisites", "prerequisite_item"} & targets) or derived_from_description > 0,
        "corequisites": bool({"corequisites", "corequisite_item"} & targets) or coverage["corequisites"] > 0,
    }
    not_provided = [f for f in OPTIONAL_FIELDS if not provided.get(f, f in targets)]

    keys = set(records)
    dangling = Counter(r.course_code for rec in recs for r in rec.requisites if r.code_key not in keys)
    rel = Counter(r.relationship_type for rec in recs for r in rec.requisites)

    warnings: list[dict] = []
    if not_provided:
        warnings.append({"type": "fields_not_provided", "count": len(not_provided),
                         "message": "The dataset has no column for: " + ", ".join(_FIELD_NAMES[f] for f in not_provided) + ". Answers about these will say the information is not available."})
    for fld, ratio in coverage.items():
        if fld not in not_provided and ratio < 1 and fld not in ("prerequisites", "corequisites"):
            warnings.append({"type": "missing_values", "field": fld, "count": len(recs) - round(ratio * len(recs)),
                             "message": f"{len(recs) - round(ratio * len(recs))} courses have no {_FIELD_NAMES[fld]}."})
    if dup_rows:
        warnings.append({"type": "duplicates", "count": dup_rows,
                         "message": f"{dup_rows} duplicate rows ({conflict_rows} with conflicting content). The first occurrence of each course is kept."})
    if rel.get("unspecified"):
        n_amb = sum(r.requisites_ambiguous for r in recs)
        warnings.append({"type": "ambiguous_requisites", "count": n_amb,
                         "message": f"{n_amb} courses list several requisites without saying whether all are required or some are alternatives. They are stored as 'unspecified'."})
    if dangling:
        warnings.append({"type": "unknown_requisite_codes", "count": len(dangling),
                         "message": f"{len(dangling)} requisite codes do not appear as courses in this dataset (for example {', '.join(list(dangling)[:5])})."})
    if count_mismatch:
        warnings.append({"type": "count_mismatch", "count": count_mismatch,
                         "message": f"{count_mismatch} rows declare a prerequisite count that differs from the prerequisites found."})
    if self_reference:
        warnings.append({"type": "self_reference", "count": self_reference,
                         "message": f"{self_reference} courses listed themselves as a requisite; those entries were removed."})
    if derived_from_description:
        warnings.append({"type": "derived_from_description", "count": derived_from_description,
                         "message": f"No prerequisite column was mapped. Prerequisites for {derived_from_description} courses were read from a 'Prerequisite:' sentence in the description."})

    if not recs:
        status = "invalid"
    elif errors or warnings:
        status = "valid_with_warnings"
    else:
        status = "valid"
    report = ValidationReport(
        status=status, total_rows=total, valid_records=len(recs), rejected_rows=len(errors),
        duplicate_rows=dup_rows, conflicting_duplicates=conflict_rows,
        errors=errors[:max_listed], warnings=warnings, duplicates=duplicates,
        field_coverage={k: round(v, 4) for k, v in coverage.items()}, fields_not_provided=not_provided,
        requisite_summary={"total": sum(rel.values()), **dict(rel), "unknown_codes": len(dangling)},
        truncated=len(errors) > max_listed or dup_rows > max_listed,
    )
    return recs, report


# ----------------------------------------------------------- document generation


def describe_requisites(items: list[RequisiteItem], source_text: str | None, label: str) -> str:
    """One sentence stating what the dataset says about a course's requisites."""
    if not items:
        if source_text:
            return f"{label}: {source_text}"
        return f"{label}: none listed."
    if all(i.relationship_type == "unspecified" for i in items):
        codes = ", ".join(i.course_code for i in items)
        return (f"{label}: {codes}. The dataset lists these without saying whether all are required "
                f"or whether some are alternatives.")
    groups: dict[int, list[str]] = defaultdict(list)
    for i in items:
        groups[i.group_id or 0].append(i.course_code)
    parts = []
    for members in groups.values():
        parts.append(members[0] if len(members) == 1 else "one of " + ", ".join(members))
    return f"{label}: " + "; and ".join(parts) + "."


def build_document_text(record: CourseRecord, required_by: list[str], max_required_by: int = 20) -> str:
    """Text embedded for retrieval and shown to the model as a catalog record."""
    head = f"Course: {record.course_code}"
    if record.course_title:
        head += f" - {record.course_title}"
    lines = [head]
    if record.department:
        lines.append(f"Department: {record.department}")
    if record.credits:
        lines.append(f"Credits: {record.credits}")
    if record.academic_period:
        lines.append(f"Academic period: {record.academic_period}")
    if record.description:
        lines.append(f"Description: {record.description}")
    lines.append(describe_requisites(record.items("prerequisite"), record.prerequisite_text, "Prerequisites"))
    if record.items("corequisite") or record.corequisite_text:
        lines.append(describe_requisites(record.items("corequisite"), record.corequisite_text, "Corequisites"))
    if required_by:
        shown = ", ".join(required_by[:max_required_by])
        more = f" and {len(required_by) - max_required_by} more" if len(required_by) > max_required_by else ""
        lines.append(f"Listed as a prerequisite for: {shown}{more}.")
    for k, v in record.extra.items():
        lines.append(f"{k}: {v}")
    missing = [n for f, n in (("course_title", "title"), ("description", "description"), ("credits", "credits"),
                              ("department", "department"), ("academic_period", "academic period")) if getattr(record, f) is None]
    if missing:
        lines.append("Not provided in the dataset for this course: " + ", ".join(missing) + ".")
    return "\n".join(lines)


def required_by_index(records: list[CourseRecord]) -> dict[str, list[str]]:
    """code_key -> codes of courses that list it as a prerequisite."""
    index: dict[str, list[str]] = defaultdict(list)
    for rec in records:
        for item in rec.items("prerequisite"):
            index[item.code_key].append(rec.course_code)
    return index
