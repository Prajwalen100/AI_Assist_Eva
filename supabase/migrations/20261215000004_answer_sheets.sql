-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0004_answer_sheets.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0004_answer_sheets.sql - Answer sheets, pages, answers and evidence
--
-- answer_pages.storage_key holds the untouched page render and
-- preprocessed_storage_key a derivative at a separate key - the original is
-- never overwritten. student_answers keeps raw OCR text and a teacher's
-- correction side by side.
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

-- ------------------------------------------------------------------------
-- answer_sheets

CREATE TABLE IF NOT EXISTS answer_sheets (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	student_id UUID NOT NULL, 
	uploaded_by UUID NOT NULL, 
	attempt_number INTEGER NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	original_file_name VARCHAR(512) NOT NULL, 
	storage_key VARCHAR(1024) NOT NULL, 
	content_type VARCHAR(128) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	checksum_sha256 VARCHAR(64) NOT NULL, 
	page_count INTEGER NOT NULL, 
	batch_id UUID, 
	total_awarded_marks FLOAT, 
	processing_error TEXT, 
	progress JSONB NOT NULL, 
	approved_by UUID, 
	approved_at TIMESTAMP WITH TIME ZONE, 
	teacher_remarks TEXT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_answer_sheets_exam_student_attempt UNIQUE (examination_id, student_id, attempt_number), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(student_id) REFERENCES students (id) ON DELETE RESTRICT, 
	FOREIGN KEY(uploaded_by) REFERENCES users (id) ON DELETE RESTRICT, 
	FOREIGN KEY(approved_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_batch_id ON answer_sheets (batch_id);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_checksum_sha256 ON answer_sheets (checksum_sha256);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_college_id ON answer_sheets (college_id);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_college_status ON answer_sheets (college_id, status);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_exam_status ON answer_sheets (examination_id, status);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_status ON answer_sheets (status);

CREATE INDEX IF NOT EXISTS ix_answer_sheets_student_id ON answer_sheets (student_id);

-- ------------------------------------------------------------------------
-- answer_pages

CREATE TABLE IF NOT EXISTS answer_pages (
	college_id UUID NOT NULL, 
	answer_sheet_id UUID NOT NULL, 
	page_number INTEGER NOT NULL, 
	storage_key VARCHAR(1024) NOT NULL, 
	preprocessed_storage_key VARCHAR(1024), 
	width INTEGER, 
	height INTEGER, 
	rotation_applied FLOAT NOT NULL, 
	preprocessing_metadata JSONB NOT NULL, 
	ocr_status VARCHAR(32) NOT NULL, 
	ocr_provider VARCHAR(64), 
	ocr_model VARCHAR(128), 
	ocr_raw_text TEXT, 
	ocr_confidence FLOAT, 
	ocr_regions JSONB NOT NULL, 
	ocr_metadata JSONB NOT NULL, 
	ocr_error TEXT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_answer_pages_sheet_page UNIQUE (answer_sheet_id, page_number), 
	CONSTRAINT ck_answer_pages_page_positive CHECK (page_number > 0), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(answer_sheet_id) REFERENCES answer_sheets (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_answer_pages_answer_sheet_id ON answer_pages (answer_sheet_id);

CREATE INDEX IF NOT EXISTS ix_answer_pages_college_id ON answer_pages (college_id);

CREATE INDEX IF NOT EXISTS ix_answer_pages_ocr_status ON answer_pages (ocr_status);

-- ------------------------------------------------------------------------
-- student_answers

CREATE TABLE IF NOT EXISTS student_answers (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	answer_sheet_id UUID NOT NULL, 
	question_id UUID NOT NULL, 
	ocr_text TEXT, 
	ocr_confidence FLOAT, 
	ocr_status VARCHAR(32) NOT NULL, 
	corrected_text TEXT, 
	corrected_by UUID, 
	corrected_at TIMESTAMP WITH TIME ZONE, 
	correction_note TEXT, 
	is_attempted BOOLEAN NOT NULL, 
	is_illegible BOOLEAN NOT NULL, 
	mapping_confirmed BOOLEAN NOT NULL, 
	mapping_confidence FLOAT, 
	word_count INTEGER, 
	counts_toward_total BOOLEAN NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_student_answers_sheet_q UNIQUE (answer_sheet_id, question_id), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(answer_sheet_id) REFERENCES answer_sheets (id) ON DELETE CASCADE, 
	FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE RESTRICT, 
	FOREIGN KEY(corrected_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_student_answers_answer_sheet_id ON student_answers (answer_sheet_id);

CREATE INDEX IF NOT EXISTS ix_student_answers_college_exam ON student_answers (college_id, examination_id);

CREATE INDEX IF NOT EXISTS ix_student_answers_college_id ON student_answers (college_id);

CREATE INDEX IF NOT EXISTS ix_student_answers_ocr_status ON student_answers (ocr_status);

CREATE INDEX IF NOT EXISTS ix_student_answers_question_id ON student_answers (question_id);

-- ------------------------------------------------------------------------
-- answer_evidence

CREATE TABLE IF NOT EXISTS answer_evidence (
	college_id UUID NOT NULL, 
	student_answer_id UUID NOT NULL, 
	answer_page_id UUID NOT NULL, 
	sequence INTEGER NOT NULL, 
	region_id VARCHAR(64), 
	text_snippet TEXT, 
	bbox_x FLOAT, 
	bbox_y FLOAT, 
	bbox_width FLOAT, 
	bbox_height FLOAT, 
	confidence FLOAT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(student_answer_id) REFERENCES student_answers (id) ON DELETE CASCADE, 
	FOREIGN KEY(answer_page_id) REFERENCES answer_pages (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_answer_evidence_answer ON answer_evidence (student_answer_id, sequence);

CREATE INDEX IF NOT EXISTS ix_answer_evidence_answer_page_id ON answer_evidence (answer_page_id);

CREATE INDEX IF NOT EXISTS ix_answer_evidence_college_id ON answer_evidence (college_id);

INSERT INTO schema_migrations (version, description)
VALUES ('0004', 'Answer sheets, pages, answers and evidence')
ON CONFLICT (version) DO NOTHING;
