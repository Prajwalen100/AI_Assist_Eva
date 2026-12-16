-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   supabase/overrides/0007_rls.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- Row Level Security and the immutable audit trail  (SUPABASE)
--
-- Same intent as the portable migrations/0007_rls_policies.sql, with three
-- Supabase-specific changes.
--
-- 1. THE TENANT CAN COME FROM EITHER OF TWO PLACES.
--    This platform authenticates with its own JWTs (PyJWT) and talks to
--    PostgreSQL directly, so it supplies the tenant as a transaction-scoped
--    setting:
--
--        SET LOCAL app.current_college_id = '<uuid>';
--        SET LOCAL app.current_role_name  = 'teacher';
--
--    A request arriving through PostgREST (the Supabase auto-API) instead
--    carries a verified Supabase JWT, and the tenant lives in its claims. The
--    helpers below read the setting first and fall back to the JWT, so the
--    same policies hold on both paths and adopting Supabase Auth later needs
--    no policy rewrite.
--
-- 2. THE TRIGRAM OPERATOR CLASS IS RESOLVED, NOT ASSUMED.
--    Supabase installs extensions into `extensions`, but a project that
--    already had pg_trgm keeps it wherever it was. The index statements below
--    look up where gin_trgm_ops actually lives.
--
-- 3. THESE POLICIES ARE ONLY AS GOOD AS THE ROLE THAT CONNECTS.
--    Supabase's `postgres` role has the BYPASSRLS attribute, and so does
--    `service_role`. A connection as either ignores every policy in this
--    file -- FORCE ROW LEVEL SECURITY removes the table-owner exemption, but
--    it does not override BYPASSRLS. Migration 0010 creates a dedicated
--    application role without that attribute, and `check_rls_enforced()`
--    below reports whether the role you are connected as is actually subject
--    to these policies. Run it after deploying.
-- ---------------------------------------------------------------------------

-- Roles are a fixed part of the authorisation model, unlike the workflow
-- statuses, so they are worth constraining in the database.
ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role;
ALTER TABLE users ADD CONSTRAINT ck_users_role CHECK (
    role IN ('super_admin', 'college_admin', 'exam_coordinator',
             'teacher', 'student')
);

-- --------------------------------------------------------------- helpers
--
-- `set search_path = ''` on every function: Supabase's own database linter
-- flags a mutable search_path as a privilege-escalation vector, and these
-- functions are referenced from security policies, which is exactly where it
-- would matter. Everything they touch is schema-qualified as a result.

CREATE OR REPLACE FUNCTION public.app_current_college_id() RETURNS uuid
LANGUAGE sql STABLE
SET search_path = ''
AS $$
    SELECT COALESCE(
        -- Set by this platform's own backend, per transaction.
        NULLIF(current_setting('app.current_college_id', true), '')::uuid,
        -- Set by PostgREST from a verified Supabase JWT, if one is present.
        NULLIF(
            current_setting('request.jwt.claims', true)::jsonb
                -> 'app_metadata' ->> 'college_id',
            ''
        )::uuid
    );
$$;

-- The login lookup runs before a tenant is known: an email address does not
-- say which college it belongs to. The backend opens this window around that
-- one query (app/db/session.py :: authenticating_scope) and closes it again.
-- It widens nothing else: only SELECT, and only on users and colleges.
CREATE OR REPLACE FUNCTION public.app_is_authenticating() RETURNS boolean
LANGUAGE sql STABLE
SET search_path = ''
AS $$
    SELECT COALESCE(current_setting('app.authenticating', true) = 'on', false);
$$;

CREATE OR REPLACE FUNCTION public.app_is_super_admin() RETURNS boolean
LANGUAGE sql STABLE
SET search_path = ''
AS $$
    SELECT COALESCE(
        current_setting('app.current_role_name', true) = 'super_admin',
        current_setting('request.jwt.claims', true)::jsonb
            -> 'app_metadata' ->> 'role' = 'super_admin',
        false
    );
$$;

COMMENT ON FUNCTION public.app_current_college_id() IS
    'The tenant for the current session, or NULL. Reads the app.current_college_id setting first, then the Supabase JWT claims. NULL makes every tenant policy evaluate false, so an unidentified session reads nothing.';

-- Does the role we are connected as actually obey the policies below?
CREATE OR REPLACE FUNCTION public.check_rls_enforced()
RETURNS TABLE (current_role_name text, bypasses_rls boolean, verdict text)
LANGUAGE sql STABLE
SET search_path = ''
AS $$
    SELECT
        r.rolname::text,
        r.rolbypassrls,
        CASE WHEN r.rolbypassrls
             THEN 'UNSAFE: this role bypasses RLS. Every tenant policy is '
                  'inert on this connection. Connect as the application role '
                  'created in migration 0010 instead.'
             ELSE 'OK: this role is subject to row level security.'
        END
    FROM pg_catalog.pg_roles r
    WHERE r.rolname = current_user;
$$;

COMMENT ON FUNCTION public.check_rls_enforced() IS
    'Post-deploy check. Supabase''s postgres and service_role both have BYPASSRLS; connecting as either makes the tenant policies decorative.';

-- ------------------------------------------------------- tenant policies

