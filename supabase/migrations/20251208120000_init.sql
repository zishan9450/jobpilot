-- Jobpilot tenancy schema. Auth tables already exist on Supabase.
-- Tests create a compatible auth schema first (supabase/tests/bootstrap.sql).

create extension if not exists pgcrypto;
create extension if not exists vector;

create table public.profiles (
  user_id uuid primary key references auth.users (id) on delete cascade,
  full_name text not null default '',
  email text not null default '',
  phone text not null default '',
  location text not null default '',
  headline text not null default '',
  links jsonb not null default '{}'::jsonb,
  onboarding_step text not null default 'resume'
    check (onboarding_step in ('resume', 'facts', 'preferences', 'done')),
  notify_email boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.resumes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  label text not null default 'Primary',
  storage_path text not null,
  filename text not null,
  mime_type text not null default 'application/pdf',
  extracted_text text,
  is_primary boolean not null default true,
  created_at timestamptz not null default now(),
  constraint resumes_path_owner check (storage_path like user_id::text || '/%')
);

create table public.profile_facts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  resume_id uuid references public.resumes (id) on delete set null,
  skills text[] not null default '{}',
  experience jsonb not null default '[]'::jsonb,
  projects jsonb not null default '[]'::jsonb,
  education jsonb not null default '[]'::jsonb,
  locked boolean not null default false,
  locked_at timestamptz,
  extraction_status text not null default 'pending'
    check (extraction_status in ('pending', 'ready', 'failed')),
  extraction_error text,
  source_text text,
  embedding vector(256),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.preferences (
  user_id uuid primary key references auth.users (id) on delete cascade,
  titles text[] not null default '{}',
  locations text[] not null default '{}',
  remote text not null default 'any'
    check (remote in ('remote', 'hybrid', 'onsite', 'any')),
  salary_floor integer check (salary_floor is null or salary_floor >= 0),
  salary_currency text not null default 'USD',
  seniority text[] not null default '{}',
  dealbreakers text[] not null default '{}',
  include_companies text[] not null default '{}',
  exclude_companies text[] not null default '{}',
  daily_application_cap integer not null default 5
    check (daily_application_cap between 1 and 25),
  auto_apply boolean not null default false,
  max_years_required integer,
  min_score numeric not null default 0.28
    check (min_score >= 0 and min_score <= 1),
  updated_at timestamptz not null default now()
);

create table public.job_sources (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  kind text not null check (kind in ('greenhouse', 'lever', 'ashby', 'rss', 'json')),
  board text not null default '',
  url text not null default '',
  enabled boolean not null default true,
  created_at timestamptz not null default now(),
  unique (kind, board, url)
);

create table public.jobs (
  id text primary key,
  source text not null,
  external_id text not null,
  company text not null,
  board text not null,
  title text not null,
  location text not null default '',
  is_remote boolean,
  url text not null default '',
  description text not null default '',
  department text not null default '',
  posted_at timestamptz,
  content_hash text not null,
  raw jsonb not null default '{}'::jsonb,
  embedding vector(256),
  discovered_at timestamptz not null default now(),
  unique (source, board, external_id)
);

create table public.user_job_matches (
  user_id uuid not null references auth.users (id) on delete cascade,
  job_id text not null references public.jobs (id) on delete cascade,
  prefilter_score real,
  embedding_score real,
  llm_score real,
  final_score real not null,
  label text not null,
  reasons jsonb not null default '[]'::jsonb,
  dealbreakers jsonb not null default '[]'::jsonb,
  matched_skills jsonb not null default '[]'::jsonb,
  model text,
  llm_error text,
  status text not null default 'matched'
    check (status in ('matched', 'dismissed', 'preparing', 'prepared')),
  scored_at timestamptz not null default now(),
  primary key (user_id, job_id)
);

