# Jobpilot

A multi-tenant job search. People sign up, lock the facts on their resume, and Jobpilot finds public roles, writes a tailored application that is not allowed to invent facts, and applies only after they approve it. Each account has its own profile, tracker, answer bank, and settings. The same Python engine still runs as a single-user CLI for self-hosters.

The design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). What comes next is in [docs/ROADMAP.md](docs/ROADMAP.md). Deploy steps and every environment variable are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Web quickstart

Requires Docker, Node 20+, and the [Supabase CLI](https://supabase.com/docs/guides/cli).

```bash
cp .env.example .env
cp apps/web/.env.example apps/web/.env.local
npx supabase start
npx supabase status
```

Put the API URL, anon key, service role key, and JWT secret into `.env` and `apps/web/.env.local`. Generate `APP_ENCRYPTION_KEY` and `WORKER_TOKEN` as described in `.env.example`. `OPENAI_API_KEY` is optional; without it, scoring and tailoring stay on the local pre-filter and the locked template.

```bash
docker compose up --build
```

Open http://localhost:3000, sign in with an email, and read the magic link at http://localhost:54324. Upload a resume, correct the extracted facts, set preferences, and run **Find jobs now**. The seeded sources are the public Databricks (Greenhouse), Wealthfront (Lever), and Notion (Ashby) boards. Approve a prepared application to see a dry-run. Nothing is submitted. A second account cannot see the first account's rows; `pytest tests/rls` checks that.

Without Docker, after `supabase start`:

```bash
pip install -e ".[worker]"
uvicorn jobpilot.worker.app:app --port 8000
npm --prefix apps/web install
npm --prefix apps/web run dev
```

| Variable | Who needs it |
| --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Web |
| `WORKER_URL` | Web server, only for bring-your-own OpenAI keys |
| `DATABASE_URL` | Worker. Database owner URL. Never expose it to the browser |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Worker, to read private resumes |
| `SUPABASE_JWT_SECRET` | Worker, to verify the user token on key storage |
| `APP_ENCRYPTION_KEY` | Worker, Fernet key for optional user API keys |
| `OPENAI_API_KEY` | Worker or CLI. Platform key. Empty is allowed |
| `WORKER_TOKEN` | Operator calls to `POST /v1/run` |
| `RESEND_API_KEY`, `RESEND_FROM` | Optional email |

## CLI

The CLI is still a self-hosted search for one person. It collects public postings, ranks them against a locked profile, writes a resume that is not allowed to invent facts, and fills Greenhouse, Lever, and Ashby forms in dry-run until you explicitly confirm a submit.

The working name is **Jobpilot**. **Keel** is the shorter alternative if you want the name to point at the fact lock: the YAML profile is what keeps a tailored resume upright.

This is a portfolio project for Zishan Ahmad, a data engineer (Python, SQL, PySpark, TypeScript, LLM apps). The checked-in profile is a fictional candidate, Avery Shah. Replace it with your own before you point it at roles you want.

Jobpilot is an independent MIT implementation. The idea of a personal discover-to-apply pipeline is in the same family as [ApplyPilot](https://github.com/ibarrajo/ApplyPilot) and products like JobCopilot. The code here is original.

## Ethics

Jobpilot is for a short list of roles you would actually take.

- Discovery reads public job-board APIs and feeds you configure. You are responsible for following each site's terms.
- The default apply mode is **dry-run**. It fills a review and stops. Nothing is submitted.
- Submit requires `--mode submit --confirm SUBMIT`. The confirmation word is checked in the CLI and again in the filler, so a stray flag cannot click the button.
- There is a daily cap (`apply.max_per_run`, default 5). `jobpilot run` never submits.
- Screening answers come from your answer bank. Unknown questions are queued for you to answer once. They are not invented.
- A login wall or captcha pauses the run. If you are at a terminal, Jobpilot opens a headed browser and waits. You solve the check. Jobpilot does not call a captcha-solving service.
- Sessions are Playwright storage state (cookies and local storage) per ATS host. Passwords are never written to disk, the database, or the review file.
- Workday, SmartRecruiters, iCIMS, Taleo, and SuccessFactors are detected and marked manual.
- A privacy-consent checkbox is shown in the review and is ticked only as part of a confirmed submit.

## Go-live checklist

Live submit stays off until you do this. Do not point the mock script at a real employer.

1. Apply `supabase/migrations/20261216190000_auto_apply_ready.sql`, `supabase/migrations/20261216203000_pipeline_scale.sql`, and `supabase/migrations/20261223140000_quick_finish_extension.sql` (`supabase db push`). The first adds the strong-only and LLM-answer settings, sets the default auto-submit score for **new** preference rows to 0.65, and records bring-your-own token use separately. Existing rows keep their score. The second adds `auto_submit_min_label` (default `partial`), `timezone` (default `Asia/Kolkata`), and `daily_pipeline_stats`. It does not rewrite stored scores. The third adds hashed Chrome extension tokens and the Quick-Finish RPCs.
2. Redeploy the worker and the web app. Leave `JOBPILOT_ALLOW_LIVE_SUBMIT` unset or `0`. If the worker has `PREPARE_LIMIT` set below 24, raise it to 24 or unset it so the new default applies. Do not change that until this build is the one deployed.
3. Run `python scripts/mock_ats_submit.py`. It must print `submitted=True` and a confirmation from the local mock form.
4. Set `JOBPILOT_ALLOW_LIVE_SUBMIT=1` on the worker only, then restart it.
5. Optional: set `MONTHLY_TOKEN_CAP` on the worker. Unset keeps `quota_limits.monthly_token_cap` (default 200000). A key saved in Settings is encrypted and its usage does not spend that cap.
6. In Settings, turn on auto-submit and set these exact values: `auto_submit_min_label=partial`, `auto_submit_min_score=0.55`, `daily_application_cap=20`. Leave the timezone as `Asia/Kolkata` (09:00–21:00 pacing). **Submit all eligible** on the dashboard uses the same gates without requiring the auto-submit toggle. Approve + SUBMIT still sends one application you already approved.
7. Captcha, login, an unsupported ATS, and a form missing name, email, or a PDF resume stay on `needs_you` and are not sent. CAPTCHA holds stay in Quick-Finish until you finish them in Chrome. Other holds can be re-evaluated up to 3 times.
8. Load the unpacked `extension/` folder or install the Chrome Web Store build, open `/quick-finish`, and click **Connect Extension**. The public privacy policy is `/privacy`.

## How it fits together

```mermaid
flowchart LR
  subgraph sources [Public sources]
    GH[Greenhouse API]
    LV[Lever API]
    AS[Ashby API]
    FEEDS[RSS and JSON feeds]
  end
  GH --> Discover
  LV --> Discover
  AS --> Discover
  FEEDS --> Discover
  Discover --> DB[(SQLite)]
  Profile[Locked profile YAML] --> Score
  DB --> Score
  Score --> Pre[Keyword and hashing pre-filter]
  Pre --> LLM[OpenAI-compatible, Gemini, or Ollama]
  LLM --> DB
  Profile --> Tailor
  DB --> Tailor
  Tailor --> Check[Fact validator]
  Check --> DB
  Answers[Answer bank] --> Apply
  DB --> Apply
  Apply --> Review[Dry-run review]
  Review -->|confirm SUBMIT| Browser[Playwright adapters]
  Browser -->|login or captcha| Person[Headed pause]
  Person --> Session[Cookie jar per host]
  DB --> Track
  Gmail[Gmail read-only] --> Track
  Track --> Report[HTML report]
```

The pre-filter is local: skill and title overlap, plus a 256-dimension feature-hash embedding. Postings under the threshold, and anything that hits a dealbreaker, never go to an LLM. Dealbreakers in the sample profile are night shifts and a requirement of 4 or more years.

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
jobpilot discover --limit 20
jobpilot score --no-llm
jobpilot tailor --limit 3 --no-llm
jobpilot track report
```

A fresh clone uses `config/jobpilot.example.yaml`, `config/profile.example.yaml`, and `config/answers.example.yaml`. Copy them when you want your own companies and facts:

```bash
cp config/jobpilot.example.yaml config/jobpilot.yaml
cp config/profile.example.yaml config/profile.yaml
cp config/answers.example.yaml config/answers.yaml
```

Paths in the YAML are relative to the working directory. Secrets stay in `.env`, which is gitignored.

| Command | What it does |
| --- | --- |
| `jobpilot discover` | Pull Greenhouse, Lever, and Ashby boards, plus optional feeds, into SQLite. `--limit N` keeps the N closest roles per source. |
| `jobpilot score` | Rank stored postings. `--no-llm` stays on the local pre-filter. |
| `jobpilot tailor` | Write `data/tailored/<job>/resume.md` and `cover.md`. Invented claims are rejected. |
| `jobpilot answers` | `import`, `list`, `pending`, `add`. |
| `jobpilot apply` | Fill a form. Dry-run unless you pass `--mode submit --confirm SUBMIT`. |
| `jobpilot track` | `list`, `update`, `report`, `gmail`. |
| `jobpilot run` | Discover, score, tailor, and write the HTML report. Does not submit. |

Browser fills are optional:

```bash
pip install -e ".[apply]"
playwright install chromium
jobpilot apply --job-id greenhouse:databricks:123 --browser
```

The Streamlit page reads the same database:

```bash
pip install -e ".[dashboard]"
streamlit run src/jobpilot/dashboard.py
```

## The fact lock

`config/profile.example.yaml` is the only source of companies, titles, dates, metrics, and projects. The resume body is assembled from those bullets verbatim. The model may only draft the summary and the cover note, and both are checked before they are saved.

A draft is rejected when it contains any of the following that the profile does not:

- a number, including written-out metrics such as "forty percent"
- a month or year that is not a start or end date
- an employer, including "I worked at …" and "I joined …"
- a seniority upgrade such as "Senior Data Engineer" when the profile says "Data Engineer"
- growth wording such as "doubled" or "tripled"
- a quoted or "built the …" project name

Mentioning the company you are applying to is allowed. Claiming you worked there is not. If the draft fails, Jobpilot keeps a deterministic summary and cover note built only from profile strings, and it stores the rejected draft next to the validation report. `--strict` drops the job instead of falling back.

The saved resume from a real Databricks posting (fictional profile, no LLM key):

```markdown
# Avery Shah
Bengaluru, India · avery.shah@example.com · +91-00000-00000

## Summary
Data Engineer using Python, SQL, PySpark, TypeScript. Current role at Northwind Analytics.

## Experience
### Data Engineer — Northwind Analytics
2022-06 – present · Bengaluru, India
- Cut nightly ETL from 4 hours to 45 minutes for the analytics warehouse.
- Ran a PySpark job over 12 TB per day of event data.
- Added a SQL test suite of 86 checks in dbt.
```

The cover note names the target role and then quotes a locked bullet. It does not add a percentage the profile never stated.

## Example output

Run on 8 December 2026 against the public Databricks (Greenhouse), Wealthfront (Lever), and Notion (Ashby) boards, with the fictional profile and no API key. `--limit` at that time stored the first rows from each payload; current builds keep the closest rows instead.

```text
$ jobpilot discover --limit 40
Databricks (greenhouse): fetched 40, inserted 38, updated 2, duplicates 0
Wealthfront (lever): fetched 17, inserted 15, updated 2, duplicates 0
Notion (ashby): fetched 40, inserted 38, updated 2, duplicates 0

$ jobpilot score --no-llm
Scored 92 with prefilter. Rejected 31. Filtered 43. LLM errors 0.
 0.42  partial   Associate Forward Deployed Engineer (FDE) @ Databricks
 0.37  partial   Associate Forward Deployed Engineer @ Databricks
 0.32  weak      Security Engineer, Detection and Response @ Notion
 0.00  reject    Software Engineer, AI Connections @ Notion
       dealbreaker: requires 10+ years (limit is under 4)
 0.00  reject    Account Executive @ Databricks
       dealbreaker: requires 5+ years (limit is under 4)
```

Dry-run against the Greenhouse fixture, using the tailored resume for that Databricks job:

```text
$ jobpilot apply --job-id greenhouse:databricks:8686204002 \
    --fixture tests/fixtures/greenhouse_form.html
needs_answers: data/reviews/greenhouse_databricks_8686204002.json
screening questions are waiting in the answer queue
Did not click submit.
```

| Field | Action | Source | Value |
| --- | --- | --- | --- |
| First Name | fill | profile | Avery |
| Last Name | fill | profile | Shah |
| Email | fill | profile | avery.shah@example.com |
| Resume/CV | upload | profile | `data/tailored/greenhouse_databricks_8686204002/resume.md` |
| Are you authorized to work in India? | fill | answer bank | Yes. I am an Indian citizen and do not need sponsorship. |
| Why do you want to work here? | queue | queued | unanswered |
| Privacy consent | consent | human | ticked only after `SUBMIT` |

`jobpilot answers pending` prints the queued question. `jobpilot answers add --question "..." --answer "..."` writes it to SQLite and the YAML file. The next dry-run reuses it.

`jobpilot track report` writes `data/report.html`, a single file with no external assets.

## Configuration

`config/jobpilot.example.yaml` points at three public boards:

- Databricks on Greenhouse: `https://boards-api.greenhouse.io/v1/boards/databricks/jobs`
- Wealthfront on Lever: `https://api.lever.co/v0/postings/wealthfront?mode=json`
- Notion on Ashby: `https://api.ashbyhq.com/posting-api/job-board/notion`

RSS and JSON feeds (We Work Remotely, Remotive) are in the file with `enabled: false`. Turn them on when you want them. One failing source does not stop the others. The same company, title, and location from two sources is stored once.

Set `score.provider` to `openai`, `gemini`, `ollama`, or `none`.

- `openai` is any OpenAI-compatible chat API. `OPENAI_BASE_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL` come from the environment.
- `gemini` uses the Generative Language API and `GEMINI_API_KEY`.
- `ollama` posts to a local `ollama serve`. No key.

If the provider is `none` or the key is missing, score and tailor keep working on the local pre-filter and the locked template.

Gmail is off unless `GMAIL_ACCESS_TOKEN` is set. The token needs only the `https://www.googleapis.com/auth/gmail.readonly` scope. `jobpilot track gmail` classifies recent mail as rejection, offer, interview, recruiter, or other, and moves an application forward only after it is already in review or submitted. Offer and rejected are terminal.

## Layout

```text
src/jobpilot/
  cli.py              discover | score | tailor | answers | apply | track | run
  discover/           Greenhouse, Lever, Ashby, RSS, JSON
  score/              pre-filter and LLM providers
  tailor/             locked resume assembly and the fact checker
  answers/            fuzzy match and the pending queue
  apply/              ATS detection, field mapping, dry-run, Playwright
  track/              statuses, Gmail classification, HTML report
  dashboard.py        optional Streamlit view
config/               example profile, answers, and boards
tests/fixtures/       board JSON and form HTML, no live sites
```

## Tests

```bash
pip install -e ".[dev]"
ruff check src tests
pytest
```

CI runs that on Python 3.11 and 3.12. The tests cover scoring and dealbreakers, fact rejection, answer matching, Greenhouse/Lever/Ashby field mapping, Workday and captcha stops, dedupe, the Gmail classifier, and a dry-run through the CLI against the Greenhouse fixture. They do not call live sites. `JOBPILOT_LIVE=1 pytest tests/test_live_discover.py` hits the public Cloudflare Greenhouse board.

## Limitations

- Application pages are often rendered in the browser. A dry-run without `--browser` maps the HTML the server returns, which may be a shell. `--browser` needs Playwright and Chromium.
- The fact checker is deterministic. It catches ungrounded numbers, dates, employers, inflated titles, and named projects. A paraphrase that avoids all of those signals can pass. The experience and project sections cannot drift, because those lines are copied from the profile.
- "4+ years" is a dealbreaker only when the phrase sits near words like "experience" or "required". Unusual wording can be missed.
- Answer matching uses fuzzy string similarity plus a conflict list (India vs Germany, Python vs SQL, night vs day). A paraphrase under the threshold is queued instead of guessed.
- Unsupported ATSs are manual. There is no general "fill any form" adapter.
- The Gmail token is an access token you supply. It expires, and Jobpilot does not refresh it.
- The sample profile, phone number, and employers are placeholders.

## License

MIT. See [LICENSE](LICENSE).
