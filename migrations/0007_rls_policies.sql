-- ---------------------------------------------------------------------------
-- 0007_rls_policies.sql - Row Level Security and the immutable audit trail
--
-- Defence in depth. The application already scopes every query by college_id
-- (app/api/deps.py), and the API tests prove it. These policies make the
-- database enforce the same boundary, so a missed WHERE clause in future code,
-- or a direct psql session on the application role, cannot read across
-- colleges.
--
-- HOW THE TENANT IS SUPPLIED
--   The application connects as a role subject to RLS and sets a per-session
--   GUC before running tenant queries:
--
--       SET LOCAL app.current_college_id = '<uuid>';
--       SET LOCAL app.current_role_name  = 'teacher';
--
--   With no GUC set, current_setting(..., true) returns NULL and every policy
--   below evaluates false: a connection that forgets to identify its tenant
--   sees nothing, rather than seeing everything. That is the safe direction to
--   fail. A super admin session sets app.current_role_name='super_admin',
--   which the policies honour for cross-college administration.
--
-- NOTE ON SUPABASE
--   If this schema is deployed on Supabase, replace the GUC predicates with
--   auth.jwt() lookups (for example
--   (auth.jwt() -> 'app_metadata' ->> 'college_id')::uuid) so the tenant comes
--   from the verified JWT instead of a session variable. The table list and
--   the intent are unchanged.
-- ---------------------------------------------------------------------------

BEGIN;

-- Roles are a fixed part of the authorisation model, unlike the workflow
-- statuses, so they are worth constraining in the database.
ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role;
ALTER TABLE users ADD CONSTRAINT ck_users_role CHECK (
    role IN ('super_admin', 'college_admin', 'exam_coordinator',
             'teacher', 'student')
);

-- --------------------------------------------------------------- helpers

CREATE OR REPLACE FUNCTION app_current_college_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.current_college_id', true), '')::uuid;
$$;

-- The login lookup runs before a tenant is known: an email address does not
-- say which college it belongs to. app/db/session.py :: authenticating_scope
-- opens this window around that one query and closes it again.
CREATE OR REPLACE FUNCTION app_is_authenticating() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(current_setting('app.authenticating', true) = 'on', false);
$$;

CREATE OR REPLACE FUNCTION app_is_super_admin() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        current_setting('app.current_role_name', true) = 'super_admin',
        false
    );
$$;

COMMENT ON FUNCTION app_current_college_id() IS 'The tenant for the current session, or NULL. NULL makes every tenant policy evaluate false, so an unidentified session reads nothing.';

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
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        -- FORCE applies the policy to the table owner too; without it the
        -- owner bypasses RLS and the protection is theatre in any deployment
        -- where the app connects as the owner.
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($f$
            CREATE POLICY tenant_isolation ON %I
            USING (college_id = app_current_college_id()
                   OR app_is_super_admin())
            WITH CHECK (college_id = app_current_college_id()
                        OR app_is_super_admin())
        $f$, t);
    END LOOP;
END $$;

-- colleges and users are scoped on their own identity column.
ALTER TABLE colleges ENABLE ROW LEVEL SECURITY;
ALTER TABLE colleges FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON colleges;
CREATE POLICY tenant_isolation ON colleges
    USING (id = app_current_college_id() OR app_is_super_admin()
           OR app_is_authenticating())
    WITH CHECK (app_is_super_admin());

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON users;
CREATE POLICY tenant_isolation ON users
    USING (college_id = app_current_college_id()
           OR app_is_super_admin()
           -- Platform-level super admins have no college.
           OR (college_id IS NULL AND app_is_super_admin())
           -- The sign-in lookup, and only that.
           OR app_is_authenticating())
    WITH CHECK (college_id = app_current_college_id() OR app_is_super_admin());

-- ------------------------------------------------- immutable audit trail

-- audit_logs and ai_usage_logs are evidence. Append is allowed; rewriting
-- history is not, for anyone, including the owner.
DROP POLICY IF EXISTS audit_append_only ON audit_logs;
CREATE POLICY audit_append_only ON audit_logs
    FOR INSERT WITH CHECK (
        college_id = app_current_college_id() OR app_is_super_admin()
    );

CREATE OR REPLACE FUNCTION reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION
        'table % is append-only: % is not permitted',
        TG_TABLE_NAME, TG_OP
        USING HINT = 'Correct a record by appending a new row, not by '
                     'editing or deleting the existing one.';
END $$;

DROP TRIGGER IF EXISTS audit_logs_no_mutation ON audit_logs;
CREATE TRIGGER audit_logs_no_mutation
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();

DROP TRIGGER IF EXISTS ai_usage_logs_no_mutation ON ai_usage_logs;
CREATE TRIGGER ai_usage_logs_no_mutation
    BEFORE UPDATE OR DELETE ON ai_usage_logs
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();

-- Published results are a declared outcome. Revocation sets revoked_at on the
-- row (keeping the record), so a hard DELETE is never correct.
DROP TRIGGER IF EXISTS result_publications_no_delete ON result_publications;
CREATE TRIGGER result_publications_no_delete
    BEFORE DELETE ON result_publications
    FOR EACH ROW EXECUTE FUNCTION reject_mutation();

-- ------------------------------------------------------ search indexes

CREATE INDEX IF NOT EXISTS ix_students_roll_trgm
    ON students USING gin (roll_number gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_students_name_trgm
    ON students USING gin (full_name gin_trgm_ops);

-- Only one publication may be active per examination. A partial unique index
-- states that in the schema rather than relying on the service layer to check.
CREATE UNIQUE INDEX IF NOT EXISTS uq_result_publications_active
    ON result_publications (examination_id)
    WHERE is_active;

-- Only one current evaluation per answer, for the same reason.
CREATE UNIQUE INDEX IF NOT EXISTS uq_evaluations_current_per_answer
    ON evaluations (student_answer_id)
    WHERE is_current;

INSERT INTO schema_migrations (version, description)
VALUES ('0007', 'Row Level Security, append-only audit trail, search indexes')
ON CONFLICT (version) DO NOTHING;

COMMIT;
