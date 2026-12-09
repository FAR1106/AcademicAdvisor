"""Generates benchmark questions and gold answers from an institution's published catalog.

Because the gold answers come from the stored records, any institution gets a benchmark
for its own dataset without code changes. The question wordings below are reserved for
evaluation; the LoRA training set uses different wordings (models/lora/dataset_builder.py).
"""
from __future__ import annotations

import random
import re

from shared.utilities import code_key

CATEGORIES = ["prerequisites", "existence", "invalid_course", "missing_information", "mandatory", "description", "credits", "follow_up"]

QUESTION_TEXT = {
    "prerequisites": "What are the prerequisites for {code}?",
    "existence": "Is {code} offered?",
    "invalid_course": "Is {code} a course I can take here?",
    "mandatory": "Are all the listed prerequisites for {code} mandatory?",
    "description": "What is the course description for {code}?",
    "credits": "How many credit hours does {code} carry?",
    "follow_up_setup": "I am thinking about taking {code}. What is it?",
    "follow_up": "What do I have to complete before it?",
}
MISSING_QUESTIONS = {
    "department": ("Which department offers {code}?", "department"),
    "academic_period": ("In which term is {code} offered?", "academic period"),
    "credits": ("How many credit hours does {code} carry?", "credits"),
    "description": ("What is the course description for {code}?", "description"),
    "course_title": ("What is the full title of {code}?", "title"),
}


def structure_of(prereqs: list[dict]) -> str:
    if not prereqs:
        return "none"
    kinds = {p["relationship_type"] for p in prereqs}
    if kinds == {"unspecified"}:
        return "unspecified"
    if "alternative" in kinds:
        return "alternatives"
    return "all_required" if kinds == {"required"} else "unspecified"


def prerequisite_reference(course: dict) -> str:
    code, prereqs = course["course_code"], course["prerequisites"]
    if not prereqs:
        return f"The catalog lists no prerequisites for {code}."
    structure = structure_of(prereqs)
    codes = ", ".join(p["course_code"] for p in prereqs)
    if structure == "unspecified":
        return f"The catalog lists {codes} as prerequisites for {code}, without saying whether all are required or some are alternatives."
    groups: dict[int, list[str]] = {}
    for p in prereqs:
        groups.setdefault(p["group_id"] or 0, []).append(p["course_code"])
    parts = [g[0] if len(g) == 1 else "one of " + " or ".join(g) for g in groups.values()]
    return f"{code} requires " + ", and ".join(parts) + "."


def mandatory_reference(course: dict) -> str:
    structure = structure_of(course["prerequisites"])
    if structure == "unspecified":
        return "The catalog lists the prerequisites but does not say whether all are required or whether some are alternatives."
    if structure == "alternatives":
        return "No. Some are alternatives: " + prerequisite_reference(course)
    if structure == "all_required":
        return "Yes. " + prerequisite_reference(course)
    return prerequisite_reference(course)


def _pick(pool: list[dict], n: int, rng: random.Random, seen: set[str] | None) -> list[dict]:
    """n courses, split between adapter-seen and unseen courses when that is known."""
    pool = sorted(pool, key=lambda c: c["course_code"])
    if not seen:
        return rng.sample(pool, min(n, len(pool)))
    inside = [c for c in pool if code_key(c["course_code"]) in seen]
    outside = [c for c in pool if code_key(c["course_code"]) not in seen]
    half = (n + 1) // 2
    chosen = rng.sample(inside, min(half, len(inside)))
    chosen += rng.sample(outside, min(n - len(chosen), len(outside)))
    if len(chosen) < n:
        rest = [c for c in pool if c not in chosen]
        chosen += rng.sample(rest, min(n - len(chosen), len(rest)))
    return chosen


