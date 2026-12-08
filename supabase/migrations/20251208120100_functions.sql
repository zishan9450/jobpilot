-- Triggers, signup hook, enqueue, and account deletion.

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create trigger profiles_updated before update on public.profiles
  for each row execute function public.set_updated_at();
create trigger facts_updated before update on public.profile_facts
  for each row execute function public.set_updated_at();
create trigger preferences_updated before update on public.preferences
  for each row execute function public.set_updated_at();
create trigger answers_updated before update on public.answer_bank
  for each row execute function public.set_updated_at();
create trigger secrets_updated before update on public.user_secrets
  for each row execute function public.set_updated_at();

create or replace function public.guard_application()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  actor text := coalesce(nullif(current_setting('jobpilot.actor', true), ''), 'user');
begin
  if tg_op = 'UPDATE' and new.user_id is distinct from old.user_id then
    raise exception 'cannot reassign an application';
  end if;
  -- Pipeline rows become submitted only after the worker actually sends them.
  -- A manual row is the person's own record of an application they sent.
  if new.status = 'submitted'
     and actor is distinct from 'worker'
     and new.source is distinct from 'manual' then
    raise exception 'only the apply worker can mark a pipeline application submitted';
  end if;
  new.updated_at = now();
  return new;
end;
$$;

create or replace function public.log_application()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  actor text := coalesce(nullif(current_setting('jobpilot.actor', true), ''), 'user');
begin
  if tg_op = 'INSERT' then
    insert into public.application_events (user_id, application_id, from_status, to_status, actor)
    values (new.user_id, new.id, null, new.status, actor);
  elsif new.status is distinct from old.status then
    insert into public.application_events (user_id, application_id, from_status, to_status, actor, note)
    values (new.user_id, new.id, old.status, new.status, actor, coalesce(new.notes, ''));
  end if;
  return null;
end;
$$;

create trigger applications_guard
  before insert or update on public.applications
  for each row execute function public.guard_application();

create trigger applications_log
  after insert or update on public.applications
  for each row execute function public.log_application();

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (user_id, email, full_name)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data ->> 'full_name', '')
  )
  on conflict (user_id) do nothing;
  insert into public.preferences (user_id) values (new.id) on conflict (user_id) do nothing;
  insert into public.quota_limits (user_id) values (new.id) on conflict (user_id) do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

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
    'refresh', 'extract_resume', 'prepare_application', 'apply', 'revalidate_application'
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

  select id into existing
  from public.work_queue
  where idempotency_key = p_idempotency_key;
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
    where idempotency_key = p_idempotency_key;
    return existing;
end;
$$;

create or replace function public.dismiss_match(p_job_id text)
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
  update public.user_job_matches
  set status = 'dismissed'
  where user_id = uid and job_id = p_job_id;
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
  delete from auth.users where id = uid;
end;
$$;

revoke all on function public.enqueue_work(text, jsonb, text) from public;
revoke all on function public.dismiss_match(text) from public;
revoke all on function public.delete_my_account() from public;
grant execute on function public.enqueue_work(text, jsonb, text) to authenticated;
grant execute on function public.dismiss_match(text) to authenticated;
grant execute on function public.delete_my_account() to authenticated;