DO $$
DECLARE
    t text;
    tenant_tables text[] := ARRAY[
        'departments', 'subjects', 'students',
        'examinations', 'examination_documents', 'questions',
        'marking_rubrics',
        'answer_sheets', 'answer_pages', 'student_answers', 'answer_evidence',
        'evaluations', 'score_components', 'evaluation_reviews',
        'review_actions', 'result_publications',
        'ai_jobs', 'ai_usage_logs', 'audit_logs'
    ];
BEGIN
    FOREACH t IN ARRAY tenant_tables LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        -- FORCE applies the policy to the table owner too; without it the
        -- owner bypasses RLS and the protection is theatre in any deployment
        -- where the app connects as the owner.
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON public.%I', t);
        EXECUTE format($f$
            CREATE POLICY tenant_isolation ON public.%I
            USING (college_id = public.app_current_college_id()
                   OR public.app_is_super_admin())
            WITH CHECK (college_id = public.app_current_college_id()
                        OR public.app_is_super_admin())
        $f$, t);
    END LOOP;
END $$;

-- colleges and users are scoped on their own identity column.
ALTER TABLE public.colleges ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.colleges FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON public.colleges;
CREATE POLICY tenant_isolation ON public.colleges
    USING (id = public.app_current_college_id()
           OR public.app_is_super_admin()
           OR public.app_is_authenticating())
    WITH CHECK (public.app_is_super_admin());

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON public.users;
CREATE POLICY tenant_isolation ON public.users
    USING (college_id = public.app_current_college_id()
           OR public.app_is_super_admin()
           -- Platform-level super admins have no college.
           OR (college_id IS NULL AND public.app_is_super_admin())
           -- The sign-in lookup, and only that.
           OR public.app_is_authenticating())
    WITH CHECK (college_id = public.app_current_college_id()
                OR public.app_is_super_admin());

-- ------------------------------------------------- immutable audit trail

-- audit_logs and ai_usage_logs are evidence. Append is allowed; rewriting
-- history is not, for anyone, including the owner.
DROP POLICY IF EXISTS audit_append_only ON public.audit_logs;
CREATE POLICY audit_append_only ON public.audit_logs
    FOR INSERT WITH CHECK (
        college_id = public.app_current_college_id()
        OR public.app_is_super_admin()
    );

CREATE OR REPLACE FUNCTION public.reject_mutation() RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    RAISE EXCEPTION
        'table % is append-only: % is not permitted',
        TG_TABLE_NAME, TG_OP
        USING HINT = 'Correct a record by appending a new row, not by '
                     'editing or deleting the existing one.';
END $$;

DROP TRIGGER IF EXISTS audit_logs_no_mutation ON public.audit_logs;
CREATE TRIGGER audit_logs_no_mutation
    BEFORE UPDATE OR DELETE ON public.audit_logs
    FOR EACH ROW EXECUTE FUNCTION public.reject_mutation();

DROP TRIGGER IF EXISTS ai_usage_logs_no_mutation ON public.ai_usage_logs;
CREATE TRIGGER ai_usage_logs_no_mutation
    BEFORE UPDATE OR DELETE ON public.ai_usage_logs
    FOR EACH ROW EXECUTE FUNCTION public.reject_mutation();

-- Published results are a declared outcome. Revocation sets revoked_at on the
-- row (keeping the record), so a hard DELETE is never correct.
DROP TRIGGER IF EXISTS result_publications_no_delete ON public.result_publications;
CREATE TRIGGER result_publications_no_delete
    BEFORE DELETE ON public.result_publications
    FOR EACH ROW EXECUTE FUNCTION public.reject_mutation();

-- ------------------------------------------------------ search indexes
--
-- Built dynamically because gin_trgm_ops lives wherever pg_trgm was
-- installed: `extensions` on a project that followed 0001, but `public` on a
-- project that already had the extension.

DO $$
DECLARE
    trgm_schema text;
BEGIN
    SELECT n.nspname INTO trgm_schema
    FROM pg_catalog.pg_opclass o
    JOIN pg_catalog.pg_namespace n ON n.oid = o.opcnamespace
    WHERE o.opcname = 'gin_trgm_ops'
    LIMIT 1;

    IF trgm_schema IS NULL THEN
        RAISE WARNING 'pg_trgm is not installed; skipping the trigram search indexes. Student search will fall back to a sequential scan.';
        RETURN;
    END IF;

    EXECUTE format(
        'CREATE INDEX IF NOT EXISTS ix_students_roll_trgm '
        'ON public.students USING gin (roll_number %I.gin_trgm_ops)',
        trgm_schema);
    EXECUTE format(
        'CREATE INDEX IF NOT EXISTS ix_students_name_trgm '
        'ON public.students USING gin (full_name %I.gin_trgm_ops)',
        trgm_schema);
END $$;

-- Only one publication may be active per examination. A partial unique index
-- states that in the schema rather than relying on the service layer to check.
CREATE UNIQUE INDEX IF NOT EXISTS uq_result_publications_active
    ON public.result_publications (examination_id)
    WHERE is_active;

-- Only one current evaluation per answer, for the same reason.
CREATE UNIQUE INDEX IF NOT EXISTS uq_evaluations_current_per_answer
    ON public.evaluations (student_answer_id)
    WHERE is_current;

INSERT INTO schema_migrations (version, description)
VALUES ('0007', 'Row Level Security, append-only audit trail, search indexes (Supabase)')
ON CONFLICT (version) DO NOTHING;
