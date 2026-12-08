-- Default public boards. The init migration inserts the same rows;
-- this file keeps `supabase db reset` explicit.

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
