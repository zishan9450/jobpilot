-- Allow the inbox to queue a replan after an answer is saved.
-- The rest of enqueue_work is unchanged: auth, idempotency, payload size,
-- stripping user_id and html, and the 60-per-hour limit.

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

revoke all on function public.enqueue_work(text, jsonb, text) from public;
grant execute on function public.enqueue_work(text, jsonb, text) to authenticated;
