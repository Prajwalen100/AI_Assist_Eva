-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0009_teaching_staff_only.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0009_teaching_staff_only.sql - One kind of account: a teacher.
--
-- The platform is for teaching staff. Super administrators, college
-- administrators, examination coordinators and student logins are gone; a
-- teacher (professor) account can do everything the workflow needs.
--
-- WHAT THIS DOES TO EXISTING ACCOUNTS
--   Staff accounts (super_admin, college_admin, exam_coordinator) become
--   teachers. They lose nothing: a teacher now holds every capability those
--   roles held, and `can_publish_results` is carried over as-is.
--
--   Student accounts are DEACTIVATED, not deleted and not converted. Turning
--   a student row into a teacher row would silently hand a student every
--   privilege in the system the moment somebody reactivated it, so the role
--   string is left alone and `is_active` is cleared. The row stays readable,
--   and the CHECK below still admits it.
--
--   Nothing is deleted. `students` (roll numbers, names, semesters) is a
--   different table and is untouched - answer sheets are matched against it,
--   so it is needed exactly as much as it was before.
--
-- WHY THE CHECK STILL ALLOWS 'student'
--   A constraint of `role = 'teacher'` would reject the deactivated rows
--   above and fail this migration on any real database. The application is
--   what enforces teacher-only: `is_sign_in_role()` refuses every other
--   value at sign-in, and there is no code path that creates one.
-- ---------------------------------------------------------------------------

-- Staff become teachers.
UPDATE users
   SET role = 'teacher'
 WHERE role IN ('super_admin', 'college_admin', 'exam_coordinator');

-- Student logins are closed. The row is kept so that audit rows and
-- `students.user_id` references still resolve.
UPDATE users
   SET is_active = false
 WHERE role = 'student';

ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role;
ALTER TABLE users ADD CONSTRAINT ck_users_role CHECK (
    -- 'student' is a historical value only: such rows are deactivated above
    -- and refused at sign-in. New accounts are always teachers.
    role IN ('teacher', 'student')
);

COMMENT ON COLUMN users.role IS 'Always ''teacher'' for any account that can sign in. ''student'' appears only on deactivated rows predating the teaching-staff-only change (migration 0009).';

INSERT INTO schema_migrations (version, description)
VALUES ('0009', 'Teaching staff only: one role, student and admin logins closed')
ON CONFLICT (version) DO NOTHING;
