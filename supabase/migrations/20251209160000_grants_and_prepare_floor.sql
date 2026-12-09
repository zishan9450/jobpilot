-- Grants for tables created after the original "all tables" grant,
-- plus a preparation score floor so weak matches are not turned into applications.

grant select on public.submit_audit to authenticated;
grant select, insert, update, delete on public.standing_answers to authenticated;
grant all on public.submit_audit to service_role;
grant all on public.standing_answers to service_role;

alter table public.preferences
  add column if not exists prepare_min_score numeric not null default 0.50;

alter table public.preferences drop constraint if exists preferences_prepare_min_score_check;
alter table public.preferences
  add constraint preferences_prepare_min_score_check
  check (prepare_min_score >= 0 and prepare_min_score <= 1);

-- Future tables created by this migration role get the same baseline.
-- Sensitive tables still revoke what they must not expose.
alter default privileges in schema public
  grant select, insert, update, delete on tables to authenticated;
alter default privileges in schema public
  grant all on tables to service_role;
alter default privileges in schema public
  grant usage, select on sequences to authenticated, service_role;
