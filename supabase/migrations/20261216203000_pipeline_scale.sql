-- Scale discovery and auto-submit. Forward-only. Does not rewrite stored scores.
-- auto_submit_strong_only stays. When it is true, the worker still requires a strong label.

alter table public.preferences
  add column if not exists auto_submit_min_label text not null default 'partial';

alter table public.preferences
  drop constraint if exists preferences_auto_submit_min_label_check;

alter table public.preferences
  add constraint preferences_auto_submit_min_label_check
  check (auto_submit_min_label in ('strong', 'partial'));

update public.preferences
set auto_submit_min_label = 'strong'
where auto_submit_strong_only
  and auto_submit_min_label is distinct from 'strong';

alter table public.preferences
  add column if not exists timezone text not null default 'Asia/Kolkata';

alter table public.preferences
  drop constraint if exists preferences_timezone_check;

alter table public.preferences
  add constraint preferences_timezone_check
  check (timezone ~ '^[A-Za-z0-9_+/.-]{1,64}$');

alter table public.job_sources
  add column if not exists last_fetched_at timestamptz,
  add column if not exists http_etag text,
  add column if not exists http_modified text;

alter table public.jobs
  add column if not exists apply_url_key text;

create index if not exists jobs_apply_url_key_idx
  on public.jobs (apply_url_key)
  where apply_url_key is not null and apply_url_key <> '';

-- Daily rollup for a nightly digest. One row per UTC day per user.
-- discovered is the global count of jobs first seen that day, repeated on every
-- user row for that day. A day with discoveries and no user activity has one
-- row whose user_id is null.
-- matched_strong / matched_partial / matched_reject / matched_other count
-- user_job_matches scored that day. matched_by_label repeats those four counts.
-- prepared counts pipeline applications created that day.
-- submitted counts applications that are submitted or submit_unconfirmed,
-- dated by submitted_at (or updated_at when submitted_at is null).
-- held counts needs_you rows touched that day. held_by_reason maps the stored
-- hold reason (or notes, or "unspecified") to that count.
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
  where status in ('submitted', 'submit_unconfirmed')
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
  'UTC daily pipeline counts for the service role. See ARCHITECTURE.md for each column.';
