-- ------------------------------------------------------------ creating accounts
--
-- Making an account for someone who has just arrived, whether they typed a
-- password or came back from Google.
--
-- This runs in the database, as one function, for three reasons:
--
--   it must work before any tenant is known, so it cannot go through the
--   row-level-security policies, which compare against app.college_id;
--
--   it must be atomic - a workspace without its first user, or a user
--   without a workspace, is worse than a failed sign-up;
--
--   two browsers submitting the same address at the same moment must end up
--   with one account, not two.
--
-- Safe to run more than once.

create or replace function public.register_user(
  p_email         text,
  p_password_hash text,
  p_full_name     text,
  p_college_code  text default null
)
returns table (
  id uuid, college_id uuid, email text, password_hash text,
  full_name text, can_publish boolean, is_active boolean,
  -- False when the address was already taken. The caller needs to know:
  -- handing back an existing account to whoever asks for it would be an
  -- account takeover with extra steps.
  created boolean
)
language plpgsql
security definer
set search_path = public
as $$
-- The returned columns are named `email`, `id` and so on, which would shadow
-- the table's own columns in the statements below; this says that a bare
-- name means the column.
#variable_conflict use_column
declare
  v_email   text := lower(trim(coalesce(p_email, '')));
  v_name    text := nullif(trim(coalesce(p_full_name, '')), '');
  v_code    text := nullif(trim(coalesce(p_college_code, '')), '');
  v_college uuid;
  v_made    uuid;
  v_user    uuid;
  v_created boolean := false;
begin
  if v_email = '' or coalesce(p_password_hash, '') = '' then
    return;
  end if;

  select u.college_id into v_college from users u where lower(u.email) = v_email;

  if v_college is null then
    if v_code is not null then
      -- Everyone joins one named workspace and shares its history.
      select c.id into v_college from colleges c where c.code = v_code;
      if v_college is null then
        return;  -- A workspace that does not exist is not one to join.
      end if;
    else
      -- No workspace named: this person gets their own, so one teacher's
      -- scripts are never another's to read.
      insert into colleges (name, code)
      values (
        coalesce(v_name, split_part(v_email, '@', 1)) || '''s workspace',
        'u-' || replace(gen_random_uuid()::text, '-', '')
      )
      returning colleges.id into v_college;
      v_made := v_college;
    end if;

    insert into users (college_id, email, password_hash, full_name)
    values (
      v_college, v_email, p_password_hash,
      coalesce(v_name, split_part(v_email, '@', 1))
    )
    on conflict (email) do nothing
    returning users.id into v_user;

    v_created := v_user is not null;

    -- Someone else got there first. Drop the workspace this call made, so a
    -- lost race leaves nothing behind, and fall through to their account.
    if not v_created and v_made is not null then
      delete from colleges c where c.id = v_made;
    end if;
  end if;

  return query
    select u.id, u.college_id, u.email, u.password_hash, u.full_name,
           u.can_publish, u.is_active, v_created
    from users u
    where lower(u.email) = v_email;
end;
$$;

-- Google has already proved who this is, so an address that is already here
-- is simply that person signing in again: no `created` flag to check.
create or replace function public.register_google_user(
  p_email        text,
  p_full_name    text,
  p_college_code text default null
)
returns table (
  id uuid, college_id uuid, email text, password_hash text,
  full_name text, can_publish boolean, is_active boolean
)
language sql
security definer
set search_path = public
as $$
  -- No password: this account signs in with Google. The column is not
  -- nullable on purpose - a row that can never match any password is safer
  -- than one that might match an empty string.
  select r.id, r.college_id, r.email, r.password_hash, r.full_name,
         r.can_publish, r.is_active
  from public.register_user(p_email, 'google', p_full_name, p_college_code) r
$$;

revoke all on function public.register_user(text, text, text, text) from public;
revoke all on function public.register_google_user(text, text, text) from public;

do $$
begin
  if exists (select 1 from pg_roles where rolname = 'evalu_app') then
    grant execute on function public.register_user(text, text, text, text) to evalu_app;
    grant execute on function public.register_google_user(text, text, text) to evalu_app;
  end if;
end $$;
