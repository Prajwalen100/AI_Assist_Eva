-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0002_tenancy_identity.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0002_tenancy_identity.sql - Tenancy and identity
--
-- Colleges are the tenant boundary. Every other table in the schema carries
-- college_id and is constrained to it.
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

-- ------------------------------------------------------------------------
-- colleges

CREATE TABLE IF NOT EXISTS colleges (
	name VARCHAR(255) NOT NULL, 
	code VARCHAR(32) NOT NULL, 
	city VARCHAR(128), 
	state VARCHAR(128), 
	university_affiliation VARCHAR(255), 
	contact_email VARCHAR(255), 
	logo_path VARCHAR(512), 
	settings JSONB NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_colleges_code ON colleges (code);

-- ------------------------------------------------------------------------
-- users

CREATE TABLE IF NOT EXISTS users (
	college_id UUID, 
	email VARCHAR(255) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	full_name VARCHAR(255) NOT NULL, 
	role VARCHAR(32) NOT NULL, 
	phone VARCHAR(32), 
	is_active BOOLEAN NOT NULL, 
	can_publish_results BOOLEAN NOT NULL, 
	last_login_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_users_email UNIQUE (email), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_users_college_id ON users (college_id);

CREATE INDEX IF NOT EXISTS ix_users_college_role ON users (college_id, role);

CREATE INDEX IF NOT EXISTS ix_users_role ON users (role);

-- ------------------------------------------------------------------------
-- departments

CREATE TABLE IF NOT EXISTS departments (
	college_id UUID NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	name_hindi VARCHAR(255), 
	code VARCHAR(32) NOT NULL, 
	head_user_id UUID, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_departments_college_code UNIQUE (college_id, code), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(head_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_departments_college_id ON departments (college_id);

-- ------------------------------------------------------------------------
-- subjects

CREATE TABLE IF NOT EXISTS subjects (
	college_id UUID NOT NULL, 
	department_id UUID NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	name_hindi VARCHAR(255), 
	code VARCHAR(32) NOT NULL, 
	discipline VARCHAR(64) NOT NULL, 
	semester INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_subjects_college_code UNIQUE (college_id, code), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(department_id) REFERENCES departments (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_subjects_college_id ON subjects (college_id);

CREATE INDEX IF NOT EXISTS ix_subjects_department_id ON subjects (department_id);

-- ------------------------------------------------------------------------
-- students

CREATE TABLE IF NOT EXISTS students (
	college_id UUID NOT NULL, 
	department_id UUID NOT NULL, 
	user_id UUID, 
	roll_number VARCHAR(64) NOT NULL, 
	enrollment_number VARCHAR(64), 
	full_name VARCHAR(255) NOT NULL, 
	full_name_hindi VARCHAR(255), 
	semester INTEGER NOT NULL, 
	admission_year INTEGER, 
	date_of_birth DATE, 
	is_active BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_students_college_roll UNIQUE (college_id, roll_number), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(department_id) REFERENCES departments (id) ON DELETE CASCADE, 
	UNIQUE (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_students_college_dept ON students (college_id, department_id);

CREATE INDEX IF NOT EXISTS ix_students_college_id ON students (college_id);

CREATE INDEX IF NOT EXISTS ix_students_roll_number ON students (roll_number);

INSERT INTO schema_migrations (version, description)
VALUES ('0002', 'Tenancy and identity')
ON CONFLICT (version) DO NOTHING;
