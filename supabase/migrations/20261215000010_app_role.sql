-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   supabase/overrides/0010_app_role.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- The application database role  (SUPABASE ONLY)
--
-- WHY THIS EXISTS
--   Supabase's `postgres` role has the BYPASSRLS attribute, and so does
--   `service_role`. Connecting the backend with the default connection string
--   -- which authenticates as `postgres` -- makes every policy in migration
--   0007 inert: one college's teacher could read another college's answer
--   sheets, and the database would permit it.
--
--   FORCE ROW LEVEL SECURITY does not save you here. It removes the
--   table-owner exemption; BYPASSRLS is a separate role attribute and still
--   applies.
--
--   So the backend connects as `exameval_app`, created below WITHOUT that
--   attribute.
--
-- THE PASSWORD IS NOT IN THIS FILE
--   The role is created NOLOGIN. Migrations live in version control, and a
--   password in version control is a published password. Grant login
--   separately, with a secret you generate yourself:
--
--       ALTER ROLE exameval_app WITH LOGIN PASSWORD '<generated>';
--
--   Run that once in the Supabase SQL editor (queries there execute as
--   `postgres`), then put the credential in DATABASE_URL. Never commit it.
--
-- WHAT TO CONNECT TO
--   A long-lived application server should use the direct connection
--   (port 5432) or the shared pooler in SESSION mode (also 5432). Do NOT use
--   transaction mode (6543): it loses session state between transactions, and
--   the shared pooler does not support prepared statements in that mode.
--   This platform sets its tenant with SET LOCAL inside the transaction that
--   needs it, which transaction mode does tolerate -- but SQLAlchemy's
--   connection pooling and prepared statements do not sit well with it, so
--   session mode is the supported choice.
--
--       postgresql+psycopg://exameval_app.<PROJECT-REF>:<password>@aws-<index>-<region>.pooler.supabase.com:5432/postgres
--
--   Note the username form for the pooler: ROLE.PROJECT-REF.
-- ---------------------------------------------------------------------------

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'exameval_app') THEN
        CREATE ROLE exameval_app NOLOGIN NOBYPASSRLS;
        RAISE NOTICE 'Created role exameval_app (NOLOGIN). Grant it a password before use: ALTER ROLE exameval_app WITH LOGIN PASSWORD ''<generated>'';';
    END IF;
END $$;

-- VERIFY, DO NOT ENFORCE.
--
-- The obvious line here is
--     ALTER ROLE exameval_app WITH NOBYPASSRLS NOSUPERUSER ...;
-- and it fails on Supabase with "permission denied to alter role". Setting
-- or clearing BYPASSRLS and SUPERUSER requires a true superuser, and
-- Supabase's `postgres` is not one - which is itself a good thing.
--
-- It is also unnecessary: CREATE ROLE above takes those attributes OFF by
-- default. What is worth doing is checking, loudly, because a role that
-- silently gained BYPASSRLS would make every policy in 0007 inert while
-- everything still appeared to work.
DO $$
DECLARE
    bypasses boolean;
    superuser boolean;
BEGIN
    SELECT rolbypassrls, rolsuper INTO bypasses, superuser
    FROM pg_catalog.pg_roles WHERE rolname = 'exameval_app';

    IF bypasses OR superuser THEN
        RAISE EXCEPTION
            'exameval_app has BYPASSRLS or SUPERUSER. Connecting as it would '
            'make every tenant policy inert. Drop the role and re-run this '
            'migration, or have someone with superuser remove the attribute.';
    END IF;
END $$;

-- --------------------------------------------------------------- grants

GRANT USAGE ON SCHEMA public TO exameval_app;

-- The application reads and writes business data. It does not alter the
-- schema: migrations do that, as `postgres`.
GRANT SELECT, INSERT, UPDATE, DELETE
    ON ALL TABLES IN SCHEMA public TO exameval_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO exameval_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO exameval_app;

-- Tables added by a later migration are covered automatically, so a new table
-- is never silently unreadable by the application.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO exameval_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO exameval_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO exameval_app;

-- The extensions schema holds gen_random_uuid() and the trigram operators.
GRANT USAGE ON SCHEMA extensions TO exameval_app;

-- DELETE is granted above for ordinary records. The append-only tables are
-- protected by the triggers in 0007, which apply to every role including this
-- one, so the grant cannot be used to rewrite the audit trail.

-- ------------------------------------------------------------ revocations

-- The application has no business reading Supabase's auth schema. If this
-- project later adopts Supabase Auth, grant exactly what is needed then,
-- rather than leaving it open now.
REVOKE ALL ON SCHEMA auth FROM exameval_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0010', 'Dedicated application role, subject to RLS (Supabase)')
ON CONFLICT (version) DO NOTHING;
