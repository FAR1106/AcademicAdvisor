"""Answer cleaning, reasoning suppression, automated metrics, training/benchmark separation."""
from __future__ import annotations

from evaluation import metrics
from evaluation.build_benchmark import QUESTION_TEXT, generate_questions
from models.lora.dataset_builder import (ABOUT_QUESTIONS, CREDIT_QUESTIONS, EXISTS_QUESTIONS, PREREQ_QUESTIONS, TITLE_QUESTIONS,
                                         build_examples)
from shared.preprocessing import CourseRecord, RequisiteItem
from shared.response_processing import ThinkFilter, check_answer, clean_answer, ungrounded_codes


def run_filter(chunks):
    f = ThinkFilter()
    return "".join(f.feed(c) for c in chunks) + f.flush()


def test_think_blocks_never_reach_output_even_when_split():
    chunks = ["<th", "ink>secret plan", " more</thi", "nk>\n\nCS 225 requires CS 125."]
    assert run_filter(chunks) == "CS 225 requires CS 125."


def test_stray_closing_tag_drops_preceding_reasoning():
    # Streaming cannot retract text already sent, so the final answer is cleaned from the raw stream
    # (models/common.py) and replaces the streamed text when generation finishes.
    raw = ["Okay, the user asks", "...</think>", "Answer."]
    assert clean_answer("".join(raw)) == "Answer."
    assert run_filter(raw).endswith("Answer.")


def test_unterminated_reasoning_yields_nothing():
    assert run_filter(["<think>still thinking"]) == ""
    assert clean_answer("<think>abc") == ""


def test_clean_answer_removes_labels_and_continuations():
    assert clean_answer("Answer: Yes, it is offered.\n\nQuestion: what else?") == "Yes, it is offered."


def test_empty_and_truncated_answers_are_errors():
    assert check_answer("", "length")[0] is False
    assert check_answer("", "stop")[0] is False
    ok, _, warnings = check_answer("Partial", "length")
    assert ok and warnings


def test_ungrounded_codes():
    assert ungrounded_codes("Take CS 125 and CS 999 first.", {"CS125"}) == ["CS 999"]


def q(category, **kw):
    base = {"category": category, "question": "?", "reference_answer": "", "subject_codes": ["CS 225"], "expected_codes": []}
    return {**base, **kw}


def test_prerequisite_scoring_and_hallucination():
    qq = q("prerequisites", expected_codes=["CS 125", "MATH 213"])
    good = metrics.score_answer(qq, "CS 225 requires CS 125 and MATH 213.")
    assert good["correctness"] == 1.0 and not good["hallucination"]
    bad = metrics.score_answer(qq, "You need CS 125 and STAT 400.")
    assert 0 < bad["correctness"] < 1 and bad["hallucination"]


def test_invalid_course_scoring():
    qq = q("invalid_course", subject_codes=["CS 999"])
    assert metrics.score_answer(qq, "CS 999 is not in the catalog.")["correctness"] == 1.0
    made_up = metrics.score_answer(qq, "CS 999 covers advanced topics in machine learning.")
    assert made_up["correctness"] == 0.0 and made_up["hallucination"]


def test_mandatory_unspecified_scoring():
    qq = q("mandatory", expected_codes=["CS 125", "MATH 213"], expected_structure="unspecified")
    assert metrics.score_answer(qq, "The catalog does not say whether all of them are required.")["correctness"] == 1.0
    wrong = metrics.score_answer(qq, "Yes, all of them are required.")
    assert wrong["correctness"] == 0.0 and wrong["hallucination"]


def test_summary_marks_unrun_architectures_pending():
    s = metrics.summarise([], ["prompt_only", "rag"])
    assert s == {"prompt_only": {"status": "PENDING"}, "rag": {"status": "PENDING"}}


def _records():
    recs = []
    for n in range(100, 140):
        prereq = [RequisiteItem(kind="prerequisite", course_code=f"CS {n - 1}", code_key=f"CS{n - 1}", relationship_type="required", group_id=1)] if n > 100 else []
        recs.append(CourseRecord(course_code=f"CS {n}", code_key=f"CS{n}", course_title=f"Course {n}", description="A course about things. " * 6,
                                 credits="3 hours.", requisites=prereq, source_record=f"row {n}"))
    return recs


def test_training_data_never_contains_benchmark_question_wordings():
    recs = _records()
    examples = build_examples(recs, [r.course_code for r in recs], "Test U")
    training_users = {e.user.split("Question: ")[-1] for e in examples}
    courses = [{"course_code": r.course_code, "course_title": r.course_title, "description": r.description, "credits": r.credits,
                "department": None, "academic_period": None,
                "prerequisites": [{"course_code": i.course_code, "relationship_type": i.relationship_type, "group_id": i.group_id} for i in r.requisites]}
               for r in recs]
    bench = generate_questions(courses, per_category=3, institution_name="Test U")
    assert bench and all(b["question"] not in training_users for b in bench)
    train_templates = set(PREREQ_QUESTIONS + ABOUT_QUESTIONS + CREDIT_QUESTIONS + EXISTS_QUESTIONS + TITLE_QUESTIONS)
    assert not train_templates & set(QUESTION_TEXT.values())


def test_scorer_accepts_plural_and_adverb_phrasings():
    from evaluation.metrics import score_answer
    q = {"category": "missing_information", "subject_codes": ["SOC 589"], "expected_codes": []}
    assert score_answer(q, "The catalog records do not provide the department for SOC 589.")["correctness"] == 1.0
    q = {"category": "mandatory", "expected_structure": "unspecified", "subject_codes": ["CFRM 415"], "expected_codes": ["CFRM 405", "CFRM 410"]}
    out = score_answer(q, "The catalog records do not explicitly state whether all prerequisites for CFRM 415 (CFRM 405 and CFRM 410) "
                          "are mandatory or if alternatives exist.")
    assert out["correctness"] == 1.0 and not out["hallucination"]


def test_scorer_reads_spaced_prefix_as_the_full_code():
    from evaluation.metrics import score_answer
    q = {"category": "follow_up", "subject_codes": ["T BIOL 350"], "expected_codes": ["TBIOMD 350", "TMATH 110"]}
    out = score_answer(q, "**T BIOL 350** requires TBIOMD 350 and TMATH 110.")
    assert out["correctness"] == 1.0 and not out["hallucination"]
    # An invented course is still flagged.
    out = score_answer(q, "T BIOL 350 requires TBIOMD 350, TMATH 110 and CHEM 141.")
    assert out["hallucination"] and out["detail"]["unsupported_codes"] == ["CHEM141"]


def test_scorer_credit_value_at_end_of_sentence():
    from evaluation.metrics import score_answer
    q = {"category": "credits", "subject_codes": ["ENGL 314"], "expected_codes": [], "expected_values": ["5"]}
    assert score_answer(q, "ENGL 314 carries 5.")["correctness"] == 1.0
    assert score_answer(q, "ENGL 314 carries 5.5 credits.")["correctness"] == 0.0


def test_scorer_no_field_listed_counts_as_not_provided():
    from evaluation.metrics import score_answer
    q = {"category": "missing_information", "subject_codes": ["TCES 430"], "expected_codes": []}
    assert score_answer(q, "TCES 430 is in the University of Washington catalog with no department listed.")["correctness"] == 1.0
