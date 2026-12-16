-- Safety fixes that keep the existing gates:
-- the worker still has to set jobpilot.actor before a pipeline submit,
-- submit_audit stays immutable for the life of the account,
-- and users still cannot write the shared catalog or the queue directly.

-- Resume objects are "{user id}/{file}". ".." , encoding, and extra segments
-- used to satisfy the old "starts with the user id" check.
alter table public.resumes drop constraint if exists resumes_path_owner;
alter table public.resumes drop constraint if exists resumes_path_safe;
alter table public.resumes
  add constraint resumes_path_safe check (
    storage_path ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[A-Za-z0-9][A-Za-z0-9._-]*$'
    and storage_path like user_id::text || '/%'
    and position('..' in storage_path) = 0
    and storage_path !~ '[\\%?#[:space:][:cntrl:]]'
  );

-- One active key per user. A finished key can be inserted again.
-- System jobs (null user_id) keep their own active-key uniqueness.
alter table public.work_queue drop constraint if exists work_queue_idempotency_key_key;

create unique index if not exists work_queue_active_user_key_idx
  on public.work_queue (user_id, idempotency_key)
  where status in ('queued', 'running') and user_id is not null;

create unique index if not exists work_queue_active_system_key_idx
  on public.work_queue (idempotency_key)
  where status in ('queued', 'running') and user_id is null;

create index if not exists work_queue_user_key_idx
  on public.work_queue (user_id, idempotency_key);

-- Shared across worker processes. The browser cannot read or write it.
create table if not exists public.api_rate_limits (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null,
  created_at timestamptz not null default now()
);

create index if not exists api_rate_limits_lookup_idx
  on public.api_rate_limits (user_id, kind, created_at desc);

alter table public.api_rate_limits enable row level security;
revoke all on table public.api_rate_limits from public, anon, authenticated;
revoke all on sequence public.api_rate_limits_id_seq from public, anon, authenticated;

create or replace function public.guard_application()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  actor text := coalesce(nullif(current_setting('jobpilot.actor', true), ''), 'user');
  end_user boolean := current_user in ('authenticated', 'anon');
  entering_submit boolean;
begin
  if tg_op = 'UPDATE' and new.user_id is distinct from old.user_id then
    raise exception 'cannot reassign an application';
  end if;

  if end_user and tg_op = 'INSERT' then
    if new.source is distinct from 'manual' then
      raise exception 'only the worker can create a pipeline application';
    end if;
    if new.status in ('approved', 'submit_unconfirmed', 'prepared', 'needs_you', 'matched') then
      raise exception 'that status is set by the worker';
    end if;
    new.validation_ok := null;
    new.review := '{}'::jsonb;
    new.apply_result := null;
    new.resume_md := null;
    new.summary := null;
    new.ats := null;
    new.submitted_at := null;
    new.violations := '[]'::jsonb;
    new.rejected_drafts := '[]'::jsonb;
    new.bullet_ids := '[]'::jsonb;
    new.used_fallback := null;
  end if;

  if end_user and tg_op = 'UPDATE' then
    if new.source is distinct from old.source
       or new.job_id is distinct from old.job_id
       or new.company is distinct from old.company
       or new.title is distinct from old.title
       or new.resume_md is distinct from old.resume_md
       or new.summary is distinct from old.summary
       or new.ats is distinct from old.ats
       or new.review is distinct from old.review
       or new.apply_result is distinct from old.apply_result
       or new.submitted_at is distinct from old.submitted_at
       or new.violations is distinct from old.violations
       or new.rejected_drafts is distinct from old.rejected_drafts
       or new.used_fallback is distinct from old.used_fallback
       or new.bullet_ids is distinct from old.bullet_ids
       or new.answers is distinct from old.answers
       or (old.source = 'pipeline' and new.url is distinct from old.url) then
      raise exception 'cannot change worker-owned application fields';
    end if;
    -- A cover edit and an approval cannot land together. The edit clears
    -- validation and drops an approval back to prepared in this same statement,
    -- so a stale validation_ok cannot approve the new text.
    if new.cover_note is distinct from old.cover_note then
      new.validation_ok := false;
      if new.status = 'approved' then
        new.status := case when old.status = 'approved' then 'prepared' else old.status end;
      end if;
    elsif new.validation_ok is distinct from old.validation_ok then
      raise exception 'cannot change validation';
    end if;
    if new.status = 'approved' and old.status is distinct from 'approved' then
      if old.status is distinct from 'prepared'
         or new.validation_ok is not true
         or old.source is distinct from 'pipeline' then
        raise exception 'approval requires a validated prepared pipeline application';
      end if;
    end if;
  end if;

  if tg_op = 'INSERT' then
    entering_submit := new.status in ('submitted', 'submit_unconfirmed');
  else
    entering_submit := new.status in ('submitted', 'submit_unconfirmed')
      and old.status is distinct from new.status;
  end if;

  -- A signed-in user stays a user even if they set jobpilot.actor.
  -- The worker connection is the table owner and still has to set the flag,
  -- because that connection is autocommit and the flag must be session-scoped.
  if entering_submit
     and new.source is distinct from 'manual'
     and (
       actor is distinct from 'worker'
       or current_user in ('authenticated', 'anon')
     ) then
    raise exception 'only the apply worker can mark a pipeline application submitted';
  end if;
  if new.status = 'submit_unconfirmed'
     and current_user in ('authenticated', 'anon')
     and (tg_op = 'INSERT' or old.status is distinct from 'submit_unconfirmed') then
    raise exception 'only the apply worker can mark a pipeline application submitted';
  end if;

  new.updated_at = now();
  return new;
