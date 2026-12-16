-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   supabase/overrides/0011_storage.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- Answer-sheet storage bucket and policies  (SUPABASE ONLY)
--
-- WHAT ACTUALLY ENFORCES ACCESS HERE
--   The backend reaches Storage over the REST API with the service-role key
--   (app/services/storage/supabase.py). That key bypasses RLS, so the
--   policies below are NOT what protects an answer sheet from the wrong
--   teacher -- the application's own authorisation is. Scans are served
--   through GET /api/v1/answer-sheets/{id}/original, which checks the
--   caller's college and role first.
--
--   These policies exist so that if anyone ever points an anon or
--   authenticated client at this bucket -- a dashboard, a future student
--   portal, a misconfigured key -- the default is refusal rather than a
--   directory listing of every college's examination scripts.
--
-- THE BUCKET IS PRIVATE
--   Supabase buckets are private by default and this one stays private.
--   A public bucket would make every answer sheet readable by URL, which is
--   a student privacy breach, not a convenience.
-- ---------------------------------------------------------------------------

-- The storage schema is managed by Supabase and its columns have changed
-- across versions, so the bucket row is built from the columns that actually
-- exist rather than from an assumed shape.
DO $$
DECLARE
    bucket_name constant text := 'answer-sheets';
    cols text := 'id, name';
    vals text := format('%L, %L', bucket_name, bucket_name);
BEGIN
    IF to_regclass('storage.buckets') IS NULL THEN
        RAISE WARNING 'storage.buckets not found: this does not look like a Supabase project. Skipping bucket creation.';
        RETURN;
    END IF;

    IF EXISTS (SELECT 1 FROM storage.buckets WHERE id = bucket_name) THEN
        RAISE NOTICE 'Bucket % already exists; leaving its configuration alone.', bucket_name;
        RETURN;
    END IF;

    -- Private, with a size cap and a MIME allowlist matching the API's own
    -- upload validation, where those columns are available.
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'storage' AND table_name = 'buckets'
                 AND column_name = 'public') THEN
        cols := cols || ', public';
        vals := vals || ', false';
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'storage' AND table_name = 'buckets'
                 AND column_name = 'file_size_limit') THEN
        cols := cols || ', file_size_limit';
        -- 50 MiB, matching MAX_UPLOAD_SIZE_MB. Keep the two in step.
        vals := vals || ', 52428800';
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'storage' AND table_name = 'buckets'
                 AND column_name = 'allowed_mime_types') THEN
        cols := cols || ', allowed_mime_types';
        vals := vals || ', ARRAY[''application/pdf'',''image/jpeg'',''image/png'']';
    END IF;

    EXECUTE format('INSERT INTO storage.buckets (%s) VALUES (%s)', cols, vals);
    RAISE NOTICE 'Created private bucket %.', bucket_name;
END $$;

-- ----------------------------------------------------------- policies
--
-- Deny by default: no policy grants anon or authenticated anything on this
-- bucket. The service role needs none (it bypasses RLS). What follows is an
-- explicit, named refusal so the intent is visible in the dashboard rather
-- than being the absence of a row.

DO $$
BEGIN
    IF to_regclass('storage.objects') IS NULL THEN
        RAISE WARNING 'storage.objects not found; skipping storage policies.';
        RETURN;
    END IF;

    DROP POLICY IF EXISTS answer_sheets_no_anon_access ON storage.objects;
    CREATE POLICY answer_sheets_no_anon_access
        ON storage.objects
        FOR SELECT
        TO anon, authenticated
        USING (false);

    DROP POLICY IF EXISTS answer_sheets_no_client_writes ON storage.objects;
    CREATE POLICY answer_sheets_no_client_writes
        ON storage.objects
        FOR INSERT
        TO anon, authenticated
        WITH CHECK (false);

    DROP POLICY IF EXISTS answer_sheets_no_client_updates ON storage.objects;
    CREATE POLICY answer_sheets_no_client_updates
        ON storage.objects
        FOR UPDATE
        TO anon, authenticated
        USING (false);

    -- Phase 4: the original scanned document must never be overwritten. The
    -- application never deletes an original, and no browser client may
    -- either.
    DROP POLICY IF EXISTS answer_sheets_no_client_deletes ON storage.objects;
    CREATE POLICY answer_sheets_no_client_deletes
        ON storage.objects
        FOR DELETE
        TO anon, authenticated
        USING (false);
END $$;

-- A COMMENT here would be nice, and is not possible: `storage.objects`
-- belongs to Supabase, and `COMMENT ON` requires ownership. The policies
-- above are what matter; the explanation lives in this file instead.
--
-- Answer sheets live in the private answer-sheets bucket. Browser clients
-- are denied by policy; the backend reaches them with the service-role key
-- after checking the caller's college and role. the backend reaches them with the service-role key after checking the caller''s college and role.';

INSERT INTO schema_migrations (version, description)
VALUES ('0011', 'Private answer-sheet bucket and deny-by-default storage policies (Supabase)')
ON CONFLICT (version) DO NOTHING;
