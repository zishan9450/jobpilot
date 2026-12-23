-- Quick-Finish Queue and Chrome extension tokens.
-- Apply after merge with `supabase db push` (or the hosted SQL editor).
-- The Next server still holds no service-role key: token lookup and
-- Quick-Finish writes go through security definer functions.

create table if not exists public.extension_tokens (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  name text not null default 'Chrome extension',
  token_hash text not null,
  last_used_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  constraint extension_tokens_hash_format check (token_hash ~ '^[0-9a-f]{64}$'),
  constraint extension_tokens_name_len check (char_length(name) between 1 and 80)
);

create unique index if not exists extension_tokens_hash_uidx
  on public.extension_tokens (token_hash);

create index if not exists extension_tokens_user_idx
  on public.extension_tokens (user_id, created_at desc);

alter table public.extension_tokens enable row level security;

revoke all on public.extension_tokens from public, anon, authenticated;
grant select (id, user_id, name, last_used_at, revoked_at, created_at)
  on public.extension_tokens to authenticated;
grant insert (user_id, name, token_hash)
  on public.extension_tokens to authenticated;
grant update (name, revoked_at)
  on public.extension_tokens to authenticated;
grant delete on public.extension_tokens to authenticated;
grant all on public.extension_tokens to service_role;

drop policy if exists extension_tokens_own on public.extension_tokens;
create policy extension_tokens_own on public.extension_tokens
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create or replace function public.extension_token_user(p_token_hash text)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid;
begin
  if p_token_hash is null or p_token_hash !~ '^[0-9a-f]{64}$' then
    return null;
  end if;
  update public.extension_tokens
     set last_used_at = now()
   where token_hash = p_token_hash
     and revoked_at is null
  returning user_id into uid;
  return uid;
end;
$$;

create or replace function public.extension_resolve_user(p_token_hash text)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid;
begin
  if p_token_hash is not null and length(p_token_hash) > 0 then
    uid := public.extension_token_user(p_token_hash);
  else
    uid := auth.uid();
  end if;
  if uid is null then
    raise exception 'not authenticated' using errcode = '28000';
  end if;
  return uid;
end;
$$;

create or replace function public.quick_finish_apply_url(p_ats text, p_url text)
returns text
language sql
immutable
as $$
  select case
    when coalesce(p_url, '') = '' then ''
    when lower(coalesce(p_ats, '')) = 'ashby'
         and right(rtrim(p_url, '/'), 12) is distinct from '/application'
      then rtrim(p_url, '/') || '/application'
    when lower(coalesce(p_ats, '')) = 'lever'
         and right(rtrim(p_url, '/'), 6) is distinct from '/apply'
      then rtrim(p_url, '/') || '/apply'
    else p_url
  end;
$$;

create or replace function public.quick_finish_hold_reason(
  p_status text,
  p_hold text,
  p_challenge text
)
returns text
language sql
immutable
as $$
  select case
    when p_status = 'submit_unconfirmed' then 'unconfirmed'
    when lower(coalesce(p_hold, '') || ' ' || coalesce(p_challenge, '')) like '%captcha%' then 'captcha'
    when lower(coalesce(p_hold, '')) like '%unanswered%' then 'unanswered_field'
    when lower(coalesce(p_hold, '')) like '%confidence%' then 'low_confidence'
    when p_status = 'prepared' then 'ready'
    when p_status = 'needs_you' then coalesce(nullif(p_hold, ''), 'needs_you')
    else coalesce(nullif(p_hold, ''), p_status, 'ready')
  end;
$$;

create or replace function public.extension_queue(p_token_hash text default null)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := public.extension_resolve_user(p_token_hash);
  items jsonb;
  captcha_count integer;
  ready_count integer;
  unconfirmed_count integer;
