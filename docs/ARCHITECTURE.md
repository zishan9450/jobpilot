# Jobpilot architecture

Jobpilot is a multi-tenant job-search product. A person signs up, locks the facts on their resume, sets preferences, and the system finds public roles, writes a tailored application that is not allowed to invent facts, and applies only after that person approves it.

The Python package under `src/jobpilot` is still the engine: discovery, scoring, fact-locked tailoring, answer matching, ATS adapters, and tracking. The CLI keeps using SQLite and YAML so a self-hoster can run one profile without Supabase. The web product adds tenancy, auth, and a queue around that same engine. It does not reimplement scoring or the fact lock.

## Principles

- One person, one tenant. Every user-owned row is scoped by `user_id` and enforced with Postgres row level security, not only by application code.
- Jobs are a shared catalog. Postings are public, deduped, and reused across tenants. Matches, tailored text, answers, and applications are private.
- The resume is a locked fact set. Experience bullets are copied, not paraphrased. Summaries and cover notes are rejected when they introduce employers, dates, metrics, titles, or projects the profile does not contain.
- Approval is the default. Auto-apply is off until a user turns it on, and it is capped. Login walls and captchas stop the worker and hand the link back. There is no captcha-solving service, and ATS passwords are never stored.
- Secrets live in the environment or in ciphertext. Nothing secret is committed.

## System context

```text
browser
  |  cookie session (Supabase Auth)
  v
apps/web  (Next.js on Vercel)
  |  anon key + user JWT, RLS
  |  server routes proxy a few calls with the user JWT
  v
Supabase
  Auth (magic link, Google)
  Postgres + RLS + pgvector
  Storage (private resumes and generated files)
  ^
  |  DATABASE_URL as postgres/service connection (bypasses RLS)
  v
services/worker  (Python, FastAPI, queue loop)
  jobpilot engine
  OpenAI (platform key or the user's key)
  public Greenhouse / Lever / Ashby APIs
  optional Resend
```

The browser never receives the service role key, the database URL, or the platform OpenAI key. The worker never receives an ATS password.

## Components

### `apps/web`

Next.js App Router, TypeScript, Tailwind, and a small shadcn-style component set.

| Route | Role |
| --- | --- |
| `/` | Product explanation and ethics |
| `/login` | Email magic link and Google |
| `/auth/callback` | Completes the Supabase session |
| `/onboarding` | Resume upload, fact review, preferences |
| `/dashboard` | Counts, quota, run-now |
| `/matches` | Scored roles for this user |
| `/applications/[id]` | Tailored resume, cover note, answers, approve / reject / submit |
| `/tracker` | Kanban of applications, notes, manual entries |
| `/answers` | Answer bank |
| `/questions` | Questions the bank could not answer |
| `/settings` | Caps, auto-apply, bring-your-own key, account deletion |
| `/quick-finish` | CAPTCHA-held and ready applications for Quick-Finish |
| `/privacy` | Public privacy policy for the site and Chrome extension |
| `/api/extension/profile` | Read-only autofill payload for the Chrome extension |
| `/api/extension/queue` | Quick-Finish queue for the web app and the extension |
| `/api/extension/applications/[id]/payload` | Autofill fields, standing answers, and resume metadata |
| `/api/extension/applications/[id]/resume` | Tailored resume PDF for the extension file input |
| `/api/extension/applications/[id]/complete` | Marks a Quick-Finish application submitted or skipped |
| `/api/settings/openai-key` | Proxies key writes to the worker |
| `/api/account` | Deletes the signed-in account |

Reads and ordinary writes go through the Supabase client with the user's JWT, so RLS is the authorization layer. The Next server holds no service-role key. The only privileged calls are proxied to the worker, which checks the user JWT itself.

### `src/jobpilot` (engine + CLI)

Unchanged pipeline stages:

- `discover/` fetches Greenhouse, Lever, Ashby, RSS, and JSON feeds.
- `score/` runs a local keyword score plus a 256-dimension feature-hash embedding, then an optional LLM.
- `tailor/` assembles the resume from locked bullets and validates prose.
- `answers/` fuzzy-matches screening questions and queues the rest.
- `apply/` detects the ATS, maps fields, dry-runs, and optionally drives Playwright.
- `track/` is the CLI status report and the optional Gmail classifier (single-user, phase 2 for the product).

`profile_from_mapping` builds the same `Profile` object from YAML (CLI) or from database JSON (worker). Preferences gained salary floor, include/exclude companies, a daily cap, and auto-apply. Those fields default so existing YAML profiles keep working.

### `src/jobpilot/worker`

FastAPI process:

