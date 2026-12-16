-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   supabase/overrides/0001_extensions.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- Extensions and the migration ledger  (SUPABASE)
--
-- Differs from the portable migrations/0001_init_extensions.sql in one way:
-- extensions are installed into the `extensions` schema, which is Supabase's
-- convention -- "Most extensions are installed under the `extensions` schema,
-- which is accessible to `public` by default." Supabase also advises against
-- creating anything else in that schema, so only the extensions go there.
--
-- `if not exists` matters here: Supabase pre-installs many extensions, and a
-- plain CREATE EXTENSION would fail on a project that already has these. When
-- the extension is already present, `with schema` is ignored and the existing
-- installation is left where it is -- which is why 0007 resolves the trigram
-- operator class dynamically rather than assuming a schema.
-- ---------------------------------------------------------------------------

-- gen_random_uuid() is core from PostgreSQL 13, which every Supabase project
-- exceeds. pgcrypto is still requested because the schema's DEFAULTs name it
-- and a project may have it elsewhere.
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;

-- Trigram indexes for roll-number and student-name search (used by 0007).
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions;

-- The ledger exists so this schema can also be applied by
-- backend/scripts/migrate.py against a non-Supabase PostgreSQL instance, and
-- so `select * from schema_migrations` answers "what is applied here?" on a
-- Supabase project too. The Supabase CLI keeps its own record in
-- supabase_migrations.schema_migrations; the two do not conflict.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version      VARCHAR(16) PRIMARY KEY,
    description  TEXT NOT NULL,
    applied_at   TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

COMMENT ON TABLE schema_migrations IS 'One row per applied migration file. The runner skips a version already present, so applying the directory twice is harmless.';

INSERT INTO schema_migrations (version, description)
VALUES ('0001', 'Extensions and the migration ledger (Supabase)')
ON CONFLICT (version) DO NOTHING;