begin
  select coalesce(jsonb_agg(item order by sort_captcha, sort_status, updated_at), '[]'::jsonb)
    into items
  from (
    select
      jsonb_build_object(
        'id', a.id,
        'company', coalesce(nullif(a.company, ''), j.company, ''),
        'title', coalesce(nullif(a.title, ''), j.title, ''),
        'url', coalesce(nullif(a.url, ''), j.url, ''),
        'apply_url', public.quick_finish_apply_url(
          coalesce(a.ats, j.source),
          coalesce(nullif(a.url, ''), j.url, '')
        ),
        'ats', coalesce(a.ats, j.source, ''),
        'source_type', coalesce(j.source, a.ats, ''),
        'status', a.status,
        'hold_reason', public.quick_finish_hold_reason(
          a.status,
          coalesce(a.review->>'hold_reason', a.notes, ''),
          coalesce(a.review->>'human_challenge', '')
        ),
        'hold_detail', coalesce(nullif(a.review->>'hold_reason', ''), a.notes, ''),
        'updated_at', a.updated_at
      ) as item,
      case
        when public.quick_finish_hold_reason(
          a.status,
          coalesce(a.review->>'hold_reason', a.notes, ''),
          coalesce(a.review->>'human_challenge', '')
        ) = 'captcha' then 0
        else 1
      end as sort_captcha,
      case a.status
        when 'needs_you' then 0
        when 'prepared' then 1
        when 'submit_unconfirmed' then 2
        else 3
      end as sort_status,
      a.updated_at
    from public.applications a
    left join public.jobs j on j.id = a.job_id
    where a.user_id = uid
      and a.status in ('needs_you', 'prepared', 'submit_unconfirmed')
  ) queued;

  select
    count(*) filter (
      where public.quick_finish_hold_reason(
        a.status,
        coalesce(a.review->>'hold_reason', a.notes, ''),
        coalesce(a.review->>'human_challenge', '')
      ) = 'captcha'
    ),
    count(*) filter (where a.status in ('needs_you', 'prepared')),
    count(*) filter (where a.status = 'submit_unconfirmed')
    into captcha_count, ready_count, unconfirmed_count
  from public.applications a
  where a.user_id = uid
    and a.status in ('needs_you', 'prepared', 'submit_unconfirmed');

  return jsonb_build_object(
    'items', items,
    'counts', jsonb_build_object(
      'total', jsonb_array_length(items),
      'captcha', captcha_count,
      'ready', ready_count,
      'unconfirmed', unconfirmed_count
    )
  );
end;
$$;