end;
$$;

create or replace function public.guard_standing()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if tg_op = 'UPDATE' and new.user_id is distinct from old.user_id then
    raise exception 'cannot reassign standing answers';
  end if;
  if current_user in ('authenticated', 'anon') then
    if tg_op = 'INSERT' then
      new.sensitive_ciphertext := null;
    elsif new.sensitive_ciphertext is distinct from old.sensitive_ciphertext then
      raise exception 'sensitive answers are written by the worker';
    end if;
  end if;
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists standing_guard on public.standing_answers;
create trigger standing_guard
  before insert or update on public.standing_answers
  for each row execute function public.guard_standing();

-- Account deletion may remove the audit. A person cannot edit or delete it
-- while the account still exists. The cascade from auth.users is the other path.
create or replace function public.protect_submit_audit()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if tg_op = 'DELETE' and (
    current_setting('jobpilot.deleting_account', true) = '1'
    or not exists (select 1 from auth.users where id = old.user_id)
  ) then
    return old;
  end if;
  raise exception 'submit_audit is immutable';
end;
$$;

create or replace function public.enqueue_work(
  p_kind text,
  p_payload jsonb,
  p_idempotency_key text
) returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
  recent integer;
  existing uuid;
  new_id uuid;
  allowed text[] := array[
    'refresh',
    'extract_resume',
    'prepare_application',
    'apply',
    'revalidate_application',
    'replan_application'
  ];
begin
  if uid is null then
    raise exception 'not authenticated' using errcode = '28000';
  end if;
  if p_kind is null or not (p_kind = any (allowed)) then
    raise exception 'unsupported work kind';
  end if;
  if p_idempotency_key is null
     or length(p_idempotency_key) < 8
     or length(p_idempotency_key) > 200
     or p_idempotency_key !~ '^[A-Za-z0-9:._-]+$' then
    raise exception 'invalid idempotency key';
  end if;
  if p_payload is null then
    p_payload := '{}'::jsonb;
  end if;
  if octet_length(p_payload::text) > 16000 then
    raise exception 'payload too large';
  end if;
  p_payload := p_payload - 'user_id' - 'html';

  -- Active keys are per user. A done or failed row does not block a redo.
  select id into existing
  from public.work_queue
  where user_id = uid
    and idempotency_key = p_idempotency_key
    and status in ('queued', 'running');
  if existing is not null then
    return existing;
  end if;

  select count(*) into recent
  from public.work_queue
  where user_id = uid
    and created_at > now() - interval '1 hour';
  if recent >= 60 then
    raise exception 'rate limit exceeded';
  end if;

  insert into public.work_queue (kind, user_id, payload, idempotency_key)
  values (p_kind, uid, p_payload, p_idempotency_key)
  returning id into new_id;
  return new_id;
exception
  when unique_violation then
    select id into existing
    from public.work_queue
    where user_id = uid
      and idempotency_key = p_idempotency_key
      and status in ('queued', 'running');
    if existing is null then
      raise;
    end if;
    return existing;
end;
$$;

create or replace function public.delete_my_account()
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
begin
  if uid is null then
    raise exception 'not authenticated';
  end if;
  if exists (select 1 from pg_namespace where nspname = 'storage') then
    delete from storage.objects
    where bucket_id in ('resumes', 'documents')
      and name like uid::text || '/%';
  end if;
  -- Lets the immutability trigger release this user's audit rows in this transaction.
  perform set_config('jobpilot.deleting_account', '1', true);
  delete from auth.users where id = uid;
end;
$$;

revoke all on function public.enqueue_work(text, jsonb, text) from public;
grant execute on function public.enqueue_work(text, jsonb, text) to authenticated;
revoke all on function public.delete_my_account() from public;
grant execute on function public.delete_my_account() to authenticated;

revoke insert, update on public.applications from authenticated;
grant insert (
  user_id, company, title, url, notes, status, source
) on public.applications to authenticated;
grant update (
  cover_note, notes, status, url
) on public.applications to authenticated;

revoke insert, update on public.standing_answers from authenticated;
grant insert (
  user_id, links, notice_period, relocate, pronouns, years_experience,
  current_company, current_title, work_from_office_ok
) on public.standing_answers to authenticated;
grant update (
  links, notice_period, relocate, pronouns, years_experience,
  current_company, current_title, work_from_office_ok
) on public.standing_answers to authenticated;
