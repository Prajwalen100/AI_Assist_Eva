#!/usr/bin/env python
"""Regenerate the table DDL in ``migrations/`` from the SQLAlchemy models.

The models are the single source of truth for the schema. Hand-maintaining
parallel DDL guarantees drift, so files 0002-0006 are generated from
``Base.metadata`` compiled against the PostgreSQL dialect, and only the files
that cannot be derived from the models - extensions (0001), row level security
(0007) and the opt-in demo seed (0008) - are written by hand.

Run after changing a model::

    python scripts/generate_migrations.py

then review the diff. This script never touches a database.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.schema import (  # noqa: E402
    AddConstraint, CreateIndex, CreateTable,
)

from app.db.models import ALL_TABLES, Base  # noqa: E402

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

#: Which generated file each table belongs to, in the brief's table order.
GROUPS: Dict[str, Dict[str, object]] = {
    "0002_tenancy_identity.sql": {
        "title": "Tenancy and identity",
        "description": (
            "Colleges are the tenant boundary. Every other table in the "
            "schema carries college_id and is constrained to it."
        ),
        "tables": ["colleges", "users", "departments", "subjects", "students"],
    },
    "0003_examinations.sql": {
        "title": "Examinations, questions and rubrics",
        "description": (
            "examination_documents and marking_rubrics are append-only: a "
            "re-upload or a rubric change adds a version, it never replaces "
            "one, so an evaluation can always be traced to the exact rubric "
            "text it was produced against."
        ),
        "tables": [
            "examinations", "examination_documents", "questions",
            "marking_rubrics",
        ],
    },
    "0004_answer_sheets.sql": {
        "title": "Answer sheets, pages, answers and evidence",
        "description": (
            "answer_pages.storage_key holds the untouched page render and "
            "preprocessed_storage_key a derivative at a separate key - the "
            "original is never overwritten. student_answers keeps raw OCR "
            "text and a teacher's correction side by side."
        ),
        "tables": [
            "answer_sheets", "answer_pages", "student_answers",
            "answer_evidence",
        ],
    },
    "0005_evaluation.sql": {
        "title": "Evaluations, scores, reviews and publication",
        "description": (
            "Evaluations are versioned (attempt, supersedes_id, is_current) "
            "rather than updated in place, so the full history of every mark "
            "survives. result_publications freezes a snapshot at publication."
        ),
        "tables": [
            "evaluations", "score_components", "evaluation_reviews",
            "review_actions", "result_publications",
        ],
    },
    "0006_ai_ops_audit.sql": {
        "title": "Background jobs, AI usage and audit trail",
        "description": (
            "ai_usage_logs records token counts and ESTIMATED cost per call, "
            "including failed calls. audit_logs has no updated_at: it is "
            "append-only by construction, and 0007 revokes UPDATE and DELETE."
        ),
        "tables": ["ai_jobs", "ai_usage_logs", "audit_logs"],
    },
}

HEADER = """-- ---------------------------------------------------------------------------
-- {filename} - {title}
--
-- {description}
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

BEGIN;
"""

FOOTER = """
INSERT INTO schema_migrations (version, description)
VALUES ('{version}', '{title}')
ON CONFLICT (version) DO NOTHING;

COMMIT;
"""


def _wrap(text: str, width: int = 74, indent: str = "-- ") -> str:
    import textwrap

    return "\n".join(
        textwrap.fill(text, width=width, initial_indent=indent,
                      subsequent_indent=indent)
        for _ in [0]
    )


def render_table(table, dialect) -> str:
    """DDL for one table: CREATE, then its indexes.

    ``IF NOT EXISTS`` makes re-running a migration harmless, and a UUID primary
    key gets a server-side default so plain SQL inserts (the demo seed, a
    support fix) do not have to supply one.
    """
    create = str(CreateTable(table).compile(dialect=dialect)).strip()
    create = create.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1)
    create = create.replace(
        "\tid UUID NOT NULL",
        "\tid UUID NOT NULL DEFAULT gen_random_uuid()",
    )
    # Collapse the trailing newline style SQLAlchemy emits.
    create = create.rstrip().rstrip(";") + ";"

    parts: List[str] = [create]
    for index in sorted(table.indexes, key=lambda i: i.name or ""):
        stmt = str(CreateIndex(index).compile(dialect=dialect)).strip()
        stmt = stmt.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
        stmt = stmt.replace(
            "CREATE UNIQUE INDEX ", "CREATE UNIQUE INDEX IF NOT EXISTS ", 1
        )
        parts.append(stmt.rstrip().rstrip(";") + ";")
    return "\n\n".join(parts)


def main() -> int:
    dialect = postgresql.dialect()
    tables = {t.name: t for t in Base.metadata.tables.values()}

    covered = {name for group in GROUPS.values() for name in group["tables"]}
    missing = [t for t in ALL_TABLES if t not in covered]
    if missing:
        print(f"ERROR: tables not assigned to a migration file: {missing}")
        return 1
    unknown = covered - set(tables)
    if unknown:
        print(f"ERROR: grouped tables that do not exist: {sorted(unknown)}")
        return 1

    # A foreign key must point at a table created in the same file or an
    # earlier one, or applying the migrations in order fails on a fresh
    # database. Checking it here means a model change cannot quietly produce
    # an unapplyable migration set.
    created_by_step: Dict[str, int] = {}
    for step, (filename, group) in enumerate(GROUPS.items()):
        for table_name in group["tables"]:
            created_by_step[table_name] = step
    ordering_errors: List[str] = []
    for step, (filename, group) in enumerate(GROUPS.items()):
        for table_name in group["tables"]:
            for fk in tables[table_name].foreign_keys:
                target = fk.column.table.name
                target_step = created_by_step.get(target)
                if target_step is None or target_step > step:
                    ordering_errors.append(
                        f"{filename}: {table_name} references {target}, "
                        f"which is created later"
                    )
    if ordering_errors:
        for line in sorted(set(ordering_errors)):
            print(f"ERROR: {line}")
        return 1

    MIGRATIONS_DIR.mkdir(parents=True, exist_ok=True)
    for filename, group in GROUPS.items():
        version = filename.split("_")[0]
        body = [
            HEADER.format(
                filename=filename,
                title=group["title"],
                description="\n-- ".join(
                    __import__("textwrap").wrap(str(group["description"]), 74)
                ),
            )
        ]
        for table_name in group["tables"]:
            body.append(f"\n-- {'-' * 72}\n-- {table_name}\n")
            body.append(render_table(tables[table_name], dialect))
            body.append("")
        body.append(
            FOOTER.format(
                version=version, title=str(group["title"]).replace("'", "''")
            )
        )
        path = MIGRATIONS_DIR / filename
        path.write_text("\n".join(body))
        print(f"wrote {path.relative_to(MIGRATIONS_DIR.parent)} "
              f"({len(group['tables'])} tables)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