- `GET /health` checks Postgres and returns HTTP 503 with `database: unavailable` when that check fails.
- `POST /v1/secrets` and `DELETE /v1/secrets` take a user access token, encrypt or clear an OpenAI key, and store only ciphertext.
- `POST /v1/run` is for operators (`Authorization: Bearer $WORKER_TOKEN`) to drain one queue job.
- A background loop claims queue rows and runs the pipeline.

The HTTP surface is optional. The product works if the only thing running is the loop plus Postgres. Users enqueue work with the `enqueue_work` SQL function, which stamps `user_id` from `auth.uid()` and ignores any user id in the payload.

### `supabase/`

SQL migrations, local CLI config, and a bootstrap script the RLS tests use when the Auth schema is not already installed. Hosted Supabase already has `auth.users` and `auth.uid()`.

## Data model

Global tables (readable by every signed-in user, writable only by the worker):

| Table | Purpose |
| --- | --- |
| `job_sources` | Boards and feeds to crawl. `last_fetched_at`, `http_etag`, and `http_modified` support conditional fetches |
| `jobs` | Deduped postings. Primary key is `source:board:external_id`. `content_hash` collapses the same normalized company, title, and location from two sources. `apply_url_key` collapses the same apply URL. `embedding vector(256)` stores the local feature hash for shortlisting |
| `scheduler_state` | Last time the daily sweep ran |

Per-user tables (RLS: `user_id = auth.uid()`):

| Table | Purpose |
| --- | --- |
| `profiles` | Identity, headline, onboarding step. Created by a trigger on `auth.users` |
| `resumes` | One or more files. `storage_path` is `{user id}/{file name}` with no `..`, encoding, or extra segments |
| `profile_facts` | Skills, experience, projects, education. The locked row is the fact lock |
| `preferences` | Titles, locations, workplace, salary floor, seniority, dealbreakers, company include/exclude, daily cap, auto-apply, email opt-in |
| `user_job_matches` | Score, reasons, dealbreakers, label. Written by the worker |
| `applications` | The packet and the status pipeline, including manual applications |
| `application_events` | Append-only audit written by a trigger |
| `answer_bank` | Screening answers |
| `pending_questions` | Questions the bank did not match |
| `browser_sessions` | Host and storage path for cookie jars. No password column |
| `usage_monthly` | Token and call counters |
| `quota_limits` | Monthly caps. Readable by the user, not writable |
| `notifications` | In-app, and the record of an email attempt |
| `user_secrets` | Ciphertext of an optional OpenAI key. No policies, so the browser cannot read it |
| `work_queue` | No policies. Users insert only through `enqueue_work` |

Application status values:

`matched`, `prepared`, `approved`, `submitted`, `interviewing`, `offer`, `rejected`, `needs_you`, `manual`, `withdrawn`.

A trigger records every status change in `application_events`. Only the worker can move a pipeline row to `submitted` or `submit_unconfirmed`. The worker sets `jobpilot.actor` for the database session: the connection is autocommit, so a transaction-local setting would not be visible on the next statement. A signed-in user cannot set that status even if they set the same variable. A user can approve a prepared packet only while `validation_ok` is still true, reject, withdraw, or update interview outcomes. Editing the cover note clears `validation_ok` in that same update and returns an approved row to `prepared`, so the new text cannot be approved on a stale check. They cannot forge a submission or change worker-owned columns (`validation_ok`, `source`, `review`, and the rest of the packet).

`delete_my_account()` removes storage objects under that user's prefix and deletes `auth.users`. Foreign keys cascade through every user table, including `submit_audit`. The audit stays immutable until that deletion. Shared `jobs` rows stay, because they are not personal data.

## Tenancy and security

- RLS is enabled on every public table. User tables use `for all` or narrower policies comparing `user_id` to `auth.uid()`. `jobs` and `job_sources` are select-only for `authenticated`. `work_queue`, `user_secrets`, and `scheduler_state` have no policies, so the Data API denies them.
- Grants match the policies. Even a missing policy is not enough to write `jobs`: `authenticated` has no insert grant.
- The worker connects with `DATABASE_URL` as the database owner / service connection, which bypasses RLS. That URL stays on the worker. The web uses the anon key.
- Application page fetches, including redirects and the headless browser, stay on public http(s) addresses. Private, loopback, and link-local targets are refused. Discovery of operator-configured boards is unchanged.
- Storage buckets `resumes` and `documents` are private. Object policies require the first folder to equal `auth.uid()`.
- Input is checked with zod in the web app and pydantic on the worker. `enqueue_work` also checks kind, payload size, and idempotency key shape, and strips `user_id` and `html` from client payloads so a caller cannot point the worker at someone else or inject fixture HTML.
- Rate limit: 60 enqueues per user per hour inside `enqueue_work`. The secret endpoint allows 8 writes per hour per user, counted in `api_rate_limits` so every worker process shares the limit.
- Queue claims use `FOR UPDATE SKIP LOCKED`, so two workers do not take the same row.
- Logs are JSON on stdout. Fields named like keys, tokens, and ciphertext are dropped.
- Passwords: the Playwright filler raises if a selector mentions `password`. Sessions, when a later phase stores them, are cookie jars keyed by host. The product never asks for an ATS password.

