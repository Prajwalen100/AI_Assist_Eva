# Supabase migrations

Apply these to a Supabase project to create the platform's schema, its Row
Level Security policies, the restricted application role, and the private
answer-sheet bucket.

## Files

| Order | File | What it does |
|---|---|---|
| 1 | `20261215000001_extensions_and_ledger.sql` | `pgcrypto`, `pg_trgm` into the `extensions` schema; the `schema_migrations` ledger |
| 2 | `20261215000002_tenancy_identity.sql` | colleges, users, departments, subjects, students |
| 3 | `20261215000003_examinations.sql` | examinations, documents, questions, rubrics |
| 4 | `20261215000004_answer_sheets.sql` | sheets, pages, student answers, evidence |
| 5 | `20261215000005_evaluation.sql` | evaluations, score components, reviews, publications |
| 6 | `20261215000006_ai_ops_audit.sql` | ai_jobs, ai_usage_logs, audit_logs |
| 7 | `20261215000007_rls_policies.sql` | RLS on all 21 tables, append-only triggers, search indexes |
| 8 | `20261215000008_seed_demo.sql` | **development only** — demo college, users, examination |
| 9 | `20261215000009_teaching_staff_only.sql` | one role; staff become teachers, student logins deactivated |
| 10 | `20261215000010_app_role.sql` | the `exameval_app` role, which does *not* bypass RLS |
| 11 | `20261215000011_storage_bucket.sql` | the private `answer-sheets` bucket and deny-by-default policies |

Delete step 8 before pushing to a project that will hold real student data.
It creates accounts with a published password.

## These files are generated

Do not edit `supabase/migrations/` by hand. The table definitions are shared
with the portable `migrations/` directory, and keeping two copies of 1200
lines of DDL in step by hand does not work. Edit the source and regenerate:

| To change | Edit | Then run |
|---|---|---|
| a table, column or index | `migrations/000N_*.sql` | the generator |
| the extensions setup | `supabase/overrides/0001_extensions.sql` | the generator |
| the RLS policies | `supabase/overrides/0007_rls.sql` **and** `migrations/0007_rls_policies.sql` | the generator |
| the app role or storage | `supabase/overrides/0009_app_role.sql`, `0010_storage.sql` | the generator |

```bash
python backend/scripts/build_supabase_migrations.py          # write
python backend/scripts/build_supabase_migrations.py --check  # CI: fail on drift
```

## Applying them

With the CLI, against a linked project:

```bash
supabase link --project-ref <your-project-ref>
supabase db push
```

Or paste each file, in filename order, into the SQL editor. Queries there run
as `postgres`, which is what the DDL needs.

Re-running is safe. Every file is idempotent; applying the directory twice
produces notices, not errors.

## Then do these two things

**1. Give the application role a password.** It is created `NOLOGIN` on
purpose: a password committed to version control is a published password.

```sql
ALTER ROLE exameval_app WITH LOGIN PASSWORD '<generate one>';
```

**2. Point `DATABASE_URL` at that role, not at `postgres`.**

```
DATABASE_URL=postgresql+psycopg://exameval_app.<PROJECT-REF>:<password>@aws-<index>-<region>.pooler.supabase.com:5432/postgres
```

Note the username form for the pooler: `ROLE.PROJECT-REF`.

### Why this matters more than it looks

Supabase's `postgres` role has the `BYPASSRLS` attribute, and so does
`service_role`. **Connecting as either makes every policy in migration 0007
inert** — one college's teacher could read another college's answer sheets
and the database would allow it. `FORCE ROW LEVEL SECURITY` does not help:
it removes the table-owner exemption, but `BYPASSRLS` is a separate attribute
and still applies.

Check which you are actually connected as:

```sql
SELECT * FROM check_rls_enforced();
```

```
 exameval_app | f | OK: this role is subject to row level security.
 postgres     | t | UNSAFE: this role bypasses RLS. Every tenant policy is inert...
```

### Use port 5432, not 6543

A long-lived application server should use the direct connection or the
shared pooler in **session mode** (both `5432`). Transaction mode (`6543`)
loses session state between transactions and the shared pooler does not
support prepared statements there — neither suits SQLAlchemy's pooling.

## How the tenant reaches the database

The policies read two settings:

```sql
app.current_college_id   -- the tenant
app.current_role_name    -- 'super_admin' crosses colleges
```

The backend sets them per transaction (`app/db/session.py :: set_tenant`),
from the **verified** JWT claims, before it reads anything. With neither set,
every policy evaluates false and the connection sees nothing — an unidentified
session reads nothing rather than everything.

Signing in is the one query that cannot work that way: an email address does
not say which college it belongs to. `authenticating_scope()` opens a narrow,
`SELECT`-only window on `users` and `colleges` for that lookup and closes it
again.

The helpers also fall back to `request.jwt.claims`, so the same policies apply
to anything arriving through PostgREST and adopting Supabase Auth later needs
no policy rewrite.

## Storage

Migration 0010 creates a **private** `answer-sheets` bucket with a 50 MiB
limit and a PDF/JPEG/PNG allowlist, and denies `anon` and `authenticated`
every operation on it.

What actually protects a scan is the application: the backend reaches Storage
with the service-role key, which bypasses storage RLS, and serves files
through `GET /api/v1/answer-sheets/{id}/original` after checking the caller's
college and role. The policies are there so that a misconfigured client finds
a closed door rather than every college's examination scripts.

## Verifying

```bash
# 10 tests covering isolation, the super-admin path, the sign-in window,
# BYPASSRLS detection and the append-only audit trail.
RLS_TEST_DATABASE_URL=postgresql+psycopg://postgres:<pw>@<host>:5432/postgres \
  pytest backend/tests/integration/test_rls_postgres.py -v
```

Point it at a **scratch** database: the fixture applies the migrations and
inserts test colleges.