create table public.applications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  job_id text references public.jobs (id) on delete set null,
  company text not null default '',
  title text not null default '',
  url text not null default '',
  status text not null default 'prepared'
    check (status in (
      'matched', 'prepared', 'approved', 'submitted', 'interviewing',
      'offer', 'rejected', 'needs_you', 'manual', 'withdrawn'
    )),
  ats text,
  notes text not null default '',
  resume_md text,
  cover_note text,
  summary text,
  validation_ok boolean,
  violations jsonb not null default '[]'::jsonb,
  rejected_drafts jsonb not null default '[]'::jsonb,
  used_fallback boolean,
  bullet_ids jsonb not null default '[]'::jsonb,
  answers jsonb not null default '[]'::jsonb,
  review jsonb not null default '{}'::jsonb,
  apply_result jsonb,
  source text not null default 'pipeline' check (source in ('pipeline', 'manual')),
  submitted_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, job_id)
);

create table public.application_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  application_id uuid not null references public.applications (id) on delete cascade,
  from_status text,
  to_status text not null,
  note text not null default '',
  actor text not null default 'user',
  created_at timestamptz not null default now()
);

create table public.answer_bank (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  question text not null,
  normalized text not null,
  answer text not null,
  tags text[] not null default '{}',
  updated_at timestamptz not null default now(),
  unique (user_id, normalized)
);

create table public.pending_questions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  application_id uuid references public.applications (id) on delete cascade,
  job_id text,
  question text not null,
  normalized text not null,
  status text not null default 'pending' check (status in ('pending', 'answered')),
  created_at timestamptz not null default now(),
  unique (user_id, job_id, normalized)
);

create table public.browser_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  host text not null,
  storage_path text,
  updated_at timestamptz not null default now(),
  unique (user_id, host)
);

create table public.usage_monthly (
  user_id uuid not null references auth.users (id) on delete cascade,
  period text not null,
  tokens_in integer not null default 0,
  tokens_out integer not null default 0,
  llm_calls integer not null default 0,
  apply_count integer not null default 0,
  primary key (user_id, period)
);

create table public.quota_limits (
  user_id uuid primary key references auth.users (id) on delete cascade,
  monthly_token_cap integer not null default 200000,
  monthly_llm_call_cap integer not null default 400
);

create table public.user_secrets (
  user_id uuid primary key references auth.users (id) on delete cascade,
  openai_key_ciphertext text,
  key_hint text,
  updated_at timestamptz not null default now()
);

create table public.notifications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null,
  payload jsonb not null default '{}'::jsonb,
  channel text not null default 'in_app',
  read_at timestamptz,
  sent_at timestamptz,
  created_at timestamptz not null default now()
);

create table public.work_queue (
  id uuid primary key default gen_random_uuid(),
  kind text not null,
  user_id uuid references auth.users (id) on delete cascade,
  payload jsonb not null default '{}'::jsonb,
  idempotency_key text not null unique,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'done', 'failed')),
  attempts integer not null default 0,
  max_attempts integer not null default 3,
  run_after timestamptz not null default now(),
  locked_at timestamptz,
  locked_by text,
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.scheduler_state (
  name text primary key,
  ran_at timestamptz not null default now()
);

create index jobs_content_hash_idx on public.jobs (content_hash);
create index jobs_discovered_idx on public.jobs (discovered_at desc);
create index jobs_embedding_idx on public.jobs using hnsw (embedding vector_cosine_ops);
create index matches_user_score_idx on public.user_job_matches (user_id, final_score desc);
create index applications_user_status_idx on public.applications (user_id, status);
create index events_application_idx on public.application_events (application_id, created_at);
create index pending_user_status_idx on public.pending_questions (user_id, status);
create index work_queue_claim_idx on public.work_queue (run_after, created_at)
  where status = 'queued';
create index notifications_user_idx on public.notifications (user_id, created_at desc);

insert into public.job_sources (name, kind, board, url, enabled)
values
  (
    'Databricks',
    'greenhouse',
    'databricks',
    'https://boards-api.greenhouse.io/v1/boards/databricks/jobs?content=true',
    true
  ),
  (
    'Wealthfront',
    'lever',
    'wealthfront',
    'https://api.lever.co/v0/postings/wealthfront?mode=json',
    true
  ),
  (
    'Notion',
    'ashby',
    'notion',
    'https://api.ashbyhq.com/posting-api/job-board/notion',
    true
  )
on conflict (kind, board, url) do nothing;
