"""Row Level Security, proved against a real PostgreSQL instance.

The rest of the suite runs on SQLite, which has no RLS, so these are the only
tests that demonstrate the policies in migration 0007 actually isolate one
college from another. They are opt-in because they need a server:

    docker run -d --name pgtest -e POSTGRES_PASSWORD=testpw \\
        -e POSTGRES_DB=exameval -p 55432:5432 postgres:17-alpine

    RLS_TEST_DATABASE_URL=postgresql+psycopg://postgres:testpw@127.0.0.1:55432/exameval \\
        pytest backend/tests/integration/test_rls_postgres.py -v

The fixture applies the migrations itself, so the database only has to be
empty. It creates the restricted application role too, because the single
most important thing to prove is the difference between connecting as that
role and connecting as a superuser-equivalent one.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

URL = os.getenv("RLS_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not URL,
    reason="set RLS_TEST_DATABASE_URL to a PostgreSQL database to run these",
)

REPO = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO / "supabase" / "migrations"

COLLEGE_A = uuid.UUID("11111111-1111-4111-8111-aaaaaaaaaaaa")
COLLEGE_B = uuid.UUID("22222222-2222-4222-8222-bbbbbbbbbbbb")

APP_ROLE = "exameval_rlstest"
APP_PASSWORD = "rls-test-only"

SCAFFOLD = """
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS storage;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon')
    THEN CREATE ROLE anon NOLOGIN NOINHERIT; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated')
    THEN CREATE ROLE authenticated NOLOGIN NOINHERIT; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role')
    THEN CREATE ROLE service_role NOLOGIN NOINHERIT BYPASSRLS; END IF;
