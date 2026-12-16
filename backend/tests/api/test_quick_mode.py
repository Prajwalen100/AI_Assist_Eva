"""Simple mode: upload, mark, amend, approve.

Simple mode marks without a teacher-authored rubric, so the model has more
room to be wrong and fewer things check it. These tests cover what stands in
for the rubric: the schema, the clamp against the question's real maximum,
and the fact that nothing is final until a human presses Approve.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlalchemy import select

from app.db.enums import EvaluationSource, SheetStatus
from app.db.models import AnswerSheet, Evaluation, Question
from tests.conftest import auth_headers
from tests.fixtures.fake_ai import FakeAIProvider


def _png(width: int = 600, height: int = 800) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _extraction(questions, answers):
    return {
        "questions": questions,
        "answers": answers,
        "notes": "",
    }


def _grade(number, awarded, maximum, verdict="partial", **extra):
    payload = {
        "question_number": number,
        "verdict": verdict,
        "awarded_marks": awarded,
        "maximum_marks": maximum,
        "points": [
            {"point": "Definition given", "credited": True,
             "evidence": "समाजीकरण वह प्रक्रिया है"},
        ],
        "missing": ["An example"],
        "feedback_hindi": "परिभाषा सही है।",
        "feedback_english": "Definition is correct.",
        "confidence": 0.86,
        "needs_teacher_review": False,
        "review_reason": "",
    }
    payload.update(extra)
    return payload


@pytest.fixture()
def quick_client(client, exam_setup, monkeypatch):
    """A client whose provider returns scripted extraction and grades."""
    provider = FakeAIProvider({})

    def responses(questions, answers, grades):
        provider.responses["quick_extract"] = _extraction(questions, answers)
        grade_iter = iter(grades)
        provider.responses["quick_grade"] = lambda _call: next(grade_iter)

    import app.services.quick.runner as runner

    monkeypatch.setattr(runner, "get_ai_client", lambda: provider)
    return client, provider, responses


def _start(client, user, *, combined=True, extra=None):
    files = {"answer_sheet": ("script.png", _png(), "image/png")}
    if not combined:
        files["question_paper"] = ("paper.png", _png(), "image/png")
    data = {"combined": "true" if combined else "false", "title": "Test"}
    data.update(extra or {})
    return client.post(
        "/api/v1/quick/start",
        headers=auth_headers(user),
        files=files,
        data=data,
    )


def _upload(client, user, *, combined=True, extra=None):
    """Start a run and drive it to completion, as the UI does.

    Returns the final result, so the tests read the same way they did when
    this was one call.
    """
    started = _start(client, user, combined=combined, extra=extra)
    if started.status_code != 200:
        return started
    exam_id = started.json()["examination_id"]

    for _ in range(100):                       # a guard against a stuck loop
        step = client.post(
            f"/api/v1/quick/runs/{exam_id}/step", headers=auth_headers(user)
        )
        if step.status_code != 200:
            return step
        if step.json()["done"]:
            break
    else:
        raise AssertionError("run did not finish")

    return client.get(
        f"/api/v1/quick/runs/{exam_id}", headers=auth_headers(user)
    )


def test_one_combined_file_produces_marks(quick_client, exam_setup):
    """The headline case: questions and answers in a single upload."""
    client, _provider, responses = quick_client
    responses(
        questions=[
            {"number": "1", "text": "समाजीकरण की परिभाषा दीजिए।",
             "maximum_marks": 10, "confidence": 0.9},
            {"number": "2", "text": "संदर्भ समूह क्या है?",
             "maximum_marks": 5, "confidence": 0.9},
        ],
        answers=[
            {"question_number": "1", "text": "समाजीकरण वह प्रक्रिया है…",
             "confidence": 0.88, "is_illegible": False},
            {"question_number": "2", "text": "संदर्भ समूह वह समूह है…",
             "confidence": 0.9, "is_illegible": False},
        ],
        grades=[
            _grade("1", 8.0, 10.0, verdict="partial"),
            _grade("2", 5.0, 5.0, verdict="correct"),
        ],
    )

    response = _upload(client, exam_setup["teacher"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_awarded"] == 13.0
    assert body["total_maximum"] == 15.0
    assert body["approved"] is False, "nothing is final before a human says so"
    assert [q["verdict"] for q in body["questions"]] == ["partial", "correct"]
    assert body["questions"][0]["points"][0]["evidence"], (
        "a credited point must carry the span it was credited for"
    )


def test_separate_question_paper_and_script(quick_client, exam_setup):
    client, provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Define socialisation.",
                    "maximum_marks": 10, "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "An answer.",
                  "confidence": 0.9, "is_illegible": False}],
        grades=[_grade("1", 7.0, 10.0)],
    )

    response = _upload(client, exam_setup["teacher"], combined=False)

    assert response.status_code == 200, response.text
    # Two documents means two extraction calls: one for each file.
    assert len(provider.calls_for("quick_extract")) == 2


def test_a_mark_above_the_question_maximum_is_capped(quick_client, exam_setup):
    """The clamp that stands in for a rubric.

    Pydantic checks the response is internally consistent; it cannot know
    what the question is actually worth. A model that returns 99/10 must not
    put 99 on a student's script.
    """
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        # Internally consistent, but claims the question is worth 100.
        grades=[_grade("1", 100.0, 100.0, verdict="correct")],
    )

    body = _upload(client, exam_setup["teacher"]).json()

    assert body["questions"][0]["awarded_marks"] == 10.0
    assert body["total_awarded"] == 10.0
    assert any("capped" in w for w in body["warnings"]), (
        "the teacher must be told the model's number was overridden"
    )


def test_an_unanswered_question_is_flagged_not_silently_zeroed(
    quick_client, exam_setup
):
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[],
        grades=[],
    )

    body = _upload(client, exam_setup["teacher"]).json()

    question = body["questions"][0]
    assert question["awarded_marks"] == 0
    assert question["verdict"] == "unanswered"
    assert question["needs_teacher_review"] is True, (
        "a missing answer is a question for a teacher, not a confirmed zero"
    )


def test_an_answer_with_no_question_number_is_reported_not_guessed(
    quick_client, exam_setup
):
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": None, "text": "Orphan answer",
                  "confidence": 0.5, "is_illegible": False}],
        grades=[],
    )

    body = _upload(client, exam_setup["teacher"]).json()

    assert any("no question number" in w for w in body["warnings"])
    assert body["questions"][0]["verdict"] == "unanswered"


def test_amending_a_mark_supersedes_rather_than_overwrites(
    quick_client, db, exam_setup
):
    """The teacher's number wins, and the model's is still on record."""
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        grades=[_grade("1", 4.0, 10.0)],
    )
    body = _upload(client, exam_setup["teacher"]).json()
    answer_id = body["questions"][0]["answer_id"]

    amended = client.patch(
        f"/api/v1/quick/answers/{answer_id}/mark",
        headers=auth_headers(exam_setup["teacher"]),
        json={"awarded_marks": 9.0, "feedback": "Fuller than it first reads."},
    )

    assert amended.status_code == 200, amended.text
    assert amended.json()["questions"][0]["awarded_marks"] == 9.0
    assert amended.json()["questions"][0]["amended_by_teacher"] is True

    rows = db.scalars(select(Evaluation).order_by(Evaluation.attempt)).all()
    assert len(rows) == 2, "the amendment must add a row, not edit one"
    assert rows[0].awarded_marks == 4.0, "the model's proposal stays on record"
    assert rows[0].is_current is False
    assert rows[1].source == EvaluationSource.TEACHER_OVERRIDE.value


def test_a_mark_above_the_maximum_is_refused_on_amendment(
    quick_client, exam_setup
):
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        grades=[_grade("1", 4.0, 10.0)],
    )
    answer_id = _upload(client, exam_setup["teacher"]).json()[
        "questions"][0]["answer_id"]

    response = client.patch(
        f"/api/v1/quick/answers/{answer_id}/mark",
        headers=auth_headers(exam_setup["teacher"]),
        json={"awarded_marks": 11.0},
    )

    assert response.status_code == 422
    assert "between 0 and 10" in response.json()["error"]["message"]


def test_approve_finalises_and_then_locks(quick_client, db, exam_setup):
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        grades=[_grade("1", 7.0, 10.0)],
    )
    body = _upload(client, exam_setup["teacher"]).json()
    exam_id = body["examination_id"]
    answer_id = body["questions"][0]["answer_id"]

    approved = client.post(
        f"/api/v1/quick/runs/{exam_id}/approve",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved"] is True

    sheet = db.scalars(select(AnswerSheet)).first()
    assert sheet.status == SheetStatus.APPROVED.value
    assert sheet.approved_by == exam_setup["teacher"].id

    # Approved marks are the record. Changing one now needs a deliberate
    # re-open, not a quiet edit.
    locked = client.patch(
        f"/api/v1/quick/answers/{answer_id}/mark",
        headers=auth_headers(exam_setup["teacher"]),
        json={"awarded_marks": 2.0},
    )
    assert locked.status_code == 409


def test_runs_list_shows_what_has_been_marked(quick_client, exam_setup):
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        grades=[_grade("1", 6.0, 10.0)],
    )
    _upload(client, exam_setup["teacher"], extra={"title": "History paper"})

    listing = client.get(
        "/api/v1/quick/runs", headers=auth_headers(exam_setup["teacher"])
    ).json()

    assert listing["total"] >= 1
    mine = [r for r in listing["items"] if r["title"] == "History paper"]
    assert mine and mine[0]["total_awarded"] == 6.0
    assert mine[0]["approved"] is False


def test_a_paper_with_no_readable_questions_is_refused(quick_client, exam_setup):
    """Better to say "I could not read it" than to mark against nothing."""
    client, _provider, responses = quick_client
    responses(questions=[], answers=[], grades=[])

    response = _upload(client, exam_setup["teacher"])

    assert response.status_code == 422
    assert "No questions could be read" in response.json()["error"]["message"]


def test_a_rejected_file_type_never_reaches_the_model(quick_client, exam_setup):
    client, provider, responses = quick_client
    responses(questions=[], answers=[], grades=[])

    response = client.post(
        "/api/v1/quick/start",
        headers=auth_headers(exam_setup["teacher"]),
        files={"answer_sheet": ("notes.txt", b"not a scan", "text/plain")},
        data={"combined": "true"},
    )

    assert response.status_code == 422
    assert provider.calls == [], "a bad upload must not spend a request"


# ------------------------------------------------------------ long documents

def test_a_long_document_is_read_in_batches(quick_client, exam_setup, monkeypatch):
    """Transcription output grows with the input.

    A whole answer book in one call overruns the output ceiling and comes
    back truncated - which is how a long script gets marked on its first few
    pages only. Batching keeps each response small.
    """
    import app.services.quick.runner as runner

    client, provider, _responses = quick_client
    # Six pages, three per call -> two extraction calls.
    monkeypatch.setattr(runner, "_page_count", lambda *_a, **_k: 6)
    monkeypatch.setattr(
        runner, "_render_range",
        lambda _key, offset, count, _s: [b"p"] * min(count, 6 - offset),
    )

    batches = []

    def extraction(call):
        batches.append(call)
        index = len(batches)
        return {
            "questions": [
                {"number": str(index), "text": f"Question {index}",
                 "maximum_marks": 10, "confidence": 0.9}
            ],
            "answers": [
                {"question_number": str(index), "text": f"Answer {index}",
                 "confidence": 0.9, "is_illegible": False}
            ],
            "notes": "",
        }

    provider.responses["quick_extract"] = extraction
    provider.responses["quick_grade"] = lambda _c: _grade("1", 5.0, 10.0)

    body = _upload(client, exam_setup["teacher"]).json()

    assert len(batches) == 2, "six pages at three per call is two calls"
    assert len(body["questions"]) == 2, "both batches' questions must survive"
    # Each call must ask for more room than the per-answer default.
    for call in provider.calls_for("quick_extract"):
        assert call["max_tokens"] and call["max_tokens"] > 16000


def test_an_answer_spanning_a_page_break_is_joined_not_replaced(
    quick_client, exam_setup, monkeypatch
):
    """The half-answer bug.

    When one answer runs across a batch boundary it arrives twice under the
    same number. Taking the later fragment alone would drop the first half
    and cost the student marks for words they actually wrote.
    """
    import app.services.quick.runner as runner

    client, provider, _responses = quick_client
    monkeypatch.setattr(runner, "_page_count", lambda *_a, **_k: 6)
    monkeypatch.setattr(
        runner, "_render_range",
        lambda _key, offset, count, _s: [b"p"] * min(count, 6 - offset),
    )

    fragments = iter(
        [
            {
                "questions": [{"number": "1", "text": "Define socialisation.",
                               "maximum_marks": 10, "confidence": 0.9}],
                "answers": [{"question_number": "1",
                             "text": "समाजीकरण वह प्रक्रिया है",
                             "confidence": 0.9, "is_illegible": False}],
                "notes": "",
            },
            {
                # Same question repeated on the continuation page, and the
                # rest of the answer.
                "questions": [{"number": "1", "text": "Define socialisation.",
                               "maximum_marks": 10, "confidence": 0.9}],
                "answers": [{"question_number": "1",
                             "text": "जिसके द्वारा व्यक्ति सीखता है।",
                             "confidence": 0.6, "is_illegible": False}],
                "notes": "",
            },
        ]
    )
    provider.responses["quick_extract"] = lambda _c: next(fragments)
    provider.responses["quick_grade"] = lambda _c: _grade("1", 8.0, 10.0)

    body = _upload(client, exam_setup["teacher"]).json()

    assert len(body["questions"]) == 1, "the repeated question is one question"
    text = body["questions"][0]["answer_text"]
    assert "समाजीकरण वह प्रक्रिया है" in text, "the first half must survive"
    assert "जिसके द्वारा व्यक्ति सीखता है।" in text, "so must the second"


def test_a_document_longer_than_the_limit_is_refused_not_truncated(
    quick_client, exam_setup, monkeypatch
):
    """Silently dropping pages would mark a script on part of itself."""
    import fitz

    import app.services.quick.runner as runner

    client, provider, _responses = quick_client
    monkeypatch.setattr(runner, "MAX_PAGES", 2)

    pdf = fitz.open()
    for _ in range(5):
        pdf.new_page()
    data = pdf.tobytes()
    pdf.close()

    response = client.post(
        "/api/v1/quick/start",
        headers=auth_headers(exam_setup["teacher"]),
        files={"answer_sheet": ("long.pdf", data, "application/pdf")},
        data={"combined": "true"},
    )

    assert response.status_code == 422
    message = response.json()["error"]["message"]
    assert "5 pages" in message and "Split it" in message
    assert provider.calls == [], "a refused document must not be sent"


# -------------------------------------------------------------- progress

def test_progress_advances_and_finishes(quick_client, exam_setup, monkeypatch):
    """What the progress bar is reading.

    Each step reports completed/total/percent and a label. The totals must
    grow when the questions become known - the bar covers reading AND
    marking, so it cannot be computed up front.
    """
    import app.services.quick.runner as runner

    client, provider, _responses = quick_client
    monkeypatch.setattr(runner, "_page_count", lambda *_a, **_k: 3)
    monkeypatch.setattr(
        runner, "_render_range",
        lambda _key, offset, count, _s: [b"p"] * min(count, 3 - offset),
    )
    provider.responses["quick_extract"] = lambda _c: {
        "questions": [
            {"number": "1", "text": "Q1", "maximum_marks": 10, "confidence": 0.9},
            {"number": "2", "text": "Q2", "maximum_marks": 10, "confidence": 0.9},
        ],
        "answers": [
            {"question_number": "1", "text": "A1", "confidence": 0.9,
             "is_illegible": False},
            {"question_number": "2", "text": "A2", "confidence": 0.9,
             "is_illegible": False},
        ],
        "notes": "",
    }
    provider.responses["quick_grade"] = lambda _c: _grade("1", 5.0, 10.0)

    started = _start(client, exam_setup["teacher"]).json()
    assert started["percent"] == 0
    assert started["done"] is False
    exam_id = started["examination_id"]

    steps = []
    for _ in range(20):
        step = client.post(
            f"/api/v1/quick/runs/{exam_id}/step",
            headers=auth_headers(exam_setup["teacher"]),
        ).json()
        steps.append(step)
        if step["done"]:
            break

    # One extraction batch (3 pages) + two questions = three units.
    assert steps[-1]["done"] is True
    assert steps[-1]["percent"] == 100
    assert steps[-1]["completed"] == steps[-1]["total"] == 3
    assert all(s["label"] for s in steps), "every step names what it did"
    # Never goes backwards - a bar that retreats reads as a failure.
    percents = [s["percent"] for s in steps]
    assert percents == sorted(percents)


def test_stepping_a_finished_run_is_harmless(quick_client, exam_setup):
    """The UI may poll once more as it settles; that must not re-mark."""
    client, _provider, responses = quick_client
    responses(
        questions=[{"number": "1", "text": "Q", "maximum_marks": 10,
                    "confidence": 0.9}],
        answers=[{"question_number": "1", "text": "A", "confidence": 0.9,
                  "is_illegible": False}],
        grades=[_grade("1", 7.0, 10.0)],
    )
    body = _upload(client, exam_setup["teacher"]).json()
    exam_id = body["examination_id"]

    again = client.post(
        f"/api/v1/quick/runs/{exam_id}/step",
        headers=auth_headers(exam_setup["teacher"]),
    )

    assert again.status_code == 200
    assert again.json()["done"] is True
    # And the marks are untouched.
    after = client.get(
        f"/api/v1/quick/runs/{exam_id}", headers=auth_headers(exam_setup["teacher"])
    ).json()
    assert after["total_awarded"] == body["total_awarded"]


# ------------------------------------------------------------- bilingual

@pytest.mark.parametrize(
    "answer_text,expected",
    [
        ("Socialisation is a lifelong process of learning.", "english"),
        ("समाजीकरण वह प्रक्रिया है जिसके द्वारा व्यक्ति सीखता है।", "hindi"),
        # A Hindi answer carrying an English term is still a Hindi answer.
        ("अभिप्रेरणा (motivation) वह आंतरिक शक्ति है।", "hindi"),
    ],
)
def test_feedback_comes_back_in_the_language_the_student_wrote_in(
    quick_client, exam_setup, answer_text, expected
):
    """Telling someone who answered in English why they lost marks, in
    Hindi, is a worse answer than none. The script decides, not a default.
    """
    client, provider, _responses = quick_client
    provider.responses["quick_extract"] = {
        "questions": [{"number": "1", "text": "Define socialisation.",
                       "maximum_marks": 10, "confidence": 0.9}],
        "answers": [{"question_number": "1", "text": answer_text,
                     "confidence": 0.9, "is_illegible": False}],
        "notes": "",
    }
    provider.responses["quick_grade"] = lambda _c: _grade(
        "1", 8.0, 10.0,
        feedback_hindi="परिभाषा सही है।",
        feedback_english="The definition is correct.",
    )

    body = _upload(client, exam_setup["teacher"]).json()
    question = body["questions"][0]

    if expected == "hindi":
        assert question["feedback"] == "परिभाषा सही है।"
    else:
        assert question["feedback"] == "The definition is correct."
    # Both are kept either way, so a teacher can read the other if they want.
    assert question["feedback_hindi"] and question["feedback_english"]


@pytest.mark.parametrize(
    "raw,expected",
    [("Q1", "1"), ("Question 2.", "2"), ("प्रश्न 3", "3"),
     ("Q.5", "5"), ("1(a)", "1(a)"), ("4", "4")],
)
def test_question_numbers_lose_their_prefix(raw, expected):
    """The UI renders "Q" itself, so "Q1" from the model shows as "QQ1"."""
    from app.schemas.quick import ExtractedQuestion

    assert ExtractedQuestion(number=raw, text="x").number == expected


def test_a_prefixed_answer_still_pairs_with_its_question(
    quick_client, exam_setup
):
    """Both sides must normalise identically.

    If the question became "1" and its answer stayed "Q1", the answer would
    be orphaned and the question marked unanswered - a zero for work the
    student actually did.
    """
    client, provider, _responses = quick_client
    provider.responses["quick_extract"] = {
        "questions": [{"number": "Q1", "text": "Define it.",
                       "maximum_marks": 10, "confidence": 0.9}],
        "answers": [{"question_number": "Q1", "text": "An answer.",
                     "confidence": 0.9, "is_illegible": False}],
        "notes": "",
    }
    provider.responses["quick_grade"] = lambda _c: _grade("1", 7.0, 10.0)

    body = _upload(client, exam_setup["teacher"]).json()

    assert body["questions"][0]["question_number"] == "1"
    assert body["questions"][0]["verdict"] != "unanswered"
    assert body["questions"][0]["awarded_marks"] == 7.0
