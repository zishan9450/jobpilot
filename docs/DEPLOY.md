# Deploy and local setup

Jobpilot has three processes: Supabase (auth, Postgres, storage), the Next.js web app, and the Python worker. The CLI does not need the first two.

## Environment variables

Set these in the host, never in git. Root `.env` is for the worker and the CLI. `apps/web/.env.local` is for Next.js.

| Variable | Where | Required | Purpose |
| --- | --- | --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | web | yes | Supabase API URL, for example `https://<ref>.supabase.co` or `http://127.0.0.1:54321` |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | web | yes | Public anon key. RLS still applies |
| `WORKER_URL` | web | for BYO keys | Worker base URL the Next server can reach, for example `http://worker:8000` |
| `DATABASE_URL` | worker | yes | Postgres URI of the **database owner** (Supabase direct connection). Bypasses RLS. Never expose to the browser |
| `SUPABASE_URL` | worker | for resume files | Same project URL, used to download private objects |
| `SUPABASE_SERVICE_ROLE_KEY` | worker | for resume files | Storage download only. Never ship to the browser |
| `SUPABASE_JWT_SECRET` | worker | for BYO keys | Verifies user access tokens on `/v1/secrets` |
| `WORKER_TOKEN` | worker | for `/v1/run` | Operator bearer token |
| `APP_ENCRYPTION_KEY` | worker | for BYO keys | Fernet key. Generate with the command below |
| `OPENAI_API_KEY` | worker, CLI | no | Platform key. Empty disables LLM calls and uses the local scorer and templates |
| `OPENAI_BASE_URL` | worker, CLI | no | Default `https://api.openai.com/v1` |
| `OPENAI_MODEL` | worker, CLI | no | Default `gpt-4o-mini` |
| `RESEND_API_KEY` | worker | no | When set, match notifications can be emailed |
| `RESEND_FROM` | worker | with Resend | Verified sender, for example `Jobpilot <jobs@yourdomain>` |
| `JOBPILOT_ALLOW_LIVE_SUBMIT` | worker | no | Master switch. Default `0` keeps every apply a dry run. Set `1` only when auto-submit or Approve + SUBMIT should press the final button. |
| `APP_ENCRYPTION_KEY` | worker | required for standing answers and BYO keys | Fernet key. Standing CTC, work authorisation, and demographics are encrypted with this same key. Do not generate it in the repo. |
| `DISCOVER_LIMIT` | worker | no | Max postings stored per source per run. Default `80` |
| `PREPARE_LIMIT` | worker | no | Max packets prepared per user per refresh. Default `24`. The daily prepare budget is `max(PREPARE_LIMIT, daily_cap + 8)` |
| `DISCOVER_DELAY_SECONDS` | worker | no | Pause between boards. Default `0.5` |
| `GOOGLE_CLIENT_ID` | Supabase | no | Google OAuth. Enable the provider in the Supabase dashboard (hosted) or `supabase/config.toml` (local) |
| `GOOGLE_CLIENT_SECRET` | Supabase | no | Google OAuth secret |

CLI-only variables (`GEMINI_API_KEY`, `OLLAMA_BASE_URL`, `GMAIL_ACCESS_TOKEN`, `JOBPILOT_CONFIG`) are unchanged. See `.env.example`.

Generate an encryption key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Generate a worker token with `openssl rand -hex 32`.

## Local quickstart

Install Docker, Node 20+, and the Supabase CLI (`npm i -g supabase` or `npx supabase`).

```bash
cp .env.example .env
cp apps/web/.env.example apps/web/.env.local
npx supabase start
npx supabase status
```

Copy the API URL, anon key, service role key, and JWT secret into `.env` and `apps/web/.env.local`. The local database URL is:

```text
postgresql://postgres:postgres@127.0.0.1:54322/postgres
```

Inside Compose the host is `host.docker.internal` (see `docker-compose.yml`).

```bash
docker compose up --build
```

Web: http://localhost:3000  
Worker health: http://localhost:8000/health  
Mail catcher (magic links): http://localhost:54324

Sign up with an email address. Open Inbucket, click the magic link, upload a resume PDF, correct the extracted facts, set preferences, and run the pipeline from the dashboard. The seeded sources are the public Databricks (Greenhouse), Wealthfront (Lever), and Notion (Ashby) boards.

Without Docker, run the processes yourself after `supabase start`:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[worker]"
uvicorn jobpilot.worker.app:app --reload --port 8000
```

```bash
npm --prefix apps/web install
npm --prefix apps/web run dev
```

### CLI only

```bash
pip install -e ".[dev]"
jobpilot discover --limit 20
jobpilot score --no-llm
jobpilot tailor --limit 3 --no-llm
```

## Tests

```bash
pip install -e ".[dev,worker]"
ruff check src tests
pytest
```

RLS and the Postgres pipeline test need `DATABASE_URL` pointing at an empty database where the role can create extensions:

```bash
export DATABASE_URL=postgresql:///jobpilot_test
export REQUIRE_DATABASE=1
pytest tests/rls
```

Web:

```bash
npm --prefix apps/web install
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
npm --prefix apps/web test
```

After merging Quick-Finish, apply `supabase/migrations/20261223140000_quick_finish_extension.sql`. Then open `/quick-finish`, load the unpacked `extension/` folder in Chrome, and click **Connect Extension**. Manual token copy is only under Advanced. Package a store zip with `bash scripts/pack-extension.sh`.

## Production

### 1. Supabase

Create a project. In the SQL editor, or with the CLI linked to the project, apply everything under `supabase/migrations` in order:

```bash
npx supabase link --project-ref <ref>
npx supabase db push
```

Authentication → URL configuration: site URL `https://<your-app>.vercel.app`, redirect `https://<your-app>.vercel.app/auth/callback`.

