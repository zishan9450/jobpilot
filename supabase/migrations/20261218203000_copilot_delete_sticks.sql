-- Deleting a copilot must stick, including the last one.
-- Apply this migration before or after the web release. Until it runs, existing
-- accounts are not seeded and /copilots shows an empty state instead of
-- recreating a copilot on every visit.
--
-- ensure_default_copilot() used to insert a preferences-based copilot whenever
-- the user had zero rows. The copilots page called it on every render, so a
-- successful DELETE was undone by the next load.
--
-- The one-time seed is recorded on profiles.default_copilot_seeded. Creating a
-- copilot sets the flag. Deleting copilots does not clear it.

alter table public.profiles
  add column if not exists default_copilot_seeded boolean not null default false;

comment on column public.profiles.default_copilot_seeded is
  'True after the one-time preferences seed or the first copilot insert. Intentional deletes leave this true.';

-- A signed-in user still cannot retarget copilot_id. ON DELETE SET NULL and
-- detach_copilot_references() are nested trigger updates and must pass: a
-- direct UPDATE runs at pg_trigger_depth() = 1, a referential action does not.
create or replace function public.guard_application_copilot()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if tg_op = 'UPDATE'
     and pg_trigger_depth() = 1
     and current_user in ('authenticated', 'anon')
     and new.copilot_id is distinct from old.copilot_id then
    raise exception 'cannot change worker-owned application fields';
  end if;
  return new;
end;
$$;

-- authenticated cannot UPDATE copilot_id or user_job_matches, so the FK action
-- ON DELETE SET NULL fails for a signed-in delete and the applications guard
-- would reject that UPDATE anyway. Clear the links first as the table owner.
create or replace function public.detach_copilot_references()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  update public.applications
    set copilot_id = null
    where copilot_id = old.id;
  update public.user_job_matches
    set copilot_id = null
    where copilot_id = old.id;
  return old;
end;
$$;

revoke all on function public.detach_copilot_references() from public;
grant execute on function public.detach_copilot_references() to authenticated, service_role;

drop trigger if exists copilots_detach_references on public.copilots;
create trigger copilots_detach_references
  before delete on public.copilots
  for each row execute function public.detach_copilot_references();

create or replace function public.mark_copilot_seeded()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  update public.profiles
    set default_copilot_seeded = true
    where user_id = new.user_id
      and default_copilot_seeded is distinct from true;
  return new;
end;
$$;

revoke all on function public.mark_copilot_seeded() from public;
grant execute on function public.mark_copilot_seeded() to authenticated, service_role;

drop trigger if exists copilots_mark_seeded on public.copilots;
create trigger copilots_mark_seeded
  after insert on public.copilots
  for each row execute function public.mark_copilot_seeded();

-- Internal seed. Not granted to authenticated; ensure_default_copilot() is the gate.
create or replace function public.seed_default_copilot_for(target uuid)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  existing uuid;
  seeded boolean := false;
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
  if target is null then
    raise exception 'not authenticated';
  end if;
  if current_user in ('authenticated', 'anon') and auth.uid() is distinct from target then
    raise exception 'not authenticated';
  end if;

  perform pg_advisory_xact_lock(hashtext('jobpilot.seed_default_copilot'), hashtext(target::text));

  select default_copilot_seeded into seeded
  from public.profiles
  where user_id = target;

  select id into existing
  from public.copilots
  where user_id = target
  order by created_at
  limit 1;

  if coalesce(seeded, false) then
    return existing;
  end if;

  if existing is not null then
    update public.profiles
      set default_copilot_seeded = true
      where user_id = target
        and default_copilot_seeded is distinct from true;
    return existing;
  end if;

  select * into pref from public.preferences where user_id = target;
  has_pref := found;
  select * into prof from public.profiles where user_id = target;
  has_prof := found;
  select * into standing from public.standing_answers where user_id = target;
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
    target,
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

  update public.profiles
    set default_copilot_seeded = true
    where user_id = target
      and default_copilot_seeded is distinct from true;
  return new_id;
end;
$$;

revoke all on function public.seed_default_copilot_for(uuid) from public, anon, authenticated;

drop function if exists public.ensure_default_copilot();

create function public.ensure_default_copilot()
returns uuid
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
  return public.seed_default_copilot_for(uid);
end;
$$;

revoke all on function public.ensure_default_copilot() from public;
grant execute on function public.ensure_default_copilot() to authenticated;

-- Accounts that already have a copilot must not be seeded again after they delete it.
update public.profiles as profile
set default_copilot_seeded = true
where profile.default_copilot_seeded = false
  and exists (
    select 1 from public.copilots as copilot where copilot.user_id = profile.user_id
  );

-- One-time seed for finished accounts that have never had a copilot.
do $$
declare
  uid uuid;
begin
  for uid in
    select profile.user_id
    from public.profiles as profile
    where profile.onboarding_step = 'done'
      and profile.default_copilot_seeded = false
  loop
    perform public.seed_default_copilot_for(uid);
  end loop;
end $$;
