-- A faithful model of a Supabase project, which is the point: the migration
-- runner must have EXACTLY the powers Supabase's `postgres` has, no more.
--
-- What it has:   CREATEDB, CREATEROLE, BYPASSRLS, and CREATE on the database
--                (enough for trusted extensions like pgcrypto and pg_trgm).
-- What it lacks: SUPERUSER - so it cannot ALTER role attributes - and
--                ownership of storage.*, so it cannot COMMENT on those tables.
--
-- Running the scaffold as a true superuser, as an earlier version did, hides
-- precisely the two failures that then show up in the real dashboard.
CREATE ROLE supabase_admin NOLOGIN NOSUPERUSER CREATEDB CREATEROLE;
CREATE ROLE sbpostgres LOGIN PASSWORD 'pw'
    NOSUPERUSER CREATEDB CREATEROLE BYPASSRLS;
GRANT CREATE ON DATABASE postgres TO sbpostgres;

CREATE SCHEMA IF NOT EXISTS extensions;  CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS storage;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN NOINHERIT; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN NOINHERIT; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN NOINHERIT BYPASSRLS; END IF;
END $$;
CREATE TABLE IF NOT EXISTS storage.buckets (
  id text PRIMARY KEY, name text NOT NULL, public boolean DEFAULT false,
  file_size_limit bigint, allowed_mime_types text[]);
CREATE TABLE IF NOT EXISTS storage.objects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  bucket_id text REFERENCES storage.buckets(id), name text, owner_id text);
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
ALTER TABLE storage.objects OWNER TO supabase_admin;
ALTER TABLE storage.buckets OWNER TO supabase_admin;
GRANT ALL ON SCHEMA public, storage, extensions, auth TO sbpostgres;
GRANT ALL ON storage.objects, storage.buckets TO sbpostgres;
GRANT anon, authenticated, service_role, supabase_admin TO sbpostgres;