Authentication → Providers: enable Email. Enable Google and set the client id and secret if you want the Google button. The Google redirect URI is `https://<ref>.supabase.co/auth/v1/callback`.

Storage buckets `resumes` and `documents` are created by the migration when the storage schema exists (it does on Supabase).

Confirm RLS is on: Database → tables, or `select relname, relrowsecurity from pg_class` for `public`.

### 2. Web on Vercel

- Root directory: `apps/web`
- Framework: Next.js
- Environment:
  - `NEXT_PUBLIC_SUPABASE_URL`
  - `NEXT_PUBLIC_SUPABASE_ANON_KEY`
  - `WORKER_URL` (the public or private URL of the worker; if the worker is private, the Vercel project needs network access to it, or skip BYO keys until it is reachable)
  - `NEXT_PUBLIC_CHROME_WEB_STORE_URL` (optional until the Quick-Finish listing is public)

Do not set `DATABASE_URL` or the service role key on Vercel.

### 3. Worker on Railway, Fly, or Render

Build `services/worker/Dockerfile` with the repository root as the context (the Dockerfile copies `pyproject.toml` and `src/`).

Start command (already the image CMD):

```text
uvicorn jobpilot.worker.app:app --host 0.0.0.0 --port 8000
```

Set the worker variables from the table above. Use the Supabase **direct** connection string (port 5432, `db.<ref>.supabase.co`) as `DATABASE_URL`. The transaction pooler is fine for the queue if you keep one connection per process; the direct URI is simpler.

Health check path: `/health`.

One instance is enough to start. Add replicas when the queue depth stays high; claiming is safe across processes.

The worker image installs Playwright and Chromium so a dry run can read Greenhouse, Lever, and Ashby forms. Give the service at least 2 GB of RAM. `JOBPILOT_ALLOW_LIVE_SUBMIT` defaults to off: a dry run records fields and stops before submit.

### After the pipeline-quality migration

Apply `supabase db push` so `20251209143000_auto_submit.sql`, `20251209160000_grants_and_prepare_floor.sql`, `20251216180000_review_safety.sql`, `20261216190000_auto_apply_ready.sql`, and `20261216203000_pipeline_scale.sql` are included. Apply the migration before deploying the web app that reads `byo_tokens_in` or `auto_submit_min_label`. The grants migration gives `authenticated` access to the tables created after the original grant, sets the prepare floor to 0.50, and adds standing answers, the auto-submit columns, `submit_unconfirmed`, and the audit table. The safety migration scopes queue keys per user, keeps the submit gate, and lets account deletion remove `submit_audit` while that audit stays immutable for the life of the account. `20261216190000_auto_apply_ready.sql` adds `auto_submit_strong_only` and `auto_submit_allow_llm_answers`, changes the default `auto_submit_min_score` for new rows to 0.65 without rewriting existing rows, adds the bring-your-own usage columns, and lets the browser enqueue evaluation and submit-all jobs. `20261216203000_pipeline_scale.sql` adds `auto_submit_min_label`, `timezone`, board fetch metadata, `apply_url_key`, and the `daily_pipeline_stats` view. It does not change stored scores.

## Go-live checklist

Do these in order. Until the last step, nothing is sent to an employer.

1. Apply `supabase/migrations/20261216190000_auto_apply_ready.sql` with `supabase db push`. Do not edit existing preference rows. New rows pick up 0.65. Existing rows keep their score.
2. Redeploy the worker and the web app so they include this change. Leave `JOBPILOT_ALLOW_LIVE_SUBMIT` unset or `0`.
3. Run `python scripts/mock_ats_submit.py` against the local mock form. It must print `submitted=True` and a confirmation. Do not point it at a real employer.
4. On the worker only, set `JOBPILOT_ALLOW_LIVE_SUBMIT=1` and restart that service. Do not set it on the web app.
5. Optional: set `MONTHLY_TOKEN_CAP` on the worker. Unset keeps each user's `quota_limits.monthly_token_cap` (default 200000). A user's own OpenAI key, saved in Settings, is encrypted and does not spend that cap.
6. In Settings, turn on auto-submit, set the minimum score, and choose whether only strong matches and LLM answers are allowed. Or leave auto-submit off and use **Submit all eligible** or Approve + SUBMIT. **Submit all eligible** still requires the worker flag, the score, the label, the allowlist, the daily cap, and the cooldown.
7. Confirm a captcha, a login wall, an unsupported ATS, or a form with no name, email, and resume stays on `needs_you` and is not sent.

### 4. Email

Create a Resend API key and a verified domain. Set `RESEND_API_KEY` and `RESEND_FROM`. Users can turn email off in settings. With the key unset, the worker logs the notification and stores it in-app.

### 5. After deploy

- Run a refresh for your own user from the dashboard and confirm matches appear.
- Open a prepared application and run the dry run. Approving is a separate button. A dry run does not submit.
- Confirm a second account cannot see the first account's rows (the RLS suite is the automated check; a second browser profile is the manual one).

## Operations

- Logs are JSON lines: `event`, `kind`, `job_id`, `error`. They do not include API keys or resume text.
- Queue depth: `select status, count(*) from work_queue group by 1;`
- A failed row after three attempts has `status = failed` and `last_error`. Fix the cause and requeue by setting `status = queued`, `run_after = now()` if you want that idempotency key to run again, or enqueue a new key from the UI.
- Cost: `select user_id, period, tokens_in, llm_calls from usage_monthly order by period desc;`
- Take Supabase backups before a migration. Migrations in this repo are additive.
