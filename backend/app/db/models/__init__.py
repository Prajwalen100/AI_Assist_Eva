"""All ORM models.

Importing this package registers every table on ``Base.metadata``.
The 21 tables required by Phase 9 are listed in ``ALL_TABLES`` and asserted by
the test suite, so a missing table fails the build rather than production.
"""
from app.db.base import Base
from app.db.models.answer_sheet import (
    AnswerEvidence, AnswerPage, AnswerSheet, StudentAnswer,
)
from app.db.models.evaluation import (
    Evaluation, EvaluationReview, ResultPublication, ReviewAction, ScoreComponent,
)
from app.db.models.examination import (
    Examination, ExaminationDocument, MarkingRubric, Question,
)
from app.db.models.operations import AIJob, AIUsageLog, AuditLog
from app.db.models.tenancy import College, Department, Student, Subject, User

#: The table set Phase 9 requires, in the order the brief lists them.
ALL_TABLES = (
    "colleges",
    "users",
    "departments",
    "students",
    "subjects",
    "examinations",
    "examination_documents",
    "questions",
    "marking_rubrics",
    "answer_sheets",
    "answer_pages",
    "student_answers",
    "answer_evidence",
    "evaluations",
    "score_components",
    "evaluation_reviews",
    "review_actions",
    "ai_jobs",
    "ai_usage_logs",
    "audit_logs",
    "result_publications",
)

#: Tables that are tenant-scoped and must carry ``college_id``.
TENANT_TABLES = tuple(
    t for t in ALL_TABLES if t not in ("colleges",)
)

__all__ = [
    "Base", "ALL_TABLES", "TENANT_TABLES",
    "College", "User", "Department", "Subject", "Student",
    "Examination", "ExaminationDocument", "Question", "MarkingRubric",
    "AnswerSheet", "AnswerPage", "StudentAnswer", "AnswerEvidence",
    "Evaluation", "ScoreComponent", "EvaluationReview", "ReviewAction",
    "ResultPublication", "AIJob", "AIUsageLog", "AuditLog",
]
