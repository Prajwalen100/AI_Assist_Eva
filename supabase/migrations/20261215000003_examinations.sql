-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0003_examinations.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0003_examinations.sql - Examinations, questions and rubrics
--
-- examination_documents and marking_rubrics are append-only: a re-upload or
-- a rubric change adds a version, it never replaces one, so an evaluation
-- can always be traced to the exact rubric text it was produced against.
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

-- ------------------------------------------------------------------------
-- examinations

CREATE TABLE IF NOT EXISTS examinations (
	college_id UUID NOT NULL, 
	department_id UUID NOT NULL, 
	subject_id UUID NOT NULL, 
	created_by UUID NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	title_hindi VARCHAR(255), 
	description TEXT, 
	semester INTEGER NOT NULL, 
	academic_year VARCHAR(16), 
	exam_date TIMESTAMP WITH TIME ZONE, 
	duration_minutes INTEGER, 
	maximum_marks FLOAT NOT NULL, 
	passing_marks FLOAT, 
	required_question_count INTEGER, 
	status VARCHAR(32) NOT NULL, 
	approved_by UUID, 
	approved_at TIMESTAMP WITH TIME ZONE, 
	approved_config_version INTEGER NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_examinations_max_marks_positive CHECK (maximum_marks > 0), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(department_id) REFERENCES departments (id) ON DELETE RESTRICT, 
	FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT, 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE RESTRICT, 
	FOREIGN KEY(approved_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_examinations_college_id ON examinations (college_id);

CREATE INDEX IF NOT EXISTS ix_examinations_college_status ON examinations (college_id, status);

CREATE INDEX IF NOT EXISTS ix_examinations_status ON examinations (status);

CREATE INDEX IF NOT EXISTS ix_examinations_subject_id ON examinations (subject_id);

-- ------------------------------------------------------------------------
-- examination_documents

CREATE TABLE IF NOT EXISTS examination_documents (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	uploaded_by UUID NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	version INTEGER NOT NULL, 
	file_name VARCHAR(512) NOT NULL, 
	storage_key VARCHAR(1024) NOT NULL, 
	content_type VARCHAR(128) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	checksum_sha256 VARCHAR(64) NOT NULL, 
	page_count INTEGER, 
	extracted_text TEXT, 
	extraction_metadata JSONB NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(uploaded_by) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS ix_exam_documents_exam_kind ON examination_documents (examination_id, kind);

CREATE INDEX IF NOT EXISTS ix_examination_documents_checksum_sha256 ON examination_documents (checksum_sha256);

CREATE INDEX IF NOT EXISTS ix_examination_documents_college_id ON examination_documents (college_id);

-- ------------------------------------------------------------------------
-- questions

CREATE TABLE IF NOT EXISTS questions (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	parent_question_id UUID, 
	question_number VARCHAR(32) NOT NULL, 
	display_order INTEGER NOT NULL, 
	question_type VARCHAR(32) NOT NULL, 
	question_text TEXT NOT NULL, 
	question_text_hindi TEXT, 
	maximum_marks FLOAT NOT NULL, 
	is_optional BOOLEAN NOT NULL, 
	option_group VARCHAR(32), 
	choose_count INTEGER, 
	expected_word_count INTEGER, 
	model_answer TEXT, 
	expected_concepts JSONB NOT NULL, 
	acceptable_alternatives JSONB NOT NULL, 
	is_teacher_verified BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_questions_exam_number UNIQUE (examination_id, question_number), 
	CONSTRAINT ck_questions_max_marks_nonneg CHECK (maximum_marks >= 0), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(parent_question_id) REFERENCES questions (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_questions_college_id ON questions (college_id);

CREATE INDEX IF NOT EXISTS ix_questions_exam_order ON questions (examination_id, display_order);

CREATE INDEX IF NOT EXISTS ix_questions_option_group ON questions (option_group);

CREATE INDEX IF NOT EXISTS ix_questions_parent_question_id ON questions (parent_question_id);

-- ------------------------------------------------------------------------
-- marking_rubrics

CREATE TABLE IF NOT EXISTS marking_rubrics (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	question_id UUID NOT NULL, 
	version INTEGER NOT NULL, 
	is_current BOOLEAN NOT NULL, 
	total_marks FLOAT NOT NULL, 
	criteria JSONB NOT NULL, 
	negative_marking_rules JSONB NOT NULL, 
	evaluation_guidance TEXT, 
	approved_by UUID, 
	approved_at TIMESTAMP WITH TIME ZONE, 
	content_hash VARCHAR(64) NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_rubrics_question_version UNIQUE (question_id, version), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE, 
	FOREIGN KEY(approved_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_marking_rubrics_college_id ON marking_rubrics (college_id);

CREATE INDEX IF NOT EXISTS ix_marking_rubrics_content_hash ON marking_rubrics (content_hash);

CREATE INDEX IF NOT EXISTS ix_marking_rubrics_examination_id ON marking_rubrics (examination_id);

CREATE INDEX IF NOT EXISTS ix_rubrics_question_current ON marking_rubrics (question_id, is_current);

INSERT INTO schema_migrations (version, description)
VALUES ('0003', 'Examinations, questions and rubrics')
ON CONFLICT (version) DO NOTHING;