RLS tests in `tests/rls` create two users, set `request.jwt.claim.sub`, switch to the `authenticated` role, and assert each user sees only their own rows. They also assert a user cannot insert into `jobs` and cannot mark an application `submitted`.

## Job flow

```text
schedule (hourly tick) or user clicks "Find jobs"
        |
        v
discover (global, shared)
  one UTC-hour shard of Greenhouse / Lever / Ashby boards
  (each board is fetched once a day), plus feeds every hour
  conditional GET when an ETag or Last-Modified is stored
  keep India, remote, APAC, anywhere, and the user's cities,
  and titles in the user's list or the data / analytics / backend family
  upsert jobs, drop a duplicate company+title+location or apply URL
        |
        v
score (per onboarded user, once per hour, unscored jobs only)
  local prefilter on every unscored posting (skills, title,
    location, dealbreakers, excluded companies, salary floor)
  LLM only if the prefilter did not reject and the user is under quota
  a bring-your-own key does not spend the platform cap
  upsert user_job_matches
        |
        v
prepare (top matches under the user's min score, capped per run)
  tailor_job: locked bullets + validated summary and cover note
  fetch the public application HTML
  map fields and answers; queue unknown questions
  insert application status = prepared
  notify (in-app, email if Resend is configured)
        |
        v
person reviews the packet
  approve -> enqueue apply mode=dry-run
  reject  -> status rejected
  edit    -> revalidate prose before approval is allowed
        |
        v
apply
  dry-run: fill a plan, do not click submit, store the result
  submit: only after approval (or auto-apply) and only for
          Greenhouse, Lever, Ashby
  login or captcha -> status needs_you, keep the link
  other ATS        -> status manual
```

Kinds a user may enqueue: `refresh`, `extract_resume`, `prepare_application`, `apply`, `revalidate_application`, `replan_application`, `evaluate_application`, `submit_eligible`. `discover` is enqueued by the worker, not by the browser. Changing standing answers, the answer bank, or settings calls `enqueue_apply_evaluations()`, which queues one `evaluate_application` per held, prepared, or approved application. A queued or running evaluation is left alone. A finished one can be queued again.

Idempotency keys are unique per user among queued and running jobs. A double click returns that user's row and never another user's. A finished key can be used again, so the person can repeat an action. The web app also prefixes the key with the user id. Failed jobs retry with backoff (about 30s, then 2 minutes) and stop after three attempts. A job that dies on its last attempt is marked failed when the lock goes stale, instead of staying `running`. Handlers upsert, so a retry does not duplicate a match or an application.

Auto-apply is off by default. When it is on, the worker may enqueue a live submit for a prepared, valid, supported application, up to `daily_application_cap` (1–25, default 5; 20 is the go-live value). The cap counts submit jobs whose `run_after` falls on the current day in `preferences.timezone` (default `Asia/Kolkata`). `auto_submit_min_label` is `strong` or `partial` (default `partial`). `auto_submit_strong_only` still forces a strong label when it is true. Auto-submits are paced: at most `ceil(daily_cap / 12)` in one hour from 09:00 to 21:00 in that timezone, with jitter, using `work_queue.run_after`. A second application to the same company on the same day is held, and the company cooldown still applies. The default approve button in the UI is a dry-run: the person sees the filled plan and nothing is sent. Live submit is a second action on that page, or the auto-apply path. Both still stop on a login wall or captcha.

After each hourly discover, the worker enqueues `reevaluate`. That schedules `evaluate_application` for `prepared`, `needs_you`, and `approved` applications that have not been evaluated in the last 4 hours, at most 3 times, with backoff of 0, 2, and 6 hours. The idempotency key is `reeval:{application id}:{attempt}`. A queued or running evaluation is left alone.

`JOBPILOT_ALLOW_LIVE_SUBMIT` defaults to off. Set it to `1` before an explicit approve-and-submit, **Submit all eligible**, or auto-submit may press the final button. Leaving it unset forces every apply into a dry run.