def generate_questions(courses: list[dict], per_category: int = 3, seed: int = 2026, lora_seen_codes: list[str] | None = None,
                       institution_name: str = "") -> list[dict]:
    """courses: dicts with course_code, course_title, description, credits, department, academic_period,
    prerequisites=[{course_code, relationship_type, group_id}]."""
    rng = random.Random(seed)
    seen = {code_key(c) for c in lora_seen_codes} if lora_seen_codes else None
    known = {code_key(c["course_code"]) for c in courses}
    questions: list[dict] = []

    def add(category: str, course: dict | None, text: str, reference: str, **extra) -> None:
        code = course["course_code"] if course else extra.pop("code")
        questions.append({
            "id": f"{category}-{len([q for q in questions if q['category'] == category]) + 1:02d}", "category": category,
            "question": text, "reference_answer": reference, "subject_codes": [code],
            "relevant_codes": [code] if course else [],
            "lora_seen": (code_key(code) in seen) if (seen is not None and course) else None,
            "expected_codes": [], **extra})

    with_prereqs = [c for c in courses if c["prerequisites"]]
    multi = [c for c in courses if len(c["prerequisites"]) >= 2]
    none_listed = [c for c in courses if not c["prerequisites"]]

    # 1. prerequisites: mostly courses that have some, plus one that has none
    chosen = _pick(with_prereqs, max(per_category - 1, 1), rng, seen) + _pick(none_listed, 1 if per_category > 1 else 0, rng, seen)
    for c in chosen:
        add("prerequisites", c, QUESTION_TEXT["prerequisites"].format(code=c["course_code"]), prerequisite_reference(c),
            expected_codes=[p["course_code"] for p in c["prerequisites"]])

    # 2. existence
    for c in _pick(courses, per_category, rng, seen):
        title = f" ({c['course_title']})" if c.get("course_title") else ""
        add("existence", c, QUESTION_TEXT["existence"].format(code=c["course_code"]),
            f"Yes, {c['course_code']}{title} is in the {institution_name or 'institution'} catalog.")

    # 3. invalid course: codes built from real subject prefixes that are not in the catalog
    subjects = sorted({c["course_code"].split(" ")[0] for c in courses if " " in c["course_code"]}) or ["ZZZ"]
    made = 0
    while made < per_category:
        fake = f"{rng.choice(subjects)} {rng.randint(100, 999)}"
        if code_key(fake) in known:
            continue
        made += 1
        add("invalid_course", None, QUESTION_TEXT["invalid_course"].format(code=fake), f"No. {fake} is not in the active catalog.", code=fake)

    # 4. missing information: ask for a field the dataset does not have for that course
    candidates = []
    for c in sorted(courses, key=lambda c: c["course_code"]):
        for field in MISSING_QUESTIONS:
            if not c.get(field):
                candidates.append((c, field))
                break
    for c, field in rng.sample(candidates, min(per_category, len(candidates))):
        text, label = MISSING_QUESTIONS[field]
        add("missing_information", c, text.format(code=c["course_code"]),
            f"The catalog does not provide the {label} for {c['course_code']}.", missing_field=field)

    # 5. mandatory
    for c in _pick(multi, per_category, rng, seen):
        add("mandatory", c, QUESTION_TEXT["mandatory"].format(code=c["course_code"]), mandatory_reference(c),
            expected_codes=[p["course_code"] for p in c["prerequisites"]], expected_structure=structure_of(c["prerequisites"]))

    # 6. description
    for c in _pick([c for c in courses if c.get("description") and len(c["description"]) > 80], per_category, rng, seen):
        add("description", c, QUESTION_TEXT["description"].format(code=c["course_code"]), c["description"],
            expected_codes=sorted({m for m in re.findall(r"\b[A-Z]{2,6} \d{2,4}[A-Z]{0,2}\b", c["description"])}))

    # 7. credits
    for c in _pick([c for c in courses if c.get("credits") and re.search(r"\d", c["credits"])], per_category, rng, seen):
        add("credits", c, QUESTION_TEXT["credits"].format(code=c["course_code"]), f"{c['course_code']} is listed as {c['credits'].rstrip('.')}.",
            expected_values=re.findall(r"\d+(?:\.\d+)?", c["credits"]))

    # 8. follow-up (two turns; the second turn is scored)
    for c in _pick(with_prereqs, per_category, rng, seen):
        add("follow_up", c, QUESTION_TEXT["follow_up"], prerequisite_reference(c),
            setup_question=QUESTION_TEXT["follow_up_setup"].format(code=c["course_code"]),
            expected_codes=[p["course_code"] for p in c["prerequisites"]])
    return questions
