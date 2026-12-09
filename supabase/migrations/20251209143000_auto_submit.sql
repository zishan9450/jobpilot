-- Standing answers, auto-submit policy, and an immutable submit audit.

alter table public.preferences
  add column if not exists auto_submit boolean not null default false,
  add column if not exists auto_submit_min_score numeric not null default 0.70,
  add column if not exists company_cooldown_days integer not null default 30,
  add column if not exists ats_allowlist text[] not null default '{greenhouse,ashby,lever}',
  add column if not exists pause_all boolean not null default false;

alter table public.preferences drop constraint if exists preferences_auto_submit_min_score_check;
alter table public.preferences
  add constraint preferences_auto_submit_min_score_check
  check (auto_submit_min_score >= 0 and auto_submit_min_score <= 1);

alter table public.preferences drop constraint if exists preferences_company_cooldown_days_check;
alter table public.preferences
  add constraint preferences_company_cooldown_days_check
  check (company_cooldown_days between 1 and 365);

alter table public.applications drop constraint if exists applications_status_check;
alter table public.applications
  add constraint applications_status_check
  check (status in (
    'matched', 'prepared', 'approved', 'submitted', 'submit_unconfirmed',
    'interviewing', 'offer', 'rejected', 'needs_you', 'manual', 'withdrawn'
  ));

create table if not exists public.standing_answers (
  user_id uuid primary key references auth.users (id) on delete cascade,
  links jsonb not null default '{}'::jsonb,
  notice_period text not null default '',
  relocate jsonb not null default '{}'::jsonb,
  pronouns text not null default '',
  years_experience text not null default '',
  sensitive_ciphertext text,
  updated_at timestamptz not null default now()
);

create table if not exists public.submit_audit (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  application_id uuid not null references public.applications (id) on delete cascade,
  job_id text,
  company text not null default '',
  title text not null default '',
  url text not null default '',
  submitted_at timestamptz not null default now(),
  fields jsonb not null default '[]'::jsonb,
  confirmation text not null default '',
  outcome text not null check (outcome in ('submitted', 'submit_unconfirmed')),
  created_at timestamptz not null default now(),
  unique (user_id, job_id)
);

create or replace function public.protect_submit_audit()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  raise exception 'submit_audit is immutable';
end;
$$;

drop trigger if exists submit_audit_immutable on public.submit_audit;
create trigger submit_audit_immutable
  before update or delete on public.submit_audit
  for each row execute function public.protect_submit_audit();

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
  if new.status in ('submitted', 'submit_unconfirmed')
     and actor is distinct from 'worker'
     and new.source is distinct from 'manual' then
    raise exception 'only the apply worker can mark a pipeline application submitted';
  end if;
  new.updated_at = now();
  return new;
end;
$$;

alter table public.standing_answers enable row level security;
alter table public.submit_audit enable row level security;

drop policy if exists standing_own on public.standing_answers;
create policy standing_own on public.standing_answers
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

drop policy if exists audit_read on public.submit_audit;
create policy audit_read on public.submit_audit
  for select to authenticated
  using (user_id = auth.uid());