END $$;
CREATE TABLE IF NOT EXISTS storage.buckets (
    id text PRIMARY KEY, name text NOT NULL, public boolean DEFAULT false,
    file_size_limit bigint, allowed_mime_types text[]
);
CREATE TABLE IF NOT EXISTS storage.objects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    bucket_id text REFERENCES storage.buckets(id), name text, owner_id text
);
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
"""


@pytest.fixture(scope="module")
def admin_engine():
    engine = create_engine(URL, future=True)
    with engine.begin() as conn:
        # Straight to the driver connection, bypassing both layers of
        # parameter handling: text() would read `::jsonb` as a bind
        # parameter, and exec_driver_sql still lets psycopg scan for
        # placeholders -- which trips over the `%I` inside the migrations'
        # own format() calls. Migration SQL is not a parameterised query and
        # must not be treated as one.
        raw = conn.connection.driver_connection
        raw.execute(SCAFFOLD)
        for path in sorted(MIGRATIONS.glob("*.sql")):
            raw.execute(path.read_text())
        raw.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
            f"WHERE rolname='{APP_ROLE}') THEN CREATE ROLE {APP_ROLE} "
            f"LOGIN PASSWORD '{APP_PASSWORD}' NOBYPASSRLS; END IF; END $$;"
        )
        raw.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
        raw.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
            f"IN SCHEMA public TO {APP_ROLE}"
        )
        raw.execute(f"GRANT USAGE ON SCHEMA extensions TO {APP_ROLE}")
        # Two colleges, so "isolation" has something to isolate from.
        for cid, name, code in (
            (COLLEGE_A, "College A", "RLSA"), (COLLEGE_B, "College B", "RLSB"),
        ):
            conn.execute(
                text(
                    "INSERT INTO colleges (id, name, code, is_active, settings) "
                    "VALUES (:id, :name, :code, true, '{}'::jsonb) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {"id": cid, "name": name, "code": code},
            )
            conn.execute(
                text(
                    "INSERT INTO departments "
                    "(id, college_id, name, code, is_active) "
                    "VALUES (gen_random_uuid(), :cid, :name, :code, true)"
                ),
                {"cid": cid, "name": f"Dept of {name}", "code": code},
            )
    yield engine
    engine.dispose()


@pytest.fixture()
def app_conn(admin_engine):
    """A connection as the restricted role the backend is meant to use."""
    url = URL.split("://", 1)[1].split("@", 1)[1]
    engine = create_engine(
        f"postgresql+psycopg://{APP_ROLE}:{APP_PASSWORD}@{url}", future=True
    )
    with engine.connect() as conn:
        yield conn
    engine.dispose()


def _as_tenant(conn, college_id=None, role_name=None, authenticating=False):
    conn.execute(
        text(
            "SELECT set_config('app.current_college_id', :c, false), "
            "       set_config('app.current_role_name', :r, false), "
            "       set_config('app.authenticating', :a, false)"
        ),
        {
            "c": str(college_id) if college_id else "",
            "r": role_name or "",
            "a": "on" if authenticating else "",
        },
    )


def _departments(conn) -> int:
    return conn.execute(text("SELECT count(*) FROM departments")).scalar_one()


def test_no_tenant_reads_nothing(app_conn):
    """The safe direction to fail.

    A connection that forgets to identify its college sees zero rows, not
    every row. This is the property that makes a missed WHERE clause
    elsewhere a bug rather than a breach.
    """
    _as_tenant(app_conn)
    assert _departments(app_conn) == 0


def test_a_college_sees_only_its_own(app_conn):
    _as_tenant(app_conn, COLLEGE_A)
    names = [
        r[0] for r in app_conn.execute(text("SELECT name FROM departments"))
    ]
    assert names == ["Dept of College A"]


def test_the_other_college_sees_only_its_own(app_conn):
    _as_tenant(app_conn, COLLEGE_B)
    names = [
        r[0] for r in app_conn.execute(text("SELECT name FROM departments"))
    ]
    assert names == ["Dept of College B"]


def test_an_unscoped_query_still_cannot_cross_colleges(app_conn):
    """The point of RLS: SQL with no WHERE clause is still confined.

    This is the exact mistake the application layer could make, and the
    database refuses it anyway.
    """
    _as_tenant(app_conn, COLLEGE_A)
    assert _departments(app_conn) == 1


def test_super_admin_crosses_colleges(app_conn):
    _as_tenant(app_conn, None, "super_admin")
    assert _departments(app_conn) >= 2


def test_authenticating_window_is_narrow(app_conn):
    """It opens users and colleges for the sign-in lookup, and nothing else."""
    _as_tenant(app_conn, None, None, authenticating=True)
    assert app_conn.execute(
        text("SELECT count(*) FROM colleges")
    ).scalar_one() >= 2
    # Business data stays shut.
    assert _departments(app_conn) == 0


def test_the_application_role_does_not_bypass_rls(app_conn):
    row = app_conn.execute(text("SELECT * FROM check_rls_enforced()")).one()
    assert row.bypasses_rls is False
    assert row.verdict.startswith("OK")


def test_a_superuser_connection_does_bypass_rls(admin_engine):
    """Documenting the failure mode, so it is never a surprise.

    Supabase's `postgres` and `service_role` both carry BYPASSRLS. Connecting
    the backend as either makes every policy above inert -- which is why
    migration 0009 exists.
    """
    with admin_engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM check_rls_enforced()")).one()
        if not row.bypasses_rls:
            pytest.skip("this test database's role is not a BYPASSRLS role")
        assert "UNSAFE" in row.verdict


def test_audit_log_can_be_appended_to(app_conn):
    _as_tenant(app_conn, COLLEGE_A)
    app_conn.execute(
        text(
            "INSERT INTO audit_logs "
            "(college_id, action, entity_type, before_state, after_state, "
            " created_at) "
            "VALUES (:c, 'test.event', 'test', '{}'::jsonb, '{}'::jsonb, now())"
        ),
        {"c": COLLEGE_A},
    )
    assert app_conn.execute(
        text("SELECT count(*) FROM audit_logs")
    ).scalar_one() == 1


def test_audit_log_cannot_be_rewritten(app_conn):
    """Append-only is enforced by trigger, for every role.

    The trigger is FOR EACH ROW, so there has to be a row for it to fire on -
    an UPDATE matching nothing is not a test of anything.
    """
    _as_tenant(app_conn, COLLEGE_A)
    app_conn.execute(
        text(
            "INSERT INTO audit_logs "
            "(college_id, action, entity_type, before_state, after_state, "
            " created_at) "
            "VALUES (:c, 'approval', 'evaluation', '{}'::jsonb, '{}'::jsonb, "
            " now())"
        ),
        {"c": COLLEGE_A},
    )

    with pytest.raises(Exception) as caught:
        app_conn.execute(text("UPDATE audit_logs SET action = 'tampered'"))
    assert "append-only" in str(caught.value)
    app_conn.rollback()

    _as_tenant(app_conn, COLLEGE_A)
    app_conn.execute(
        text(
            "INSERT INTO audit_logs "
            "(college_id, action, entity_type, before_state, after_state, "
            " created_at) "
            "VALUES (:c, 'approval', 'evaluation', '{}'::jsonb, '{}'::jsonb, "
            " now())"
        ),
        {"c": COLLEGE_A},
    )
    with pytest.raises(Exception) as caught:
        app_conn.execute(text("DELETE FROM audit_logs"))
    assert "append-only" in str(caught.value)
    app_conn.rollback()
