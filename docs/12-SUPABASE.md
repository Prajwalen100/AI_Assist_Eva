# 12 — Deploying on Supabase

Supabase supplies three of the four things this platform needs: PostgreSQL,
Storage and (optionally) Auth. It does not supply Redis, so the Celery broker
still has to come from somewhere else.

Phase 9 is explicit — *"If Supabase is already configured, use Supabase Auth,
PostgreSQL and Storage. Do not create a second database."* These migrations
are how that is done.

## What you get

| Need | On Supabase |
|---|---|
| Database | the project's PostgreSQL, with RLS enforced |
| Storage | a private `answer-sheets` bucket |
| Queue | **not provided** — Upstash, Redis Cloud, or a Redis container |
| API + worker | **not provided** — host the FastAPI app and Celery worker yourself |

## Setting it up

### 1. Apply the migrations

```bash
supabase link --project-ref <your-project-ref>
supabase db push
```

Eleven files, listed in [supabase/README.md](../supabase/README.md). They are
generated from the portable set, so the schema cannot drift between the two
targets:

```bash
python backend/scripts/build_supabase_migrations.py --check
```

Remove `*_seed_demo.sql` before pushing to a project that will hold real
student data — it creates accounts with a password that is in this
repository.

### 2. Create the application role's password

Migration 0010 creates `exameval_app` as `NOLOGIN`. Give it a secret you
generate, in the SQL editor:

```sql
ALTER ROLE exameval_app WITH LOGIN PASSWORD '<generated>';
```

### 3. Configure the backend

```bash
DATABASE_URL=postgresql+psycopg://exameval_app.<PROJECT-REF>:<password>@aws-<index>-<region>.pooler.supabase.com:5432/postgres

STORAGE_PROVIDER=supabase
SUPABASE_URL=https://<PROJECT-REF>.supabase.co
SUPABASE_SERVICE_ROLE_KEY=<service role key>
STORAGE_BUCKET=answer-sheets

REDIS_URL=rediss://<your redis>
```

### 4. Check that RLS is actually on

```sql
SELECT * FROM check_rls_enforced();
```

Anything but `OK` means the tenant policies are doing nothing. See below.

## The one mistake that matters

**Do not connect the backend as `postgres`.**

Supabase's `postgres` role has the `BYPASSRLS` attribute, and so does
`service_role`. The connection string Supabase shows you by default
authenticates as `postgres`. Use it and every policy in migration 0007 is
inert — a teacher at one college could read another college's answer sheets,
and PostgreSQL would permit it, because you told it to.

`ALTER TABLE ... FORCE ROW LEVEL SECURITY` does not save you. `FORCE` removes
the *table owner's* exemption. `BYPASSRLS` is a separate role attribute and
is unaffected by it.

This is the entire reason migration 0010 exists, and the reason
`check_rls_enforced()` is in the schema rather than in a runbook nobody
reads.

Keep `postgres` for migrations, where you want exactly that power.

## How the tenant reaches the policies

```
JWT (signed by this platform)        PostgREST request (Supabase Auth)
        │                                      │
        │ college_id claim                     │ request.jwt.claims
        ▼                                      ▼
   set_tenant(session, …)              app_current_college_id()
        │                                      │
        └──────────────┬───────────────────────┘
                       ▼
     set_config('app.current_college_id', …, true)
                       ▼
          USING (college_id = app_current_college_id()
                 OR app_is_super_admin())
```

Three properties worth stating:

**Transaction-scoped, not session-scoped.** The settings are applied with
`set_config(..., true)`, so a connection returned to the pool carries no
leftover tenant. A code path that forgets to identify itself sees nothing
instead of inheriting whoever used that connection last. The cost is that
every `COMMIT` clears them, which is why an `after_begin` listener re-applies
them for the life of the session.

**Set before the first read, from a verified claim.** With RLS on, reading
`users` is itself subject to the policies, so the order matters: decode and
verify the token, set the tenant from its `college_id` claim, *then* load the
user row. A forged claim never gets that far — the signature check rejects it
first. The database row remains authoritative for the role.

**Sign-in is the one exception, and it is named.** An email address does not
say which college it belongs to, so that lookup runs before a tenant exists.
`authenticating_scope()` sets `app.authenticating`, which the policies honour
for `SELECT` on `users` and `colleges` and nothing else. It is a deliberate,
auditable hole rather than an accident: what RLS defends against here is a
missed `WHERE` clause elsewhere in the application, and a window the
application opens on purpose does not weaken that.

## Supabase Auth

The platform currently issues its own JWTs (PyJWT). That works, and these
migrations support it.

If you move to Supabase Auth, the policies need no change: the helper
functions already fall back to
`request.jwt.claims -> 'app_metadata' ->> 'college_id'`. What *does* need
doing:

1. Put `college_id` and `role` into each user's `app_metadata` at sign-up.
2. Replace `decode_access_token` with Supabase JWT verification.
3. Keep `users` as the authoritative record of role — the claim is a routing
   hint, not the permission.

Not started. It is a real piece of work, not a configuration change.

## Storage

The bucket is **private**. A public bucket would make every answer sheet
readable by URL, which is a student privacy breach rather than a
convenience.

The backend reaches Storage over the REST API with the service-role key,
which bypasses storage RLS; the deny-by-default policies in migration 0010
exist for everything *else* that might point at the bucket. Access control
for scans is the application's: `GET /api/v1/answer-sheets/{id}/original`
checks the caller's college and role first.

The service-role key is server-side only. It is never sent to the browser,
and `NEXT_PUBLIC_*` is not where it goes.

## Pooler mode

Use the direct connection or the shared pooler in **session mode** — both
port `5432`.

Transaction mode (`6543`) "loses session state between transactions" and the
shared pooler "doesn't support prepared statements in transaction mode".
Neither suits a long-lived SQLAlchemy pool. In-transaction `SET LOCAL` does
survive transaction mode, so the tenancy mechanism itself would work, but
the connection pooling around it would not.

## What has been verified, and what has not

**Verified** against PostgreSQL 17 in a container, scaffolded with the
schemas, roles and storage tables a Supabase project has:

- all eleven migrations apply cleanly to an empty database, and re-applying is
  idempotent;
- the result is 21 tables, 21 with `FORCE ROW LEVEL SECURITY`, 22 policies,
  3 append-only triggers, 2 trigram indexes, 2 partial unique indexes;
- `exameval_app` is created with `bypassrls = false`;
- the bucket is private with the size limit and MIME allowlist;
- a connection as `exameval_app` with no tenant set reads **zero** rows;
  with College A set it reads only College A; with `super_admin` it reads
  both;
- `check_rls_enforced()` reports `OK` for `exameval_app` and `UNSAFE` for
  `postgres`;
- `UPDATE` and `DELETE` on `audit_logs` are refused;
- the FastAPI application boots against that database as `exameval_app`, and
  login plus a tenant-scoped read both work end to end.

`backend/tests/integration/test_rls_postgres.py` holds all of this — 10 tests,
opt-in via `RLS_TEST_DATABASE_URL`.

**Not verified**: none of this has run against an actual Supabase project.
The container is Supabase-*shaped*, not Supabase. Three things could differ
and should be checked on first deploy:

1. whether `storage.buckets` has the columns migration 0010 probes for (it
   builds the insert from the columns that exist, so a difference degrades
   rather than fails);
2. whether the SQL editor permits `CREATE ROLE` on your plan;
3. whether `pg_trgm` is already installed somewhere other than `extensions`
   (migration 0007 resolves the operator class at runtime, so this is handled,
   but worth confirming the indexes were created).
