"""Builds the LoRA fine-tuning set from normalised course records.

Each example is a chat (system, user, assistant). The assistant turn contains a short
reasoning block followed by the answer, because the base model is a reasoning model and
always opens its turn with <think>.

The question wordings here are used for training only. The benchmark in
evaluation/benchmark_questions.json uses different wordings, and
tests/models/test_training_data.py checks that no benchmark question appears here.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

from models.prompts import HYBRID_SYSTEM, LORA_SYSTEM, grounded_user_message
from shared.preprocessing import CourseRecord, build_document_text, required_by_index
from shared.utilities import code_key

PREREQ_QUESTIONS = [
    "What do I need before taking {code}?",
    "Which courses are required before {code}?",
    "Does {code} have any prerequisites?",
    "What should I complete before enrolling in {code}?",
]
ABOUT_QUESTIONS = [
    "What is {code} about?",
    "Can you tell me about {code}?",
    "What does {code} cover?",
]
CREDIT_QUESTIONS = [
    "How many credits is {code}?",
    "How many credit hours is {code} worth?",
]
EXISTS_QUESTIONS = [
    "Is {code} in the catalog?",
    "Does {institution} have a course called {code}?",
    "Is there a course {code}?",
]
TITLE_QUESTIONS = [
    "What is the title of {code}?",
    "What is {code} called?",
]


@dataclass
class TrainingExample:
    system: str
    user: str
    thinking: str
    answer: str
    course_code: str
    kind: str

    def assistant_text(self) -> str:
        return f"<think>\n{self.thinking}\n</think>\n\n{self.answer}"


def _first_sentences(text: str, max_chars: int = 320) -> str:
    text = re.split(r"\s*(?:Prerequisites?|Credit is not given|Same as)\b", text)[0].strip() or text
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if out and len(out) + len(sentence) > max_chars:
            break
        out = (out + " " + sentence).strip()
    return out[:max_chars + 80]


def prerequisite_answer(rec: CourseRecord) -> str:
    items = rec.items("prerequisite")
    if not items:
        if rec.prerequisite_text:
            return f"The catalog lists this for {rec.course_code}: {rec.prerequisite_text}"
        return f"The catalog lists no prerequisites for {rec.course_code}."
    if all(i.relationship_type == "unspecified" for i in items):
        codes = ", ".join(i.course_code for i in items)
        return (f"The catalog lists these prerequisites for {rec.course_code}: {codes}. "
                "It does not say whether all are required or whether some are alternatives.")
    groups: dict[int, list[str]] = {}
    for i in items:
        groups.setdefault(i.group_id or 0, []).append(i.course_code)
    parts = [g[0] if len(g) == 1 else "one of " + " or ".join(g) for g in groups.values()]
    return f"{rec.course_code} requires " + ", and ".join(parts) + "."


def _name(rec: CourseRecord) -> str:
    return f"{rec.course_code} ({rec.course_title})" if rec.course_title else rec.course_code


def examples_for(rec: CourseRecord, institution: str, rng: random.Random) -> list[tuple[str, str, str, str]]:
    """(kind, question, thinking, answer) tuples for one course, using only what the record states."""
    code = rec.course_code
    out = [("prerequisites", rng.choice(PREREQ_QUESTIONS).format(code=code),
            f"The student asks about the prerequisites of {code}. I will give what the catalog lists.", prerequisite_answer(rec))]
    if rec.description:
        out.append(("description", rng.choice(ABOUT_QUESTIONS).format(code=code),
                    f"The student wants to know what {code} covers. I will summarise its catalog description.",
                    f"{_name(rec)}: {_first_sentences(rec.description)}"))
    if rec.credits:
        out.append(("credits", rng.choice(CREDIT_QUESTIONS).format(code=code),
                    f"The student asks about the credits for {code}.", f"{code} is listed as {rec.credits.rstrip('.')}."))
    if rec.course_title:
        out.append(("title", rng.choice(TITLE_QUESTIONS).format(code=code),
                    f"The student asks for the title of {code}.", f"{code} is {rec.course_title}."))
    extras = [x for x in (rec.course_title, rec.credits.rstrip(".") if rec.credits else None) if x]
    out.append(("exists", rng.choice(EXISTS_QUESTIONS).format(code=code, institution=institution),
                f"The student asks whether {code} exists. It is in the catalog.",
                f"Yes, {code} is in the {institution} catalog" + (f" ({', '.join(extras)})." if extras else ".")))
    return out


def build_examples(records: list[CourseRecord], train_codes: list[str], institution: str, seed: int = 7,
                   per_course: int = 3, grounded_fraction: float = 0.25, negatives: int = 24) -> list[TrainingExample]:
    rng = random.Random(seed)
    by_key = {r.code_key: r for r in records}
    index = required_by_index(records)
    lora_system = LORA_SYSTEM.format(institution=institution)
    hybrid_system = HYBRID_SYSTEM.format(institution=institution)
    examples: list[TrainingExample] = []
    for code in train_codes:
        rec = by_key[code_key(code)]
        candidates = examples_for(rec, institution, rng)
        # Always keep the prerequisite question; fill the rest from the other kinds.
        chosen = [candidates[0]] + rng.sample(candidates[1:], k=min(per_course - 1, len(candidates) - 1))
        for kind, question, thinking, answer in chosen:
            if rng.random() < grounded_fraction:
                record_text = build_document_text(rec, index.get(rec.code_key, []))
                user = grounded_user_message(question, [record_text], [], None)
                examples.append(TrainingExample(hybrid_system, user, thinking.replace("I will", "The record shows it; I will"),
                                                answer, rec.course_code, f"{kind}_grounded"))
            else:
                examples.append(TrainingExample(lora_system, question, thinking, answer, rec.course_code, kind))

    # Courses that do not exist: the model should say so rather than invent an entry.
    subjects = sorted({subject_prefix(r.course_code) for r in records}) or ["XYZ"]
    made = 0
    while made < negatives:
        code = f"{rng.choice(subjects)} {rng.randint(100, 999)}"
        if code_key(code) in by_key:
            continue
        made += 1
        question = rng.choice(EXISTS_QUESTIONS + PREREQ_QUESTIONS).format(code=code, institution=institution)
        examples.append(TrainingExample(lora_system, question, f"The student asks about {code}. I do not know a course with that code.",
                                        f"I do not have a course {code} in the {institution} catalog.", code, "not_in_catalog"))
    rng.shuffle(examples)
    return examples


def subject_prefix(code: str) -> str:
    """'CS 225' -> 'CS'; also 'E E 235' -> 'E E', 'B BIO 180' -> 'B BIO' and 'LTU-ENG101' -> 'LTU-ENG'."""
    from shared.preprocessing import code_prefix

    return code_prefix(code) or (code.rsplit(" ", 1)[0] if " " in code else code)


def select_training_courses(records: list[CourseRecord], max_courses: int, subjects: list[str] | None, seed: int = 7) -> list[str]:
    """Deterministic choice of which courses the adapter is trained on."""
    pool = records
    if subjects:
        wanted = {s.strip().upper() for s in subjects}
        pool = [r for r in records if subject_prefix(r.course_code) in wanted]
    codes = sorted(r.course_code for r in pool)
    random.Random(seed).shuffle(codes)
    return sorted(codes[:max_courses])


def split_train_validation(examples: list[TrainingExample], validation_fraction: float = 0.1, seed: int = 7):
    order = list(range(len(examples)))
    random.Random(seed).shuffle(order)
    n_val = max(1, int(len(examples) * validation_fraction))
    val = {i for i in order[:n_val]}
    return [e for i, e in enumerate(examples) if i not in val], [e for i, e in enumerate(examples) if i in val]
