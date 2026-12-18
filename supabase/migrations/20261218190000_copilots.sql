-- Per-role copilots. Existing preferences stay the fallback until a row exists.
-- Apply this file before relying on the copilot wizard or worker claims.

create table if not exists public.copilots (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  name text not null,
  status text not null default 'draft' check (status in ('draft', 'active', 'paused')),
  remote_enabled boolean not null default true,
  remote_regions text[] not null default array['Worldwide']::text[],
  onsite_enabled boolean not null default true,
  onsite_locations text[] not null default '{}',
  job_types text[] not null default array['fulltime']::text[],
  search_method text not null default 'keywords',
  job_titles text[] not null default '{}',
  job_match_enabled boolean not null default true,
  match_level text not null default 'high' check (match_level in ('high', 'higher', 'highest')),
  seniority_levels text[] not null default '{}',
  time_zones text[] not null default '{}',
  include_flexible_timezone boolean not null default true,
  industries text[] not null default '{}',
  languages text[] not null default '{}',
  include_keywords text[] not null default '{}',
  exclude_keywords text[] not null default '{}',
  exclude_companies text[] not null default '{}',
  resume_path text,
  resume_filename text,
  cover_letter_mode text not null default 'tailored' check (cover_letter_mode in ('tailored', 'generic')),
  cover_letter_path text,
  screening_overrides jsonb not null default '{}'::jsonb,
  apply_mode text not null default 'full_auto' check (apply_mode in ('manual_review', 'full_auto')),
  writing_style text not null default '',
  daily_application_cap integer not null default 20 check (daily_application_cap between 1 and 50),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists copilots_user_status_idx on public.copilots (user_id, status);

alter table public.applications
  add column if not exists copilot_id uuid references public.copilots (id) on delete set null;

alter table public.user_job_matches
  add column if not exists copilot_id uuid references public.copilots (id) on delete set null;

create index if not exists applications_copilot_id_idx on public.applications (copilot_id);
create index if not exists matches_copilot_id_idx on public.user_job_matches (copilot_id);

drop trigger if exists copilots_set_updated_at on public.copilots;
create trigger copilots_set_updated_at
  before update on public.copilots
  for each row execute function public.set_updated_at();

alter table public.copilots enable row level security;

drop policy if exists copilots_select on public.copilots;
create policy copilots_select on public.copilots
  for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists copilots_insert on public.copilots;
create policy copilots_insert on public.copilots
  for insert to authenticated
  with check ((select auth.uid()) = user_id);

drop policy if exists copilots_update on public.copilots;
create policy copilots_update on public.copilots
  for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

drop policy if exists copilots_delete on public.copilots;
create policy copilots_delete on public.copilots
  for delete to authenticated
  using ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.copilots to authenticated;
grant all on public.copilots to service_role;

-- A signed-in user can edit their own application status, not which copilot claimed it.
create or replace function public.guard_application_copilot()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if tg_op = 'UPDATE'
     and current_user in ('authenticated', 'anon')
     and new.copilot_id is distinct from old.copilot_id then
    raise exception 'cannot change worker-owned application fields';
  end if;
  return new;
end;
$$;

drop trigger if exists applications_copilot_guard on public.applications;
create trigger applications_copilot_guard
  before update on public.applications
  for each row execute function public.guard_application_copilot();

create or replace function public.ensure_default_copilot()
returns uuid
language plpgsql
security invoker
set search_path = public
as $$
declare
  uid uuid := auth.uid();
  existing uuid;
  pref public.preferences%rowtype;
  prof public.profiles%rowtype;
  standing public.standing_answers%rowtype;
  has_pref boolean := false;
  has_prof boolean := false;
  has_standing boolean := false;
  titles text[];
  places text[];
  copilot_name text;
  new_id uuid;
  remote_on boolean := true;
  onsite_on boolean := true;
  regions text[] := array['Worldwide']::text[];
  mode text := 'manual_review';
  level text := 'high';
  linkedin text := '';
begin
  if uid is null then
    raise exception 'not authenticated';
  end if;
  select id into existing from public.copilots where user_id = uid order by created_at limit 1;
  if existing is not null then
    return existing;
  end if;

  select * into pref from public.preferences where user_id = uid;
  has_pref := found;
  select * into prof from public.profiles where user_id = uid;
  has_prof := found;
  select * into standing from public.standing_answers where user_id = uid;
  has_standing := found;

  titles := case when has_pref then coalesce(pref.titles, '{}') else '{}' end;
  places := case when has_pref then coalesce(pref.locations, '{}') else '{}' end;
  copilot_name := case
    when coalesce(array_length(titles, 1), 0) > 0 then titles[1] || ' Copilot'
    else 'My Copilot'
  end;

  if has_pref and pref.remote = 'remote' then
    remote_on := true;
    onsite_on := false;
  elsif has_pref and pref.remote = 'onsite' then
    remote_on := false;
    onsite_on := true;
    regions := '{}';
  elsif has_pref and pref.remote = 'hybrid' then
    remote_on := true;
    onsite_on := true;
  end if;

  if has_pref and coalesce(pref.auto_submit, false) then
    mode := 'full_auto';
  end if;
  if has_pref and (
    coalesce(pref.auto_submit_min_label, 'partial') = 'strong'
    or coalesce(pref.auto_submit_min_score, 0.55) >= 0.75
  ) then
    level := 'highest';
  elsif has_pref and coalesce(pref.auto_submit_min_score, 0.55) >= 0.65 then
    level := 'higher';
  end if;

  if has_prof and prof.links ? 'linkedin' then
    linkedin := coalesce(prof.links->>'linkedin', '');
  end if;

  insert into public.copilots (
    user_id, name, status,
    remote_enabled, remote_regions, onsite_enabled, onsite_locations,
    job_types, search_method, job_titles,
    job_match_enabled, match_level, seniority_levels, exclude_companies,
    apply_mode, daily_application_cap, screening_overrides
  ) values (
    uid,
    copilot_name,
    case when has_prof and prof.onboarding_step = 'done' then 'active' else 'draft' end,
    remote_on,
    regions,
    onsite_on,
    places,
    array['fulltime']::text[],
    'keywords',
    titles,
    true,
    level,
    case when has_pref then coalesce(pref.seniority, '{}') else '{}' end,
    case when has_pref then coalesce(pref.exclude_companies, '{}') else '{}' end,
    mode,
    case when has_pref then least(greatest(coalesce(pref.daily_application_cap, 20), 1), 50) else 20 end,
    jsonb_strip_nulls(jsonb_build_object(
      'phone', case when has_prof then nullif(prof.phone, '') else null end,
      'current_title', case when has_standing then nullif(standing.current_title, '') else null end,
      'notice_period', case when has_standing then nullif(standing.notice_period, '') else null end,
      'linkedin_url', nullif(linkedin, '')
    ))
  )
  returning id into new_id;
  return new_id;
end;
$$;

revoke all on function public.ensure_default_copilot() from public;
grant execute on function public.ensure_default_copilot() to authenticated;
