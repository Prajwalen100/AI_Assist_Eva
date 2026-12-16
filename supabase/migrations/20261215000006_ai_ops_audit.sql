-- GENERATED FILE - do not edit.
--
-- Produced by backend/scripts/build_supabase_migrations.py from
--   migrations/0006_ai_ops_audit.sql
-- Edit that file and regenerate:
--   python backend/scripts/build_supabase_migrations.py
--
-- ---------------------------------------------------------------------------
-- 0006_ai_ops_audit.sql - Background jobs, AI usage and audit trail
--
-- ai_usage_logs records token counts and ESTIMATED cost per call, including
-- failed calls. audit_logs has no updated_at: it is append-only by
-- construction, and 0007 revokes UPDATE and DELETE.
--
-- GENERATED from the SQLAlchemy models by backend/scripts/generate_migrations.py.
-- Do not edit by hand: change the model and regenerate, so the schema and the
-- ORM cannot drift apart.
-- ---------------------------------------------------------------------------

-- ------------------------------------------------------------------------
-- ai_jobs

CREATE TABLE IF NOT EXISTS ai_jobs (
	college_id UUID, 
	examination_id UUID, 
	answer_sheet_id UUID, 
	parent_job_id UUID, 
	requested_by UUID, 
	job_type VARCHAR(32) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	target_type VARCHAR(32), 
	target_id UUID, 
	idempotency_key VARCHAR(255), 
	celery_task_id VARCHAR(128), 
	attempts INTEGER NOT NULL, 
	max_attempts INTEGER NOT NULL, 
	progress_percent INTEGER NOT NULL, 
	total_units INTEGER, 
	completed_units INTEGER NOT NULL, 
	failed_units INTEGER NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	duration_ms INTEGER, 
	timeout_seconds INTEGER, 
	next_retry_at TIMESTAMP WITH TIME ZONE, 
	error_code VARCHAR(64), 
	error_message TEXT, 
	payload JSONB NOT NULL, 
	result JSONB NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_ai_jobs_idempotency UNIQUE (idempotency_key), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE CASCADE, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE CASCADE, 
	FOREIGN KEY(answer_sheet_id) REFERENCES answer_sheets (id) ON DELETE CASCADE, 
	FOREIGN KEY(parent_job_id) REFERENCES ai_jobs (id) ON DELETE SET NULL, 
	FOREIGN KEY(requested_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_answer_sheet_id ON ai_jobs (answer_sheet_id);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_celery_task_id ON ai_jobs (celery_task_id);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_college_id ON ai_jobs (college_id);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_college_status ON ai_jobs (college_id, status);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_examination_id ON ai_jobs (examination_id);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_job_type ON ai_jobs (job_type);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_status ON ai_jobs (status);

CREATE INDEX IF NOT EXISTS ix_ai_jobs_target ON ai_jobs (target_type, target_id);

-- ------------------------------------------------------------------------
-- ai_usage_logs

CREATE TABLE IF NOT EXISTS ai_usage_logs (
	college_id UUID, 
	examination_id UUID, 
	evaluation_id UUID, 
	job_id UUID, 
	operation VARCHAR(32) NOT NULL, 
	provider VARCHAR(32) NOT NULL, 
	model_id VARCHAR(128) NOT NULL, 
	prompt_version VARCHAR(32), 
	request_id VARCHAR(128), 
	input_tokens INTEGER NOT NULL, 
	output_tokens INTEGER NOT NULL, 
	cache_read_tokens INTEGER NOT NULL, 
	cache_write_tokens INTEGER NOT NULL, 
	duration_ms INTEGER, 
	retry_count INTEGER NOT NULL, 
	stop_reason VARCHAR(32), 
	estimated_cost_usd FLOAT NOT NULL, 
	pricing_basis JSONB NOT NULL, 
	success BOOLEAN NOT NULL, 
	error_code VARCHAR(64), 
	error_message TEXT, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_ai_usage_input_nonneg CHECK (input_tokens >= 0), 
	CONSTRAINT ck_ai_usage_output_nonneg CHECK (output_tokens >= 0), 
	FOREIGN KEY(college_id) REFERENCES colleges (id) ON DELETE SET NULL, 
	FOREIGN KEY(examination_id) REFERENCES examinations (id) ON DELETE SET NULL, 
	FOREIGN KEY(evaluation_id) REFERENCES evaluations (id) ON DELETE SET NULL, 
	FOREIGN KEY(job_id) REFERENCES ai_jobs (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_ai_usage_college_created ON ai_usage_logs (college_id, created_at);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_college_id ON ai_usage_logs (college_id);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_evaluation_id ON ai_usage_logs (evaluation_id);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_examination_id ON ai_usage_logs (examination_id);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_model_id ON ai_usage_logs (model_id);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_operation ON ai_usage_logs (operation);

CREATE INDEX IF NOT EXISTS ix_ai_usage_logs_request_id ON ai_usage_logs (request_id);

CREATE INDEX IF NOT EXISTS ix_ai_usage_operation ON ai_usage_logs (operation, created_at);

-- ------------------------------------------------------------------------
-- audit_logs

CREATE TABLE IF NOT EXISTS audit_logs (
	college_id UUID, 
	actor_id UUID, 
	actor_email VARCHAR(255), 
	actor_role VARCHAR(32), 
	action VARCHAR(64) NOT NULL, 
	entity_type VARCHAR(64) NOT NULL, 
	entity_id UUID, 
	summary TEXT, 
	before_state JSONB NOT NULL, 
	after_state JSONB NOT NULL, 
	ip_address VARCHAR(64), 
	user_agent VARCHAR(512), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL DEFAULT gen_random_uuid(), 
	PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_audit_logs_action ON audit_logs (action);

CREATE INDEX IF NOT EXISTS ix_audit_logs_actor ON audit_logs (actor_id, created_at);

CREATE INDEX IF NOT EXISTS ix_audit_logs_college_created ON audit_logs (college_id, created_at);

CREATE INDEX IF NOT EXISTS ix_audit_logs_college_id ON audit_logs (college_id);

CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs (created_at);

CREATE INDEX IF NOT EXISTS ix_audit_logs_entity ON audit_logs (entity_type, entity_id);

INSERT INTO schema_migrations (version, description)
VALUES ('0006', 'Background jobs, AI usage and audit trail')
ON CONFLICT (version) DO NOTHING;
