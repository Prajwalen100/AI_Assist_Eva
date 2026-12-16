#!/usr/bin/env python
"""Generate supabase/migrations/ from migrations/ plus the Supabase overrides.

Why generate rather than keep a second hand-maintained copy: the table
definitions are identical on both targets, and two copies of 1200 lines of
DDL drift the first time someone adds a column. The only genuine differences
are the extension schema, the RLS policies, and two Supabase-only concerns
(the application role and the storage bucket) -- so those four files are
written by hand in supabase/overrides/ and everything else is transformed.

Transformations applied to a canonical file:

* ``BEGIN;`` / ``COMMIT;`` are stripped. The Supabase CLI runs each migration
  inside its own transaction, and a nested BEGIN is at best a warning.
* A generated-file header is prepended, so nobody edits the output by hand.

Usage::

    python scripts/build_supabase_migrations.py          # write
    python scripts/build_supabase_migrations.py --check  # verify, exit 1 on drift
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CANONICAL = REPO / "migrations"
OVERRIDES = REPO / "supabase" / "overrides"
OUTPUT = REPO / "supabase" / "migrations"

#: Supabase CLI expects supabase/migrations/<YYYYMMDDHHmmss>_<name>.sql and
#: applies them in filename order. The date is fixed rather than "now" so the
#: generator is deterministic: regenerating must not reorder what is already
#: applied to a live project.
TIMESTAMP_BASE = "202612150000"

#: version -> (slug, source). A source of None means "take the canonical file
#: of that version"; otherwise it names a file in supabase/overrides/.
PLAN = [
    ("0001", "extensions_and_ledger",   "0001_extensions.sql"),
    ("0002", "tenancy_identity",        None),
    ("0003", "examinations",            None),
    ("0004", "answer_sheets",           None),
    ("0005", "evaluation",              None),
    ("0006", "ai_ops_audit",            None),
    ("0007", "rls_policies",            "0007_rls.sql"),
    ("0008", "seed_demo",               None),
    ("0009", "teaching_staff_only",     None),
    ("0010", "app_role",                "0010_app_role.sql"),
    ("0011", "storage_bucket",          "0011_storage.sql"),
]

HEADER = """\
-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   {source}
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
"""

_TXN = re.compile(r"^(BEGIN|COMMIT);\s*$", re.MULTILINE)


def canonical_for(version: str) -> Path:
    matches = sorted(CANONICAL.glob(f"{version}_*.sql"))
    if not matches:
        raise SystemExit(f"no canonical migration for version {version}")
    return matches[0]


def render(version: str, slug: str, override: str | None) -> tuple[str, str]:
    if override:
        source = OVERRIDES / override
        if not source.exists():
            raise SystemExit(f"missing override {source}")
        body = source.read_text()
    else:
        source = canonical_for(version)
        body = _TXN.sub("", source.read_text())
        # Collapse the blank lines the stripped statements left behind.
        body = re.sub(r"\n{3,}", "\n\n", body).strip() + "\n"

    relative = source.relative_to(REPO)
    name = f"{TIMESTAMP_BASE}{version[-2:]}_{slug}.sql"
    return name, HEADER.format(source=relative) + body


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true",
        help="verify the generated files match their sources; write nothing",
    )
    args = parser.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    expected: dict[str, str] = {}
    for version, slug, override in PLAN:
        name, content = render(version, slug, override)
        expected[name] = content

    drifted = []
    for name, content in expected.items():
        target = OUTPUT / name
        if target.exists() and target.read_text() == content:
            continue
        drifted.append(name)
        if not args.check:
            target.write_text(content)

    stale = [p.name for p in OUTPUT.glob("*.sql") if p.name not in expected]
    for name in stale:
        drifted.append(f"{name} (stale)")
        if not args.check:
            (OUTPUT / name).unlink()

    if args.check:
        if drifted:
            print("supabase/migrations is out of date:", file=sys.stderr)
            for name in drifted:
                print(f"  {name}", file=sys.stderr)
            print(
                "Run: python backend/scripts/build_supabase_migrations.py",
                file=sys.stderr,
            )
            return 1
        print(f"supabase/migrations is up to date ({len(expected)} files)")
        return 0

    if drifted:
        print(f"wrote {len(drifted)} file(s) to {OUTPUT.relative_to(REPO)}")
    else:
        print(f"already up to date ({len(expected)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
