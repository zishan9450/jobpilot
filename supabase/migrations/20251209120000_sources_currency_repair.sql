-- More public boards, feed options, and a repair for the first live run.
-- Live submit stays a worker setting. This only puts dry-runs back into review.

alter table public.job_sources
  add column if not exists options jsonb not null default '{}'::jsonb;

insert into public.job_sources (name, kind, board, url, enabled, options)
values
  ('Groww', 'greenhouse', 'groww', 'https://boards-api.greenhouse.io/v1/boards/groww/jobs?content=true', true, '{}'),
  ('InMobi', 'greenhouse', 'inmobi', 'https://boards-api.greenhouse.io/v1/boards/inmobi/jobs?content=true', true, '{}'),
  ('Glance', 'greenhouse', 'glance', 'https://boards-api.greenhouse.io/v1/boards/glance/jobs?content=true', true, '{}'),
  ('Druva', 'greenhouse', 'druva', 'https://boards-api.greenhouse.io/v1/boards/druva/jobs?content=true', true, '{}'),
  ('Stripe', 'greenhouse', 'stripe', 'https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true', true, '{}'),
  ('GitLab', 'greenhouse', 'gitlab', 'https://boards-api.greenhouse.io/v1/boards/gitlab/jobs?content=true', true, '{}'),
  ('Elastic', 'greenhouse', 'elastic', 'https://boards-api.greenhouse.io/v1/boards/elastic/jobs?content=true', true, '{}'),
  ('MongoDB', 'greenhouse', 'mongodb', 'https://boards-api.greenhouse.io/v1/boards/mongodb/jobs?content=true', true, '{}'),
  ('Datadog', 'greenhouse', 'datadog', 'https://boards-api.greenhouse.io/v1/boards/datadog/jobs?content=true', true, '{}'),
  ('Fivetran', 'greenhouse', 'fivetran', 'https://boards-api.greenhouse.io/v1/boards/fivetran/jobs?content=true', true, '{}'),
  ('Cloudflare', 'greenhouse', 'cloudflare', 'https://boards-api.greenhouse.io/v1/boards/cloudflare/jobs?content=true', true, '{}'),
  ('Twilio', 'greenhouse', 'twilio', 'https://boards-api.greenhouse.io/v1/boards/twilio/jobs?content=true', true, '{}'),
  ('Scale AI', 'greenhouse', 'scaleai', 'https://boards-api.greenhouse.io/v1/boards/scaleai/jobs?content=true', true, '{}'),
  ('Anthropic', 'greenhouse', 'anthropic', 'https://boards-api.greenhouse.io/v1/boards/anthropic/jobs?content=true', true, '{}'),
  ('Figma', 'greenhouse', 'figma', 'https://boards-api.greenhouse.io/v1/boards/figma/jobs?content=true', true, '{}'),
  ('Coinbase', 'greenhouse', 'coinbase', 'https://boards-api.greenhouse.io/v1/boards/coinbase/jobs?content=true', true, '{}'),
  ('Discord', 'greenhouse', 'discord', 'https://boards-api.greenhouse.io/v1/boards/discord/jobs?content=true', true, '{}'),
  ('CRED', 'lever', 'cred', 'https://api.lever.co/v0/postings/cred?mode=json', true, '{}'),
  ('Meesho', 'lever', 'meesho', 'https://api.lever.co/v0/postings/meesho?mode=json', true, '{}'),
  ('Palantir', 'lever', 'palantir', 'https://api.lever.co/v0/postings/palantir?mode=json', true, '{}'),
  ('Snowflake', 'ashby', 'snowflake', 'https://api.ashbyhq.com/posting-api/job-board/snowflake', true, '{}'),
  ('OpenAI', 'ashby', 'openai', 'https://api.ashbyhq.com/posting-api/job-board/openai', true, '{}'),
  ('Ramp', 'ashby', 'ramp', 'https://api.ashbyhq.com/posting-api/job-board/ramp', true, '{}'),
  ('Linear', 'ashby', 'linear', 'https://api.ashbyhq.com/posting-api/job-board/linear', true, '{}'),
  ('Supabase', 'ashby', 'supabase', 'https://api.ashbyhq.com/posting-api/job-board/supabase', true, '{}'),
  ('Airbyte', 'ashby', 'airbyte', 'https://api.ashbyhq.com/posting-api/job-board/airbyte', true, '{}'),
  ('Hex', 'ashby', 'hex', 'https://api.ashbyhq.com/posting-api/job-board/hex', true, '{}'),
  ('Cohere', 'ashby', 'cohere', 'https://api.ashbyhq.com/posting-api/job-board/cohere', true, '{}'),
  ('Perplexity', 'ashby', 'perplexity', 'https://api.ashbyhq.com/posting-api/job-board/perplexity', true, '{}'),
  ('Modal', 'ashby', 'modal', 'https://api.ashbyhq.com/posting-api/job-board/modal', true, '{}'),
  (
    'Remotive software',
    'json',
    '',
    'https://remotive.com/api/remote-jobs?category=software-dev',
    true,
    '{"items_path":"jobs","id_field":"id","title_field":"title","company_field":"company_name","url_field":"url","description_field":"description","location_field":"candidate_required_location","date_field":"publication_date"}'::jsonb
  ),
  (
    'We Work Remotely programming',
    'rss',
    '',
    'https://weworkremotely.com/categories/remote-programming-jobs.rss',
    true,
    '{"title_company_split": true}'::jsonb
  )
on conflict (kind, board, url) do nothing;

-- A salary floor of several lakhs was stored as USD and then compared to dollar amounts.
update public.preferences
set salary_currency = 'INR', updated_at = clock_timestamp()
where salary_floor >= 500000
  and upper(salary_currency) = 'USD';

-- Dry runs were marked approved, which hid them from the review queue.
select set_config('jobpilot.actor', 'worker', true);
update public.applications
set status = 'prepared'
where status = 'approved'
  and submitted_at is null
  and coalesce(apply_result->>'submitted', 'false') is distinct from 'true';
