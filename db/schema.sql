-- Evalu: the whole database.
--
-- Six tables. Apply it to a Supabase project with `npm run schema`, or paste
-- it into the SQL editor. It is written to be re-runnable: every object is
-- created only if it is absent, so applying it twice changes nothing.
--
-- TENANCY
--   Every row that belongs to a college carries `college_id`, and every table
--   has Row Level Security switched on with a policy that compares it against
--   the `app.college_id` setting the application sets per transaction. A query
--   that forgets its own WHERE clause returns nothing instead of somebody
--   else's students.
--
--   RLS DOES NOT APPLY TO SUPERUSERS. Supabase's `postgres` role carries
--   BYPASSRLS, so connecting as it makes every policy below inert. Connect as
--   the `evalu_app` role created at the bottom of this file.
--
-- HISTORY
--   Marks are never overwritten. A teacher's amendment writes a new row in
--   `evaluations` pointing at the one it supersedes, so "what did the AI say
--   before the teacher changed it?" is always answerable - which is also the
--   data the calibration loop learns from.

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------- tenants

create table if not exists colleges (
  id          uuid primary key default gen_random_uuid(),
  name        text not null,
  code        text not null unique,
  created_at  timestamptz not null default now()
);

create table if not exists users (
  id             uuid primary key default gen_random_uuid(),
  college_id     uuid not null references colleges(id) on delete cascade,
  email          text not null unique,
  password_hash  text not null,
  full_name      text not null,
  -- The one capability that varies between accounts: everything else a
  -- teacher may do, every teacher may do.
  can_publish    boolean not null default true,
  is_active      boolean not null default true,
  last_login_at  timestamptz,
  created_at     timestamptz not null default now()
);

create index if not exists users_college_idx on users (college_id);

-- ------------------------------------------------------------------- work

-- One upload, from accepted to approved. Holds its own progress, so a run
-- survives a restart: the browser reconnects and carries on from the page it
-- had reached rather than starting the booklet again.
create table if not exists runs (
  id               uuid primary key default gen_random_uuid(),
  college_id       uuid not null references colleges(id) on delete cascade,
  created_by       uuid references users(id) on delete set null,
  title            text not null,
  -- extracting -> grading -> evaluated -> approved, or failed.
  status           text not null default 'extracting',
  combined         boolean not null default false,
  answer_key       text not null,
  answer_pages     integer not null default 1,
  question_key     text,
  question_pages   integer not null default 0,
  batch            integer not null default 0,
  extract_batches  integer not null default 0,
  total_units      integer not null default 0,
  completed_units  integer not null default 0,
  -- The transcription as it accumulates, batch by batch.
  extraction       jsonb not null default '{"questions": [], "answers": []}'::jsonb,
  warnings         jsonb not null default '[]'::jsonb,
  maximum_marks    numeric(7,2) not null default 0,
  approved_by      uuid references users(id) on delete set null,
  approved_at      timestamptz,
  created_at       timestamptz not null default now()
);

create index if not exists runs_college_created_idx on runs (college_id, created_at desc);

create table if not exists questions (
  id             uuid primary key default gen_random_uuid(),
  college_id     uuid not null references colleges(id) on delete cascade,
  run_id         uuid not null references runs(id) on delete cascade,
  number         text not null,
  display_order  integer not null default 0,
  text           text not null,
  maximum_marks  numeric(6,2) not null,
  -- The student's answer to this question, as transcribed. Kept beside the
  -- question because simple mode has exactly one script per run; a separate
  -- table would buy a join and nothing else.
  answer_text    text not null default '',
  answer_confidence  real,
  answer_language    text not null default 'unknown',
  is_attempted   boolean not null default false,
  is_illegible   boolean not null default false
);

create index if not exists questions_run_idx on questions (run_id, display_order);

create table if not exists evaluations (
  id             uuid primary key default gen_random_uuid(),
  college_id     uuid not null references colleges(id) on delete cascade,
  run_id         uuid not null references runs(id) on delete cascade,
  question_id    uuid not null references questions(id) on delete cascade,
  created_by     uuid references users(id) on delete set null,
  attempt        integer not null default 1,
  -- 'ai' or 'teacher'. A teacher row is the authority; an ai row is a proposal.
  source         text not null default 'ai',
  -- 'completed', 'needs_review' or 'failed'.
  status         text not null default 'completed',
  is_current     boolean not null default true,
  awarded_marks  numeric(6,2) not null default 0,
  maximum_marks  numeric(6,2) not null,
  feedback_hindi    text not null default '',
  feedback_english  text not null default '',
  confidence     real,
  needs_review   boolean not null default false,
  review_reason  text not null default '',
  model_id       text,
  prompt_version text,
  -- The points a complete answer had to make, and the words that earned each.
  points         jsonb not null default '[]'::jsonb,
  supersedes_id  uuid references evaluations(id) on delete set null,
  created_at     timestamptz not null default now()
);

