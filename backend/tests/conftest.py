"""Shared test fixtures.

The suite runs with no database server and no credentials (see
docs/00-AUDIT.md): SQLite stands in for PostgreSQL via the dialect-portable
column types, and Anthropic calls go through a fake client. Tests that need the
real thing are marked ``integration`` / ``live_api`` and deselected by default.
"""
from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

import pytest

# Configure the environment before any app module reads settings.
_STORAGE_ROOT = tempfile.mkdtemp(prefix="exam-storage-")
os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite+pysqlite:///:memory:",
        "STORAGE_PROVIDER": "local",
        "STORAGE_LOCAL_ROOT": _STORAGE_ROOT,
        "OCR_PROVIDER": "unconfigured",
        "CELERY_TASK_ALWAYS_EAGER": "true",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
        "LOG_LEVEL": "WARNING",
        # No provider credential, ever, in the default suite.
        #
        # Setting these to empty strings rather than popping them is
        # deliberate: popping only removes an inherited environment variable,
        # and pydantic-settings would still read a real key out of the
        # developer's .env file. An environment variable takes precedence
        # over .env, so an empty one is what actually guarantees the suite
        # cannot reach a vendor.
        #
        # This is not hygiene: without it, a developer with a key configured
        # runs the whole pipeline against the live API on every `make test`,
        # spends real money, and gets different results from CI.
        "DEEPSEEK_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "OCR_API_KEY": "",
    }
)

from app.core.config import get_settings, reset_settings_cache  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.enums import (  # noqa: E402
    ExamStatus, QuestionType, SheetStatus, UserRole,
)
from app.db.models import (  # noqa: E402
    AnswerSheet, Base, College, Department, Examination, MarkingRubric,
    Question, Student, Subject, User,
)
from app.db.session import get_engine, get_session_factory, reset_engine  # noqa: E402

reset_settings_cache()
configure_logging("WARNING")


@pytest.fixture(scope="session", autouse=True)
def _no_live_provider_in_the_default_suite():
    """Fail loudly rather than quietly billing someone.

    If this ever trips, something has re-introduced a credential into the
    test environment and the suite is about to make paid API calls. The live
    tests that are *meant* to do that live in tests/integration/ and are
    opt-in via their own environment variables.
    """
    from app.core.config import get_settings as _get

    settings = _get()
    assert not settings.ai_configured, (
        f"{settings.ai_api_key_var} is set in the test environment: the "
        "default suite would make real, billable API calls. See "
        "tests/conftest.py."
    )
    yield


@pytest.fixture(scope="session", autouse=True)
def _settings():
    reset_settings_cache()
    return get_settings()


@pytest.fixture()
def db(_settings) -> Iterator[Any]:
    """A fresh in-memory schema per test."""
    reset_engine()
    engine = get_engine()
    Base.metadata.create_all(engine)
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        Base.metadata.drop_all(engine)
        reset_engine()


@pytest.fixture()
def storage_root() -> str:
    return _STORAGE_ROOT


# ------------------------------------------------------------------ factories

def make_college(db, *, name="Shri Vikram College", code=None) -> College:
    college = College(
        name=name, code=code or f"C{uuid.uuid4().hex[:6].upper()}",
        city="Nagpur", state="Maharashtra",
    )
    db.add(college)
    db.flush()
    return college


def make_user(
    db, college, *, role=UserRole.TEACHER, email=None, can_publish=False,
) -> User:
    user = User(
        college_id=college.id if college else None,
        email=email or f"{role.value}-{uuid.uuid4().hex[:6]}@college.edu",
        password_hash=hash_password("Test-Pass-123"),
        full_name=f"Test {role.value}",
        role=role.value,
        can_publish_results=can_publish,
    )
    db.add(user)
    db.flush()
    return user


def make_department(db, college, *, name="Sociology", code="SOC") -> Department:
    dept = Department(college_id=college.id, name=name, code=code)
    db.add(dept)
    db.flush()
    return dept


def make_subject(
    db, college, dept, *, name="Principles of Sociology",
    code="SOC301", discipline="sociology", semester=3,
) -> Subject:
    subject = Subject(
        college_id=college.id, department_id=dept.id, name=name,
        name_hindi="समाजशास्त्र के सिद्धांत", code=code,
        discipline=discipline, semester=semester,
    )
    db.add(subject)
    db.flush()
    return subject