The tailored resume is rendered to PDF and that file is the upload. If there is no tailored text, the worker falls back to the user's original PDF in storage. A `.md` path is never uploaded. Ashby pages and Greenhouse embeds are rendered in Playwright (or rewritten to `job-boards.greenhouse.io` / `boards.greenhouse.io`) before the field plan is trusted. A plan with no fields, or an HTML plan missing name, email, or a PDF resume, is saved as `needs_you`. Greenhouse's questions API omits those standard inputs, so that source is trusted when it returned questions. Captcha, login, and an unsupported ATS also land on `needs_you` with a reason.

Optional unknown questions are skipped. Required free-text questions can be drafted from the resume, profile, and non-sensitive standing answers, then checked with `validate_prose`. Arbitration, visa or sponsorship not already answered, salary not already answered, EEO, criminal history, and start date are never drafted. Each answer records `source` (`standing`, `profile`, `answer_bank`, `llm`) and the review page shows LLM drafts with a confidence. `auto_submit_allow_llm_answers` defaults to true. A draft below 0.75, or any draft when that setting is off, blocks auto-submit. `auto_submit_strong_only` defaults to false. New preference rows default `auto_submit_min_score` to 0.65. Existing rows keep their stored score.

**Submit all eligible** uses the same gates as auto-submit except that the auto-submit toggle itself is not required, because the click is the consent. The global live switch, score, label, allowlist, cap, cooldown, required answers, form, and confidence gates still apply.

## Fact lock

Extraction and tailoring share one rule: if the source text does not contain it, it is not a fact.

1. Resume text is extracted with `pypdf` (no LLM).
2. If the user has a key or the platform key is under quota, the model returns structured experience, projects, skills, and education.
3. `ground_facts` drops any company, school, project, bullet, or metric number that does not appear in the resume text.
4. The user edits and locks the facts. That JSON becomes the `Profile` the existing tailor uses.
5. `tailor_job` copies bullets verbatim. The model may draft only the summary and the cover note. `validate_prose` rejects new numbers, dates, employers, seniority upgrades, and named projects. On failure the deterministic template, built only from profile strings, is kept. The rejected draft is stored on the application.

Without an API key, extraction leaves skills that literally occur in the text and asks the user to type roles. Tailoring still runs on the locked profile with the deterministic summary and cover note.

## Scaling

Phase 1 is a single worker process and a single Postgres. That is enough for one user at 20 applications a day: discovery is global and runs once per hour, but only the boards whose shard matches that UTC hour, so each board is fetched once a day. Scoring runs once per onboarded user per hour, on unscored postings only, then a small LLM shortlist. Apply is capped per user per day and paced across waking hours. `shortlist_jobs` can narrow that set with pgvector, and it is not on the scoring path: the prefilter is meant to see every unscored posting.

The board list lives in `src/jobpilot/data/boards.json` (Greenhouse, Lever, and Ashby tokens, each with `enabled`). The worker inserts missing rows into `job_sources` and does not turn a disabled row back on. `scripts/validate_boards.py` GETs each public listing and drops tokens that return 404 or 410.

### `daily_pipeline_stats`

`public.daily_pipeline_stats` is a `security_invoker` view. `authenticated` and `anon` cannot select it. `service_role` can. A nightly digest should read it with the service connection. One row is one UTC day for one user. A day that only discovered jobs, with no scoring or applications, has a single row whose `user_id` is null.

| Column | Meaning |
| --- | --- |
| `day` | UTC date |
| `user_id` | Tenant. Null only on a discovery-only day |
| `discovered` | Jobs first inserted that day. The same global count is repeated on every user row for that day |
| `scored` | `user_job_matches` rows scored that day |
| `matched_strong` | Those rows with label `strong` |
| `matched_partial` | Those rows with label `partial` |
| `matched_reject` | Those rows with label `reject` or `filtered` |
| `matched_other` | Any other label |
| `matched_by_label` | JSON object `{strong, partial, reject, other}` with the same counts |
| `prepared` | Pipeline applications created that day |
| `submitted` | Applications in `submitted` or `submit_unconfirmed`, dated by `submitted_at` or else `updated_at` |
| `held` | `needs_you` applications touched that day |
| `held_by_reason` | JSON object mapping the hold reason (or notes, or `unspecified`) to that count |

When that saturates:

- Run more worker replicas. `SKIP LOCKED` is the coordination. No extra lock service.
- Move live Playwright to a separate pool so a slow browser fill does not block scoring. The queue kind already separates them.
- Add a read replica for the web's list pages if Postgres CPU on `jobs` becomes the limit. RLS still applies on the primary for writes.
- Partition `jobs` by discovered month only if the catalog reaches tens of millions. Until then the content hash and the vector index are the right indexes.
- The queue table can be swapped for pgmq later. Claim and complete are isolated in `jobpilot.worker.queue`. pgmq was not chosen for phase 1 because it is an extension the RLS tests and a stock Postgres do not have. Redis would be a second datastore to operate for no gain at this volume.