create or replace function public.extension_payload(
  p_application_id uuid,
  p_token_hash text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := public.extension_resolve_user(p_token_hash);
  app public.applications%rowtype;
  job public.jobs%rowtype;
  profile public.profiles%rowtype;
  standing public.standing_answers%rowtype;
  resume public.resumes%rowtype;
  links jsonb;
  answers jsonb;
  bank jsonb;
  fields jsonb;
begin
  select * into app
  from public.applications
  where id = p_application_id and user_id = uid;
  if not found then
    raise exception 'application not found' using errcode = 'P0002';
  end if;

  if app.job_id is not null then
    select * into job from public.jobs where id = app.job_id;
  end if;
  select * into profile from public.profiles where user_id = uid;
  select * into standing from public.standing_answers where user_id = uid;
  select * into resume
  from public.resumes
  where user_id = uid
  order by is_primary desc, created_at desc
  limit 1;

  links := coalesce(profile.links, '{}'::jsonb) || coalesce(standing.links, '{}'::jsonb);
  fields := coalesce(app.review->'fields', '[]'::jsonb);

  select coalesce(jsonb_agg(jsonb_build_object(
    'question', question,
    'answer', answer,
    'normalized', normalized
  ) order by updated_at desc), '[]'::jsonb)
    into bank
  from public.answer_bank
  where user_id = uid;

  answers := coalesce(app.answers, '[]'::jsonb);

  return jsonb_build_object(
    'application', jsonb_build_object(
      'id', app.id,
      'company', coalesce(nullif(app.company, ''), job.company, ''),
      'title', coalesce(nullif(app.title, ''), job.title, ''),
      'url', coalesce(nullif(app.url, ''), job.url, ''),
      'apply_url', public.quick_finish_apply_url(
        coalesce(app.ats, job.source),
        coalesce(nullif(app.url, ''), job.url, '')
      ),
      'ats', coalesce(app.ats, job.source, ''),
      'status', app.status,
      'cover_note', coalesce(app.cover_note, ''),
      'hold_reason', public.quick_finish_hold_reason(
        app.status,
        coalesce(app.review->>'hold_reason', app.notes, ''),
        coalesce(app.review->>'human_challenge', '')
      )
    ),
    'profile', jsonb_build_object(
      'full_name', coalesce(profile.full_name, ''),
      'first_name', split_part(coalesce(profile.full_name, ''), ' ', 1),
      'last_name', case
        when position(' ' in coalesce(profile.full_name, '')) = 0 then ''
        else btrim(substr(profile.full_name, position(' ' in profile.full_name) + 1))
      end,
      'email', coalesce(profile.email, ''),
      'phone', coalesce(profile.phone, ''),
      'location', coalesce(profile.location, ''),
      'linkedin_url', coalesce(links->>'linkedin', links->>'linkedin_url', ''),
      'github_url', coalesce(links->>'github', links->>'github_url', ''),
      'portfolio_url', coalesce(links->>'portfolio', links->>'portfolio_url', links->>'website', ''),
      'website', coalesce(links->>'website', links->>'portfolio', ''),
      'links', links
    ),
    'standing', jsonb_build_object(
      'notice_period', coalesce(standing.notice_period, ''),
      'pronouns', coalesce(standing.pronouns, ''),
      'years_experience', coalesce(standing.years_experience, ''),
      'current_company', coalesce(standing.current_company, ''),
      'current_title', coalesce(standing.current_title, ''),
      'work_from_office_ok', coalesce(standing.work_from_office_ok, ''),
      'relocate', coalesce(standing.relocate, '{}'::jsonb),
      'links', coalesce(standing.links, '{}'::jsonb)
    ),
    'fields', fields,
    'answers', answers,
    'answer_bank', bank,
    'resume', jsonb_build_object(
      'filename', coalesce(nullif(resume.filename, ''), 'resume.pdf'),
      'mime_type', 'application/pdf',
      'url', '/api/extension/applications/' || app.id::text || '/resume',
      'has_tailored', length(coalesce(app.resume_md, '')) > 0
    )
  );
end;
$$;

create or replace function public.extension_resume_source(
  p_application_id uuid,
  p_token_hash text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := public.extension_resolve_user(p_token_hash);
  app public.applications%rowtype;
  resume public.resumes%rowtype;
begin
  select * into app
  from public.applications
  where id = p_application_id and user_id = uid;
  if not found then
    raise exception 'application not found' using errcode = 'P0002';
  end if;
  select * into resume
  from public.resumes
  where user_id = uid
  order by is_primary desc, created_at desc
  limit 1;
  return jsonb_build_object(
    'user_id', uid,
    'resume_md', coalesce(app.resume_md, ''),
    'filename', coalesce(nullif(resume.filename, ''), 'resume.pdf'),
    'mime_type', coalesce(nullif(resume.mime_type, ''), 'application/pdf'),
    'storage_path', resume.storage_path,
    'extracted_text', coalesce(resume.extracted_text, '')
  );
end;
$$;

create or replace function public.complete_quick_finish(
  p_application_id uuid,
  p_outcome text,
  p_note text default '',
  p_confirmation_url text default '',
  p_token_hash text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := public.extension_resolve_user(p_token_hash);
  app public.applications%rowtype;
  next_status text;
  event_note text;
begin
  if p_outcome not in ('submitted', 'skipped') then
    raise exception 'outcome must be submitted or skipped';
  end if;

  select * into app
  from public.applications
  where id = p_application_id and user_id = uid
  for update;
  if not found then
    raise exception 'application not found' using errcode = 'P0002';
  end if;

  if app.status in ('submitted', 'interviewing', 'offer', 'rejected') and p_outcome = 'submitted' then
    return jsonb_build_object('id', app.id, 'status', app.status, 'unchanged', true);
  end if;

  perform set_config('jobpilot.actor', 'quick_finish', true);

  if p_outcome = 'submitted' then
    next_status := 'submitted';
    event_note := coalesce(nullif(p_note, ''), 'Marked submitted from Quick-Finish');
    if coalesce(p_confirmation_url, '') <> '' then
      event_note := event_note || ' · ' || p_confirmation_url;
    end if;
    update public.applications
       set status = next_status,
           submitted_at = coalesce(submitted_at, now()),
           notes = event_note,
           review = coalesce(review, '{}'::jsonb)
             || jsonb_build_object(
                  'quick_finish', jsonb_build_object(
                    'source', 'chrome_extension',
                    'outcome', 'submitted',
                    'confirmation_url', coalesce(p_confirmation_url, ''),
                    'at', now()
                  )
                )
             - 'hold_reason'
             - 'submit_claim'
     where id = app.id;

    if not exists (
      select 1 from public.submit_audit
      where user_id = uid
        and job_id = coalesce(app.job_id, app.id::text)
    ) then
      insert into public.submit_audit (
        user_id, application_id, job_id, company, title, url, fields, confirmation, outcome
      ) values (
        uid,
        app.id,
        coalesce(app.job_id, app.id::text),
        app.company,
        app.title,
        coalesce(nullif(p_confirmation_url, ''), app.url),
        coalesce(app.review->'fields', '[]'::jsonb),
        event_note,
        'submitted'
      );
    end if;
  else
    next_status := 'withdrawn';
    event_note := coalesce(nullif(p_note, ''), 'Skipped from Quick-Finish');
    update public.applications
       set status = next_status,
           notes = event_note,
           review = coalesce(review, '{}'::jsonb)
             || jsonb_build_object(
                  'quick_finish', jsonb_build_object(
                    'source', 'chrome_extension',
                    'outcome', 'skipped',
                    'at', now()
                  )
                )
     where id = app.id;
  end if;

  update public.work_queue
     set status = 'done',
         last_error = 'cancelled by quick-finish',
         locked_at = null,
         updated_at = now()
   where user_id = uid
     and kind = 'apply'
     and payload->>'application_id' = app.id::text
     and status in ('queued', 'running');

  return jsonb_build_object('id', app.id, 'status', next_status, 'outcome', p_outcome);
end;
$$;

-- Pipeline submits still belong to the worker. Quick-Finish is the other
-- allowed path: the person submitted in their own browser.
create or replace function public.guard_application()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  actor text := coalesce(nullif(current_setting('jobpilot.actor', true), ''), 'user');
  end_user boolean := current_user in ('authenticated', 'anon');
  entering_submit boolean;
  submit_actor boolean := actor in ('worker', 'quick_finish');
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

  if entering_submit
     and new.source is distinct from 'manual'
     and (
       not submit_actor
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

-- Timer and dashboard re-evaluation skip CAPTCHA holds. A person finishes
-- those in Quick-Finish, or retries them explicitly from the application page.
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
      and lower(coalesce(review->>'hold_reason', notes, '') || ' ' || coalesce(review->>'human_challenge', ''))
          not like '%captcha%'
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

revoke all on function public.extension_token_user(text) from public;
revoke all on function public.extension_resolve_user(text) from public;
revoke all on function public.extension_queue(text) from public;
revoke all on function public.extension_payload(uuid, text) from public;
revoke all on function public.extension_resume_source(uuid, text) from public;
revoke all on function public.complete_quick_finish(uuid, text, text, text, text) from public;
revoke all on function public.quick_finish_apply_url(text, text) from public;
revoke all on function public.quick_finish_hold_reason(text, text, text) from public;

grant execute on function public.extension_queue(text) to anon, authenticated;
grant execute on function public.extension_payload(uuid, text) to anon, authenticated;
grant execute on function public.extension_resume_source(uuid, text) to anon, authenticated;
grant execute on function public.complete_quick_finish(uuid, text, text, text, text) to anon, authenticated;
grant execute on function public.enqueue_apply_evaluations() to authenticated;

-- Token lookup stays internal. The queue functions call it as definer.
revoke all on function public.extension_token_user(text) from anon, authenticated;
revoke all on function public.extension_resolve_user(text) from anon, authenticated;
