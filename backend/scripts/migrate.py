#!/usr/bin/env python
"""Apply the SQL migrations in ``migrations/`` in order.

Phase 17: "Add migrations instead of manually changing production schemas."
This runner is deliberately small and does only what it says:

* applies files in filename order, each inside its own transaction;
* skips a version already recorded in ``schema_migrations``;
* never drops or alters existing data;
* excludes the demo seed unless ``--with-demo-seed`` is passed.

Usage::

    python scripts/migrate.py --status
    python scripts/migrate.py
    python scripts/migrate.py --with-demo-seed      # development only
    python scripts/migrate.py --dry-run

The target database comes from DATABASE_URL. PostgreSQL only: the schema uses
JSONB, partial unique indexes, row level security and triggers, so pointing
this at SQLite would produce a database that behaves differently from
production. The test suite uses SQLite through portable column types instead
(see docs/00-AUDIT.md).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
DEMO_SEED = "0008_seed_demo.sql"
VERSION_RE = re.compile(r"^(\d{4})_")


def discover(include_demo: bool) -> List[Tuple[str, Path]]:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    out: List[Tuple[str, Path]] = []
    for path in files:
        match = VERSION_RE.match(path.name)
        if not match:
            print(f"  skipping {path.name}: no NNNN_ version prefix")
            continue
        if path.name == DEMO_SEED and not include_demo:
            continue
        out.append((match.group(1), path))
    return out


def applied_versions(conn) -> set:
    exists = conn.execute(
        text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_name = 'schema_migrations'"
        )
    ).first()
    if not exists:
        return set()
    rows = conn.execute(text("SELECT version FROM schema_migrations")).all()
    return {r[0] for r in rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true",
                        help="show what is applied and what is pending")
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would be applied, change nothing")
    parser.add_argument("--with-demo-seed", action="store_true",
                        help="also apply 0008_seed_demo.sql (development only)")
    parser.add_argument("--database-url", default=None,
                        help="override DATABASE_URL")
    args = parser.parse_args()

    settings = get_settings()
    url = args.database_url or settings.DATABASE_URL

    if not url.startswith(("postgresql", "postgres")):
        print(f"ERROR: these migrations target PostgreSQL; DATABASE_URL is "
              f"'{url.split('://')[0]}://...'")
        print("       Set DATABASE_URL to a PostgreSQL server, or pass "
              "--database-url.")
        return 2

    if args.with_demo_seed and settings.is_production:
        print("ERROR: refusing to apply the demo seed with APP_ENV=production.")
        return 2

    migrations = discover(include_demo=args.with_demo_seed)
    if not migrations:
        print(f"No migrations found in {MIGRATIONS_DIR}")
        return 1

    # echo=False and no statement logging: migration files contain no secrets,
    # but a seed file could, and logging SQL by default is how they leak.
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            done = applied_versions(conn)
    except Exception as exc:
        print(f"ERROR: cannot reach the database: {type(exc).__name__}")
        print("       Check DATABASE_URL, that the server is running, and "
              "that the role can connect.")
        return 2

    pending = [(v, p) for v, p in migrations if v not in done]

    if args.status or args.dry_run:
        print(f"database: {url.split('@')[-1]}")
        print(f"applied:  {sorted(done) or 'none'}")
        if pending:
            print("pending:")
            for version, path in pending:
                print(f"  {version}  {path.name}")
        else:
            print("pending:  none - the schema is up to date")
        return 0

    if not pending:
        print("Schema is already up to date.")
        return 0

    for version, path in pending:
        sql = path.read_text()
        print(f"applying {path.name} ... ", end="", flush=True)
        try:
            # Each file manages its own BEGIN/COMMIT, so the DDL in it is
            # atomic: a failure half way leaves no partial schema behind.
            with engine.connect() as conn:
                conn.execute(text("COMMIT"))  # leave the implicit transaction
                conn.exec_driver_sql(sql)
            print("ok")
        except Exception as exc:
            print("FAILED")
            print(f"\n{type(exc).__name__}: {exc}")
            print(f"\nStopped at {path.name}. Earlier migrations stay applied; "
                  f"fix this file and re-run - applied versions are skipped.")
            return 1

    print(f"\nApplied {len(pending)} migration(s).")
    if args.with_demo_seed:
        print("Demo accounts created with password 'ChangeMe-Demo-123'. "
              "Change them before storing real data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