The web tier is stateless and scales on Vercel. Sessions are cookies. There is no in-memory user state.

## Cost controls

- The prefilter and the feature-hash embedding are local. Most postings never reach a model.
- LLM calls happen for scoring survivors and for one tailor draft per prepared application, plus resume extraction once per upload.
- Each call records an estimated token count (`characters / 4`) against `usage_monthly`. Platform-key users stop receiving model calls at `quota_limits.monthly_token_cap` (default 200_000). `MONTHLY_TOKEN_CAP`, when set on the worker, overrides that row. A bring-your-own OpenAI key is stored as `user_secrets` ciphertext and is checked before the platform key. Its usage is written to `byo_tokens_in` and `byo_llm_calls` and does not increment `tokens_in` or the platform cap. When the platform cap is exhausted and no user key is stored, scoring and drafts fall back to the deterministic path and required free-text questions stay in `needs_you`.
- Discovery stores a bounded number of postings per source (`DISCOVER_LIMIT`, default 80).
- Prepare builds at most `PREPARE_LIMIT` packets per user per refresh (default 24), ordered by score and recency, and stops once that user has `max(PREPARE_LIMIT, daily_cap + 8)` pipeline applications created that day. A cap of 20 therefore gets 24 packets on the first refresh and up to 4 more later the same day.
- Daily application cap is per user.
- The hourly enqueue cap blocks a runaway client.

## Deployment

| Piece | Where | Notes |
| --- | --- | --- |
| Web | Vercel | Root `apps/web`. Set the public Supabase URL and anon key. Set `WORKER_URL` for the key proxy |
| Database, auth, storage | Supabase | Apply `supabase/migrations`. Enable Google under Authentication if you want that button. Point Auth site URL at the Vercel domain |
| Worker | Railway, Fly, or Render | One service from `services/worker/Dockerfile`. Set `DATABASE_URL` to the Supabase direct Postgres URI (not the anon key). Scale by adding replicas, not by exposing extra ports |
| Email | Resend | Optional. Unset means notifications stay in-app |

Details, local commands, and the full variable list are in [DEPLOY.md](DEPLOY.md) and the root `.env.example`.

Local development is `supabase start` plus `docker compose up --build`. The Supabase CLI runs its own Auth, Storage, Postgres, and Inbucket stack. Compose runs the worker and the web and points the worker at that database. The CLI (`jobpilot discover`) does not need any of it.

## Privacy and ethics

Jobpilot is for a short list of roles a person would actually take. It is not a spray cannon.

- Discovery reads public board APIs and feeds the operator configures. The operator is responsible for each site's terms. The worker sends a identifiable user agent and a delay between boards.
- A human approves each packet unless they explicitly opt into auto-apply. The default action is a dry-run.
- The worker does not solve captchas, does not buy solves, and does not store ATS passwords. A wall becomes `needs_you` plus the link.
- Workday and other unsupported ATSs are manual. The `/api/extension/profile` route exists so a later Chrome extension can autofill inside the user's own browser, where they are already logged in. The server still never sees the employer password.
- Answers come from the user's bank. Unknown questions wait. They are not guessed.
- Tailored text that fails the fact lock is not shown as truth.
- A user can delete the account and the personal rows, files, secrets, and auth user that go with it.
- Platform operators can read the database if they hold the service connection. That is the same trust boundary as any hosted Postgres. Do not add a second copy of resumes in logs.

## Why this shape

The target layout (Next.js, a Python worker, Supabase, RLS, pgvector, a Postgres queue) matches the engine we already have and the stack the owner deploys. Two choices are deliberate deviations:

1. A `work_queue` table with `SKIP LOCKED`, not pgmq, procrastinate, or Redis. One database, the same retry and idempotency semantics, and tests that run on stock Postgres. The queue module is the seam if pgmq becomes worth the extension later.
2. The CLI stays on SQLite. Forcing the CLI through Postgres would break the self-hosted quickstart and the existing tests. The shared code is the pure pipeline (`score_job`, `tailor_job`, `apply_html`, discovery parsers), which both the CLI and the worker call.

Live unattended submit exists, but the UI's primary approve action is a dry-run. That matches the phase 1 acceptance bar (see the result, track it) and keeps a shared demo from submitting to real employers by accident. Set auto-apply, or use the submit action, when a submission is actually wanted.