def make_student(db, college, dept, *, roll="SOC2026014", name="अंकिता शर्मा") -> Student:
    student = Student(
        college_id=college.id, department_id=dept.id, roll_number=roll,
        full_name="Ankita Sharma", full_name_hindi=name, semester=3,
    )
    db.add(student)
    db.flush()
    return student


def make_examination(
    db, college, dept, subject, creator, *, maximum_marks=20.0,
    status=ExamStatus.APPROVED,
) -> Examination:
    exam = Examination(
        college_id=college.id, department_id=dept.id, subject_id=subject.id,
        created_by=creator.id, title="Mid-Semester Examination",
        title_hindi="सत्र मध्य परीक्षा", semester=3, academic_year="2026-27",
        maximum_marks=maximum_marks, passing_marks=maximum_marks * 0.4,
        status=status.value,
    )
    db.add(exam)
    db.flush()
    return exam


def make_question(
    db, exam, *, number="1", marks=10.0, text="सामाजीकरण की परिभाषा दीजिए।",
    order=0, question_type=QuestionType.SHORT_ANSWER, optional=False,
    group=None, choose=None, concepts=None,
) -> Question:
    question = Question(
        college_id=exam.college_id, examination_id=exam.id,
        question_number=number, display_order=order,
        question_type=question_type.value,
        question_text=text, question_text_hindi=text,
        maximum_marks=marks, is_optional=optional,
        option_group=group, choose_count=choose,
        expected_concepts=concepts or [],
        is_teacher_verified=True,
    )
    db.add(question)
    db.flush()
    return question


def make_rubric(db, question, *, criteria=None, approved_by=None) -> MarkingRubric:
    import hashlib
    import json

    criteria = criteria or [
        {
            "criterion": "परिभाषा",
            "maximum_marks": question.maximum_marks / 2,
            "expected_points": ["सीखने की प्रक्रिया", "जीवनपर्यंत"],
            "keywords": ["समाजीकरण"],
        },
        {
            "criterion": "उदाहरण",
            "maximum_marks": question.maximum_marks / 2,
            "expected_points": ["परिवार", "विद्यालय"],
        },
    ]
    payload = json.dumps(criteria, sort_keys=True, ensure_ascii=False)
    rubric = MarkingRubric(
        college_id=question.college_id,
        examination_id=question.examination_id,
        question_id=question.id,
        version=1,
        is_current=True,
        total_marks=question.maximum_marks,
        criteria=criteria,
        evaluation_guidance="Accept English academic terminology.",
        approved_by=approved_by.id if approved_by else None,
        approved_at=datetime.now(timezone.utc) if approved_by else None,
        content_hash=hashlib.sha256(payload.encode()).hexdigest(),
    )
    db.add(rubric)
    db.flush()
    return rubric


@pytest.fixture()
def exam_setup(db):
    """A fully configured, approved examination with two 10-mark questions."""
    college = make_college(db)
    # Every account is a teacher now. This one keeps the fixture key
    # `admin` because many tests use it as "a second staff member".
    admin = make_user(db, college, role=UserRole.TEACHER, can_publish=True)
    teacher = make_user(db, college, role=UserRole.TEACHER, can_publish=True)
    dept = make_department(db, college)
    subject = make_subject(db, college, dept)
    student = make_student(db, college, dept)
    exam = make_examination(db, college, dept, subject, teacher)
    q1 = make_question(db, exam, number="1", marks=10.0, order=0)
    q2 = make_question(
        db, exam, number="2", marks=10.0, order=1,
        text="अभिप्रेरणा की परिभाषा दीजिए।",
    )
    r1 = make_rubric(db, q1, approved_by=teacher)
    r2 = make_rubric(db, q2, approved_by=teacher)
    db.commit()
    return {
        "college": college, "admin": admin, "teacher": teacher,
        "department": dept, "subject": subject, "student": student,
        "examination": exam, "questions": [q1, q2], "rubrics": [r1, r2],
    }


# ---------------------------------------------------------------- HTTP client

@pytest.fixture()
def client(db):
    """A TestClient wired to the same in-memory database as the ``db`` fixture.

    ``get_db`` is overridden rather than letting FastAPI open its own session,
    so a row created by a factory in the test body is visible to the request
    handler without a commit dance.
    """
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def auth_headers(user) -> Dict[str, str]:
    """A bearer header for ``user``, minted the way /auth/login mints one."""
    from app.core.security import create_access_token

    token = create_access_token(
        user_id=user.id,
        role=user.role,
        college_id=user.college_id,
        email=user.email,
    )
    return {"Authorization": f"Bearer {token}"}
