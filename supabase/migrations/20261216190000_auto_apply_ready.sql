-- Auto-apply settings for new rows only. Existing preference rows keep their
-- score, including the previous 0.70 default. SET DEFAULT does not rewrite them.

alter table public.preferences
  alter column auto_submit_min_score set default 0.65;

alter table public.preferences
  add column if not exists auto_submit_strong_only boolean not null default false,
  add column if not exists auto_submit_allow_llm_answers boolean not null default true;

alter table public.usage_monthly
  add column if not exists byo_tokens_in integer not null default 0,
  add column if not exists byo_llm_calls integer not null default 0;

-- Same enqueue_work as 20251216180000, plus evaluate and submit-all.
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
    'replan_application',
    'evaluate_application',
    'submit_eligible'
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

-- One active evaluation per application. A finished row does not block the next change.
create or replace function public.enqueue_apply_evaluations()
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
  rec record;
  existing uuid;
  queued integer := 0;
  key text;
begin
  if uid is null then
    raise exception 'not authenticated' using errcode = '28000';
  end if;
  for rec in
    select id
    from public.applications
    where user_id = uid
      and status in ('needs_you', 'prepared', 'approved')
    order by updated_at
    limit 40
  loop
    key := 'evaluate:' || rec.id::text;
    select id into existing
    from public.work_queue
    where user_id = uid
      and idempotency_key = key
      and status in ('queued', 'running');
    if existing is not null then
      continue;
    end if;
    insert into public.work_queue (kind, user_id, payload, idempotency_key)
    values (
      'evaluate_application',
      uid,
      jsonb_build_object('application_id', rec.id::text),
      key
    );
    queued := queued + 1;
  end loop;
  return queued;
end;
$$;

revoke all on function public.enqueue_work(text, jsonb, text) from public;
grant execute on function public.enqueue_work(text, jsonb, text) to authenticated;
revoke all on function public.enqueue_apply_evaluations() from public;
grant execute on function public.enqueue_apply_evaluations() to authenticated;
