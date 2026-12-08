-- Row level security. The worker connects as the database owner and bypasses RLS.
-- authenticated never receives write grants on the shared catalog or the queue.

grant usage on schema public to authenticated, anon, service_role;
grant usage on schema auth to authenticated, anon, service_role;
grant execute on function auth.uid() to authenticated, anon, service_role;

grant select, insert, update, delete on all tables in schema public to authenticated;
grant all on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to authenticated, service_role;

revoke all on public.work_queue from authenticated, anon;
revoke all on public.user_secrets from authenticated, anon;
revoke all on public.scheduler_state from authenticated, anon;

revoke insert, update, delete on public.jobs from authenticated, anon;
revoke insert, update, delete on public.job_sources from authenticated, anon;
revoke insert, update, delete on public.user_job_matches from authenticated, anon;
revoke insert, update, delete on public.usage_monthly from authenticated, anon;
revoke insert, update, delete on public.quota_limits from authenticated, anon;
revoke insert, update, delete on public.application_events from authenticated, anon;
revoke insert, delete on public.pending_questions from authenticated, anon;
revoke insert, update, delete on public.browser_sessions from authenticated, anon;

alter table public.profiles enable row level security;
alter table public.resumes enable row level security;
alter table public.profile_facts enable row level security;
alter table public.preferences enable row level security;
alter table public.job_sources enable row level security;
alter table public.jobs enable row level security;
alter table public.user_job_matches enable row level security;
alter table public.applications enable row level security;
alter table public.application_events enable row level security;
alter table public.answer_bank enable row level security;
alter table public.pending_questions enable row level security;
alter table public.browser_sessions enable row level security;
alter table public.usage_monthly enable row level security;
alter table public.quota_limits enable row level security;
alter table public.user_secrets enable row level security;
alter table public.notifications enable row level security;
alter table public.work_queue enable row level security;
alter table public.scheduler_state enable row level security;

create policy profiles_own on public.profiles
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy resumes_own on public.resumes
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy facts_own on public.profile_facts
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy preferences_own on public.preferences
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy sources_read on public.job_sources
  for select to authenticated
  using (true);

create policy jobs_read on public.jobs
  for select to authenticated
  using (true);

create policy matches_read on public.user_job_matches
  for select to authenticated
  using (user_id = auth.uid());

create policy applications_own on public.applications
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy events_read on public.application_events
  for select to authenticated
  using (user_id = auth.uid());

create policy answers_own on public.answer_bank
  for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy pending_read on public.pending_questions
  for select to authenticated
  using (user_id = auth.uid());

create policy pending_update on public.pending_questions
  for update to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

create policy sessions_read on public.browser_sessions
  for select to authenticated
  using (user_id = auth.uid());

create policy usage_read on public.usage_monthly
  for select to authenticated
  using (user_id = auth.uid());

create policy quota_read on public.quota_limits
  for select to authenticated
  using (user_id = auth.uid());

create policy notifications_own on public.notifications
  for select to authenticated
  using (user_id = auth.uid());

create policy notifications_update on public.notifications
  for update to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());
