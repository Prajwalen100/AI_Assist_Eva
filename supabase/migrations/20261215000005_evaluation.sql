-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0005_evaluation.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0005_evaluation.sql - Evaluations, scores, reviews and publication
--
-- Evaluations are versioned (attempt, supersedes_id, is_current) rather than
-- updated in place, so the full history of every mark survives.
-- result_publications freezes a snapshot at publication.
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

-- ------------------------------------------------------------------------
-- evaluations

CREATE TABLE IF NOT EXISTS evaluations (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	student_answer_id UUID NOT NULL, 
	question_id UUID NOT NULL, 
	rubric_id UUID, 
	supersedes_id UUID, 
	created_by UUID, 
	attempt INTEGER NOT NULL, 
	source VARCHAR(32) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	is_current BOOLEAN NOT NULL, 
	maximum_marks FLOAT NOT NULL, 
	awarded_marks FLOAT NOT NULL, 
	strengths JSONB NOT NULL, 
	missing_concepts JSONB NOT NULL, 
	incorrect_concepts JSONB NOT NULL, 
	feedback_hindi TEXT, 
	feedback_english TEXT, 
	evaluation_confidence FLOAT, 
	manual_review_required BOOLEAN NOT NULL, 
	review_reasons JSONB NOT NULL, 
	model_id VARCHAR(128), 
	prompt_version VARCHAR(32), 
	rubric_version INTEGER, 
	ocr_confidence_at_evaluation FLOAT, 
	request_id VARCHAR(128), 
	raw_response JSONB NOT NULL, 
	validation_errors JSONB NOT NULL, 
	qc_performed BOOLEAN NOT NULL, 
	qc_agrees BOOLEAN, 
	qc_mark_delta FLOAT, 
	qc_notes TEXT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_evaluations_awarded_nonneg CHECK (awarded_marks >= 0), 
	CONSTRAINT ck_evaluations_awarded_within_max CHECK (awarded_marks <= maximum_marks), 
	CONSTRAINT ck_evaluations_confidence_unit CHECK (evaluation_confidence IS NULL OR (evaluation_confidence >= 0 AND evaluation_confidence <= 1)), 
	CONSTRAINT uq_evaluations_answer_attempt_source UNIQUE (student_answer_id, attempt, source), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(student_answer_id) REFERENCES student_answers (id) ON DELETE CASCADE, 
	FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE RESTRICT, 
	FOREIGN KEY(rubric_id) REFERENCES marking_rubrics (id) ON DELETE SET NULL, 
	FOREIGN KEY(supersedes_id) REFERENCES evaluations (id) ON DELETE SET NULL, 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_evaluations_answer_current ON evaluations (student_answer_id, is_current);

CREATE INDEX IF NOT EXISTS ix_evaluations_college_id ON evaluations (college_id);

CREATE INDEX IF NOT EXISTS ix_evaluations_college_status ON evaluations (college_id, status);

CREATE INDEX IF NOT EXISTS ix_evaluations_examination_id ON evaluations (examination_id);

CREATE INDEX IF NOT EXISTS ix_evaluations_prompt_version ON evaluations (prompt_version);

CREATE INDEX IF NOT EXISTS ix_evaluations_source ON evaluations (source);

CREATE INDEX IF NOT EXISTS ix_evaluations_status ON evaluations (status);

-- ------------------------------------------------------------------------
-- score_components

CREATE TABLE IF NOT EXISTS score_components (
	college_id UUID NOT NULL, 
	evaluation_id UUID NOT NULL, 
	sequence INTEGER NOT NULL, 
	criterion VARCHAR(255) NOT NULL, 
	maximum_marks FLOAT NOT NULL, 
	awarded_marks FLOAT NOT NULL, 
	evidence TEXT, 
	feedback TEXT, 
	teacher_awarded_marks FLOAT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_score_components_awarded_nonneg CHECK (awarded_marks >= 0), 
	CONSTRAINT ck_score_components_within_max CHECK (awarded_marks <= maximum_marks), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(evaluation_id) REFERENCES evaluations (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_score_components_college_id ON score_components (college_id);

CREATE INDEX IF NOT EXISTS ix_score_components_eval ON score_components (evaluation_id, sequence);

-- ------------------------------------------------------------------------
-- evaluation_reviews

CREATE TABLE IF NOT EXISTS evaluation_reviews (
	college_id UUID NOT NULL, 
	evaluation_id UUID NOT NULL, 
	answer_sheet_id UUID NOT NULL, 
	reviewer_id UUID NOT NULL, 
	decision VARCHAR(32) NOT NULL, 
	original_marks FLOAT, 
	final_marks FLOAT, 
	comment TEXT, 
	reviewed_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(evaluation_id) REFERENCES evaluations (id) ON DELETE CASCADE, 
	FOREIGN KEY(answer_sheet_id) REFERENCES answer_sheets (id) ON DELETE CASCADE, 
	FOREIGN KEY(reviewer_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS ix_evaluation_reviews_answer_sheet_id ON evaluation_reviews (answer_sheet_id);

CREATE INDEX IF NOT EXISTS ix_evaluation_reviews_college_decision ON evaluation_reviews (college_id, decision);

CREATE INDEX IF NOT EXISTS ix_evaluation_reviews_college_id ON evaluation_reviews (college_id);

CREATE INDEX IF NOT EXISTS ix_evaluation_reviews_evaluation_id ON evaluation_reviews (evaluation_id);

CREATE INDEX IF NOT EXISTS ix_evaluation_reviews_reviewer_id ON evaluation_reviews (reviewer_id);

-- ------------------------------------------------------------------------
-- review_actions

CREATE TABLE IF NOT EXISTS review_actions (
	college_id UUID NOT NULL, 
	evaluation_review_id UUID, 
	actor_id UUID NOT NULL, 
	action_type VARCHAR(32) NOT NULL, 
	marks_before FLOAT, 
	marks_after FLOAT, 
	note TEXT, 
	payload JSONB NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(evaluation_review_id) REFERENCES evaluation_reviews (id) ON DELETE CASCADE, 
	FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS ix_review_actions_action_type ON review_actions (action_type);

CREATE INDEX IF NOT EXISTS ix_review_actions_actor_id ON review_actions (actor_id);

CREATE INDEX IF NOT EXISTS ix_review_actions_college_id ON review_actions (college_id);

CREATE INDEX IF NOT EXISTS ix_review_actions_review_created ON review_actions (evaluation_review_id, created_at);

-- ------------------------------------------------------------------------
-- result_publications

CREATE TABLE IF NOT EXISTS result_publications (
	college_id UUID NOT NULL, 
	examination_id UUID NOT NULL, 
	published_by UUID NOT NULL, 
	version INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	sheets_published INTEGER NOT NULL, 
	notes TEXT, 
	snapshot JSONB NOT NULL, 
	revoked_at TIMESTAMP WITH TIME ZONE, 
	revoked_by UUID, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_result_pub_exam_version UNIQUE (examination_id, version), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(published_by) REFERENCES users (id) ON DELETE RESTRICT, 
	FOREIGN KEY(revoked_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_result_pub_college_active ON result_publications (college_id, is_active);

CREATE INDEX IF NOT EXISTS ix_result_publications_college_id ON result_publications (college_id);

CREATE INDEX IF NOT EXISTS ix_result_publications_examination_id ON result_publications (examination_id);

INSERT INTO schema_migrations (version, description)
VALUES ('0005', 'Evaluations, scores, reviews and publication')
ON CONFLICT (version) DO NOTHING;