-- One current mark per question, enforced by the database rather than by
-- remembering to clear the old flag.
create unique index if not exists evaluations_one_current_idx
  on evaluations (question_id) where is_current;
create index if not exists evaluations_run_idx on evaluations (run_id);
create index if not exists evaluations_corrections_idx
  on evaluations (college_id, created_at desc) where source = 'teacher';

-- ------------------------------------------------------------------ audit

create table if not exists audit_log (
  id          bigserial primary key,
  college_id  uuid references colleges(id) on delete cascade,
  actor_id    uuid references users(id) on delete set null,
  action      text not null,
  entity      text,
  entity_id   uuid,
  summary     text not null default '',
  before_state jsonb,
  after_state  jsonb,
  created_at  timestamptz not null default now()
);

create index if not exists audit_college_idx on audit_log (college_id, created_at desc);

-- -------------------------------------------------------------------- RLS

do $$
declare t text;
begin
  foreach t in array array['colleges','users','runs','questions','evaluations','audit_log'] loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists tenant_isolation on %I', t);
  end loop;

  -- A college sees itself; everything else is matched on college_id.
  execute $p$
    create policy tenant_isolation on colleges using (
      id::text = current_setting('app.college_id', true)
    )$p$;

  foreach t in array array['users','runs','questions','evaluations','audit_log'] loop
    execute format($p$
      create policy tenant_isolation on %I using (
        college_id::text = current_setting('app.college_id', true)
      ) with check (
        college_id::text = current_setting('app.college_id', true)
      )$p$, t);
  end loop;
end $$;

-- ------------------------------------------------------------------ sign-in
--
-- Signing in is the one lookup that happens BEFORE a tenant is known: an
-- email address does not say which college it belongs to, and the policies
-- above would therefore match no rows at all - nobody could ever sign in.
--
-- Rather than letting the application bypass row level security to solve it,
-- one SECURITY DEFINER function is the single exception, and it is a narrow
-- one: an exact-match lookup on one address, returning only the columns the
-- login handler needs. It cannot be used to list accounts or to search.

create or replace function public.user_for_sign_in(p_email text)
returns table (
  id uuid,
  college_id uuid,
  email text,
  password_hash text,
  full_name text,
  can_publish boolean,
  is_active boolean
)
language sql
security definer
set search_path = public
as $$
  select u.id, u.college_id, u.email, u.password_hash, u.full_name, u.can_publish, u.is_active
  from users u
  where lower(u.email) = lower(p_email)
$$;

revoke all on function public.user_for_sign_in(text) from public;

-- ----------------------------------------------------------------- storage
--
-- The bucket the uploaded scripts go into, created here so that applying the
-- schema is the whole of setting up a project. PRIVATE: an answer script is a
-- student's work, and a public bucket is a public URL away from anyone who
-- guesses a path. The service role key reads it, and that key never reaches
-- a browser.

do $$
begin
  if exists (select 1 from pg_namespace where nspname = 'storage') then
    insert into storage.buckets (id, name, public)
    values ('answer-sheets', 'answer-sheets', false)
    on conflict (id) do nothing;
  end if;
end $$;

-- ------------------------------------------------------- the application role
--
-- Create the role the application connects as, and grant it exactly what it
-- needs. It is NOT a superuser and does NOT carry BYPASSRLS, which is the
-- whole point: the policies above only protect a connection they apply to.
--
-- Set a password for it in the Supabase dashboard (Database -> Roles), then
-- use it in DATABASE_URL:
--   postgresql://evalu_app.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'evalu_app') then
    create role evalu_app with login noinherit;
  end if;
end $$;

grant usage on schema public to evalu_app;
grant select, insert, update, delete on all tables in schema public to evalu_app;
grant usage, select on all sequences in schema public to evalu_app;
alter default privileges in schema public
  grant select, insert, update, delete on tables to evalu_app;
alter default privileges in schema public grant usage, select on sequences to evalu_app;
grant execute on function public.user_for_sign_in(text) to evalu_app;
