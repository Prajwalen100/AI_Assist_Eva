-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0008_seed_demo.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0008_seed_demo.sql - OPTIONAL demo data
--
-- NOT part of the standard migration run. The runner applies it only with
-- --with-demo-seed, and app/core/config.py refuses to start in production with
-- ALLOW_DEMO_SEED enabled, so demo accounts cannot reach a live deployment by
-- accident.
--
-- The hash below was produced by app.core.security.hash_password for the
-- literal string 'ChangeMe-Demo-123'. That function SHA-256-pre-hashes the
-- password before bcrypt (so multi-byte Devanagari passwords are not
-- silently truncated at bcrypt's 72-byte limit), which means a plain bcrypt
-- hash of the password would NOT verify here - regenerate it with that
-- function, never with a bare bcrypt call. It is published deliberately:
-- these are throwaway demonstration accounts, not credentials. Change or
-- delete them before the platform holds any real student data.
--
-- Everything here is realistic sample data for the two supported disciplines,
-- Sociology and Psychology. It seeds a college, users for every role,
-- departments, subjects and students - enough to click through the whole
-- workflow. It deliberately seeds NO examinations, answer sheets or
-- evaluations: those must be produced by the real pipeline, so that a demo
-- cannot show marks the system never actually computed.
-- ---------------------------------------------------------------------------

-- Guard: refuse to seed a database that already holds real colleges.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM colleges WHERE code <> 'DEMO-001') THEN
        RAISE EXCEPTION
            'refusing to seed: this database already contains colleges'
            USING HINT = 'The demo seed is for empty development databases only.';
    END IF;
END $$;

INSERT INTO colleges (id, name, code, city, state, university_affiliation,
                      contact_email, settings, is_active)
VALUES (
    '11111111-1111-4111-8111-111111111111',
    'Shri Vikram Mahavidyalaya',
    'DEMO-001',
    'Nagpur', 'Maharashtra',
    'Rashtrasant Tukadoji Maharaj Nagpur University',
    'office@demo-college.example',
    '{"locale": "hi-IN", "academic_year": "2026-27"}'::jsonb,
    true
)
ON CONFLICT (code) DO NOTHING;

-- One user per role. can_publish_results is granted only to the coordinator
-- and the admin: publishing is a deliberate, separate authority.
-- One account. The platform has one kind of user, so the demo has one way
-- in - and this address is the one the sign-in screen offers, so the two
-- cannot disagree and lock someone out of their own deployment.
INSERT INTO users (id, college_id, email, password_hash, full_name, role,
                   can_publish_results, is_active)
VALUES
    ('22222222-2222-4222-8222-000000000001',
     '11111111-1111-4111-8111-111111111111',
     'teacher@demo-college.example',
     '$2b$12$jJlzJzBmRkesvJS.82ZQuefr60FWkYMXPASNeh9Bt5gz0EWAm6sUO',
     'Dr. Sunita Pawar', 'teacher', true, true)
ON CONFLICT (email) DO NOTHING;

INSERT INTO departments (id, college_id, name, name_hindi, code, is_active)
VALUES
    ('33333333-3333-4333-8333-000000000001',
     '11111111-1111-4111-8111-111111111111',
     'Sociology', 'समाजशास्त्र विभाग', 'SOC', true),
    ('33333333-3333-4333-8333-000000000002',
     '11111111-1111-4111-8111-111111111111',
     'Psychology', 'मनोविज्ञान विभाग', 'PSY', true)
ON CONFLICT (college_id, code) DO NOTHING;

INSERT INTO subjects (id, college_id, department_id, name, name_hindi, code,
                      discipline, semester, is_active)
VALUES
    ('44444444-4444-4444-8444-000000000001',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000001',
     'Principles of Sociology', 'समाजशास्त्र के सिद्धांत',
     'SOC301', 'sociology', 3, true),
    ('44444444-4444-4444-8444-000000000002',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000001',
     'Indian Society', 'भारतीय समाज',
     'SOC302', 'sociology', 3, true),
    ('44444444-4444-4444-8444-000000000003',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000002',
     'Foundations of Psychology', 'मनोविज्ञान के आधार',
     'PSY301', 'psychology', 3, true),
    ('44444444-4444-4444-8444-000000000004',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000002',
     'Social Psychology', 'सामाजिक मनोविज्ञान',
     'PSY304', 'psychology', 3, true)
ON CONFLICT (college_id, code) DO NOTHING;

INSERT INTO students (id, college_id, department_id, roll_number, full_name,
                      full_name_hindi, semester, is_active)
VALUES
    ('55555555-5555-4555-8555-000000000001',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000001',
     'SOC2026001', 'Ankita Sharma', 'अंकिता शर्मा', 3, true),
    ('55555555-5555-4555-8555-000000000002',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000001',
     'SOC2026002', 'Rahul Verma', 'राहुल वर्मा', 3, true),
    ('55555555-5555-4555-8555-000000000003',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000001',
     'SOC2026003', 'Priya Nair', 'प्रिया नायर', 3, true),
    ('55555555-5555-4555-8555-000000000004',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000002',
     'PSY2026001', 'Imran Shaikh', 'इमरान शेख', 3, true),
    ('55555555-5555-4555-8555-000000000005',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-000000000002',
     'PSY2026002', 'Sneha Joshi', 'स्नेहा जोशी', 3, true)
ON CONFLICT (college_id, roll_number) DO NOTHING;

INSERT INTO schema_migrations (version, description)
VALUES ('0008', 'Optional demo seed (development only)')
ON CONFLICT (version) DO NOTHING;
