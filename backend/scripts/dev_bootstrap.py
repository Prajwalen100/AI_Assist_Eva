#!/usr/bin/env python
"""Create the schema and seed a demo college for LOCAL DEVELOPMENT.

Why this exists alongside migrations/: the SQL migrations target PostgreSQL
(JSONB, row level security, triggers, partial unique indexes), so they cannot
be applied to the SQLite file a developer gets by default. This script builds
the same schema through the ORM's portable column types and seeds the accounts
needed to click through the workflow.

It is NOT a substitute for the migrations. On PostgreSQL use
``scripts/migrate.py``; this is for a laptop with no database server.

Refuses to run with APP_ENV=production, and refuses to seed over an existing
college, so it cannot quietly overwrite real data.

    python scripts/dev_bootstrap.py            # create schema + seed
    python scripts/dev_bootstrap.py --schema-only
    python scripts/dev_bootstrap.py --reset    # drop everything first
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.enums import UserRole  # noqa: E402
from app.db.models import (  # noqa: E402
    Base, College, Department, Student, Subject, User,
)
from app.db.session import get_engine, get_session_factory  # noqa: E402

DEMO_PASSWORD = "ChangeMe-Demo-123"

# Every account is a teacher. The only thing that differs between them is
# `can_publish_results`, which is the one capability a college can withhold
# from an individual without inventing a second role for it - so the seed
# includes one of each, to make that distinction visible in the UI.
# One account. There is one kind of user, so the demo offers one way in.
USERS = [
    ("teacher@demo-college.example", "Dr. Sunita Pawar",
     UserRole.TEACHER, True, True),
]

STUDENTS = [
    ("SOC2026001", "Ankita Sharma", "अंकिता शर्मा", "SOC"),
    ("SOC2026002", "Rahul Verma", "राहुल वर्मा", "SOC"),
    ("SOC2026003", "Priya Nair", "प्रिया नायर", "SOC"),
    ("PSY2026001", "Imran Shaikh", "इमरान शेख", "PSY"),
    ("PSY2026002", "Sneha Joshi", "स्नेहा जोशी", "PSY"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema-only", action="store_true")
    parser.add_argument("--reset", action="store_true",
                        help="DROP every table first (development only)")
    args = parser.parse_args()

    settings = get_settings()
    if settings.is_production:
        print("ERROR: refusing to run with APP_ENV=production. "
              "Use scripts/migrate.py.")
        return 2

    engine = get_engine()
    print(f"database: {settings.DATABASE_URL}")

    if args.reset:
        print("dropping all tables ...")
        Base.metadata.drop_all(engine)

    Base.metadata.create_all(engine)
    print(f"schema ready: {len(Base.metadata.tables)} tables")

    if args.schema_only:
        return 0

    db = get_session_factory()()
    try:
        existing = db.scalars(select(College)).all()
        if existing:
            print(f"college already present ({existing[0].code}); "
                  f"skipping seed")
            return 0

        college = College(
            name="Shri Vikram Mahavidyalaya", code="DEMO-001",
            city="Nagpur", state="Maharashtra",
            university_affiliation=(
                "Rashtrasant Tukadoji Maharaj Nagpur University"
            ),
            contact_email="office@demo-college.example",
            settings={"locale": "hi-IN", "academic_year": "2026-27"},
        )
        db.add(college)
        db.flush()

        password_hash = hash_password(DEMO_PASSWORD)
        for email, name, role, can_publish, scoped in USERS:
            db.add(
                User(
                    college_id=college.id if scoped else None,
                    email=email, password_hash=password_hash,
                    full_name=name, role=role.value,
                    can_publish_results=can_publish,
                )
            )

        departments = {}
        for name, hindi, code in (
            ("Sociology", "समाजशास्त्र विभाग", "SOC"),
            ("Psychology", "मनोविज्ञान विभाग", "PSY"),
        ):
            dept = Department(
                college_id=college.id, name=name, name_hindi=hindi, code=code
            )
            db.add(dept)
            db.flush()
            departments[code] = dept

        for name, hindi, code, discipline, dept_code in (
            ("Principles of Sociology", "समाजशास्त्र के सिद्धांत",
             "SOC301", "sociology", "SOC"),
            ("Indian Society", "भारतीय समाज",
             "SOC302", "sociology", "SOC"),
            ("Foundations of Psychology", "मनोविज्ञान के आधार",
             "PSY301", "psychology", "PSY"),
            ("Social Psychology", "सामाजिक मनोविज्ञान",
             "PSY304", "psychology", "PSY"),
        ):
            db.add(
                Subject(
                    college_id=college.id,
                    department_id=departments[dept_code].id,
                    name=name, name_hindi=hindi, code=code,
                    discipline=discipline, semester=3,
                )
            )

        for roll, name, hindi, dept_code in STUDENTS:
            student = Student(
                college_id=college.id,
                department_id=departments[dept_code].id,
                roll_number=roll, full_name=name,
                full_name_hindi=hindi, semester=3,
            )
            db.add(student)
            db.flush()
            # No student logins: this platform is for teaching staff. A
            # student here is a record - a roll number an answer sheet is
            # matched against - not an account.

        db.commit()
        print(f"seeded college {college.code}: {len(USERS)} teachers, "
              f"{len(departments)} departments, 4 subjects, "
              f"{len(STUDENTS)} students")
        print(f"all demo accounts use the password: {DEMO_PASSWORD}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
