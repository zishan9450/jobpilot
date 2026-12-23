-- Embedding refreshes must not look like a profile edit, and daily submit
-- counts include only confirmed submissions.
-- Idempotent: safe to apply more than once.

create or replace function public.set_profile_facts_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  -- Hourly score_user writes profile_facts.embedding. That is not a content
  -- change, so updated_at stays put and MAX_EVAL_ATTEMPTS is not reset.
  if tg_op = 'UPDATE'
     and new.embedding is distinct from old.embedding
     and new.user_id is not distinct from old.user_id
     and new.resume_id is not distinct from old.resume_id
     and new.skills is not distinct from old.skills
     and new.experience is not distinct from old.experience
     and new.projects is not distinct from old.projects
     and new.education is not distinct from old.education
     and new.locked is not distinct from old.locked
     and new.locked_at is not distinct from old.locked_at
     and new.extraction_status is not distinct from old.extraction_status
     and new.extraction_error is not distinct from old.extraction_error
     and new.source_text is not distinct from old.source_text
  then
    new.updated_at = old.updated_at;
    return new;
  end if;
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists facts_updated on public.profile_facts;
create trigger facts_updated before update on public.profile_facts
  for each row execute function public.set_profile_facts_updated_at();

create or replace view public.daily_pipeline_stats
with (security_invoker = true) as
with discovered as (
  select (discovered_at at time zone 'utc')::date as day,
         count(*)::bigint as discovered
  from public.jobs
  group by 1
),
scored as (
  select (scored_at at time zone 'utc')::date as day,
         user_id,
         count(*)::bigint as scored,
         count(*) filter (where label = 'strong')::bigint as matched_strong,
         count(*) filter (where label = 'partial')::bigint as matched_partial,
         count(*) filter (where label in ('reject', 'filtered'))::bigint as matched_reject,
         count(*) filter (where label not in ('strong', 'partial', 'reject', 'filtered'))::bigint as matched_other
  from public.user_job_matches
  group by 1, 2
),
prepared as (
  select (created_at at time zone 'utc')::date as day,
         user_id,
         count(*)::bigint as prepared
  from public.applications
  where source = 'pipeline'
  group by 1, 2
),
submitted as (
  select (coalesce(submitted_at, updated_at) at time zone 'utc')::date as day,
         user_id,
         count(*)::bigint as submitted
  from public.applications
  where status = 'submitted'
  group by 1, 2
),
held as (
  select (updated_at at time zone 'utc')::date as day,
         user_id,
         coalesce(nullif(review->>'hold_reason', ''), nullif(notes, ''), 'unspecified') as reason,
         count(*)::bigint as n
  from public.applications
  where status = 'needs_you'
  group by 1, 2, 3
),
held_agg as (
  select day,
         user_id,
         jsonb_object_agg(reason, n) as held_by_reason,
         sum(n)::bigint as held
  from held
  group by 1, 2
),
keys as (
  select day, user_id from scored
  union
  select day, user_id from prepared
  union
  select day, user_id from submitted
  union
  select day, user_id from held_agg
)
select
  k.day,
  k.user_id,
  coalesce(d.discovered, 0) as discovered,
  coalesce(s.scored, 0) as scored,
  coalesce(s.matched_strong, 0) as matched_strong,
  coalesce(s.matched_partial, 0) as matched_partial,
  coalesce(s.matched_reject, 0) as matched_reject,
  coalesce(s.matched_other, 0) as matched_other,
  jsonb_build_object(
    'strong', coalesce(s.matched_strong, 0),
    'partial', coalesce(s.matched_partial, 0),
    'reject', coalesce(s.matched_reject, 0),
    'other', coalesce(s.matched_other, 0)
  ) as matched_by_label,
  coalesce(p.prepared, 0) as prepared,
  coalesce(sub.submitted, 0) as submitted,
  coalesce(h.held, 0) as held,
  coalesce(h.held_by_reason, '{}'::jsonb) as held_by_reason
from keys k
left join discovered d on d.day = k.day
left join scored s on s.day = k.day and s.user_id = k.user_id
left join prepared p on p.day = k.day and p.user_id = k.user_id
left join submitted sub on sub.day = k.day and sub.user_id = k.user_id
left join held_agg h on h.day = k.day and h.user_id = k.user_id
union all
select
  d.day,
  null::uuid as user_id,
  d.discovered,
  0::bigint as scored,
  0::bigint as matched_strong,
  0::bigint as matched_partial,
  0::bigint as matched_reject,
  0::bigint as matched_other,
  jsonb_build_object('strong', 0, 'partial', 0, 'reject', 0, 'other', 0) as matched_by_label,
  0::bigint as prepared,
  0::bigint as submitted,
  0::bigint as held,
  '{}'::jsonb as held_by_reason
from discovered d
where not exists (select 1 from keys k where k.day = d.day);

revoke all on table public.daily_pipeline_stats from public;
revoke all on table public.daily_pipeline_stats from anon;
revoke all on table public.daily_pipeline_stats from authenticated;
grant select on table public.daily_pipeline_stats to service_role;

comment on view public.daily_pipeline_stats is
  'UTC daily pipeline counts for the service role. submitted counts confirmed submissions only.';
