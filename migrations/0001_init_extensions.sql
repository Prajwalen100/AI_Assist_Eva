-- ---------------------------------------------------------------------------
-- 0001_init_extensions.sql - Extensions and the migration ledger
--
-- Run first on a fresh database. Creates only what later migrations depend on:
-- the UUID generator, case-insensitive text, and the table that records which
-- migrations have been applied.
--
-- Deliberately NOT created here: PostgreSQL ENUM types. Every status column in
-- this schema is VARCHAR with the allowed values enforced in application code
-- (app/db/enums.py). Adding a value to a PostgreSQL enum requires ALTER TYPE
-- and cannot be done inside a transaction block alongside other DDL, which
-- makes a new OCR status or job state a migration with downtime. The values
-- change often enough in this system that VARCHAR plus a CHECK (added in 0007
-- for the roles, which genuinely are fixed) is the safer trade.
-- ---------------------------------------------------------------------------

BEGIN;

-- gen_random_uuid(). Ships with PostgreSQL 13+; pgcrypto covers older servers.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Trigram indexes for roll-number and student-name search.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version      VARCHAR(16) PRIMARY KEY,
    description  TEXT NOT NULL,
    applied_at   TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

COMMENT ON TABLE schema_migrations IS 'One row per applied migration file. The runner skips a version already present, so applying the directory twice is harmless.';

INSERT INTO schema_migrations (version, description)
VALUES ('0001', 'Extensions and the migration ledger')
ON CONFLICT (version) DO NOTHING;

COMMIT;
