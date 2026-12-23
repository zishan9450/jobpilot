# Jobpilot roadmap

Phase 1 is the product a second person can sign up for. Later phases add reach and a business, without relaxing the fact lock or the rule that the worker never stores an ATS password.

## Phase 1 — multi-tenant product (this branch)

Shipped when a new user can sign up locally, upload a resume, review extracted facts, set preferences, see scored matches from public Greenhouse, Lever, and Ashby boards, open a prepared application, approve a dry-run, and track it on a board that another user cannot read.

- Supabase Auth: email magic link and Google OAuth (Google needs the owner's client id).
- Postgres with RLS on every user table, private storage, pgvector for the local job embedding.
- Worker reuses the Python engine: discover, score, tailor, fact lock, answers, apply adapters.
- Approval queue, tracker, answer bank, pending-question inbox, settings.
- Optional bring-your-own OpenAI key, encrypted at rest. Otherwise the platform key with a monthly cap.
- Pluggable email (Resend). In-app notifications always.
- Dry-run apply by default. Live submit only after approval or opt-in auto-apply, Greenhouse / Lever / Ashby only, daily cap, captcha and login become `needs_you`.
- Account deletion.
- CLI still works for one self-hosted profile.
- CI: ruff, pytest, web typecheck and unit tests, RLS tests against Postgres.
- Dockerfiles, compose, deploy notes.

Explicitly not in phase 1: billing, an admin console, a Chrome extension binary, Gmail reply tracking per tenant, captcha solving, Workday automation.

## Phase 2 — reach the person where the form actually is

Build these when phase 1 has real users and the approval loop is trusted. Each item is independent.

### Chrome extension autofill

The application page for many ATSs is a logged-in session in the user's browser. The unpacked Manifest V3 extension in `extension/` should:

- Authenticate with a hashed extension token, or with the signed-in web session on `/api/extension/*`.
- Fill Greenhouse, Lever, and Ashby forms locally, including the tailored resume PDF.
- Never send the page's password fields anywhere. The content script skips `input[type=password]`.
- Leave CAPTCHA and the employer Submit button to the person. JobPilot does not bypass either.
- Post the outcome back through `POST /api/extension/applications/[id]/complete`.

The worker stays responsible for boards it can reach without a personal login. The extension is responsible for everything else. That split is why Workday is `manual` in phase 1 instead of a half-built server adapter.

### Gmail reply tracking per user

The CLI classifier in `src/jobpilot/track/gmail.py` already labels rejection, offer, interview, and recruiter mail. Phase 2 stores a per-user OAuth refresh token (encrypted, same vault as the OpenAI key) with the readonly Gmail scope only, and runs the classifier on a schedule. It may move an application forward only when the row is already `submitted` or `interviewing`. Offer and rejected stay terminal. The CLI token path remains for self-hosters.

### Billing

Stripe customer on `profiles`, a `plans` table, and webhooks the worker verifies with the Stripe signing secret. Sensible plans: free (tight token cap, dry-run only, low daily cap) and paid (higher cap, auto-apply allowed). Enforce the plan in `quota_limits` and in `enqueue_work`, not only in the UI. Do not gate account deletion on a subscription.

### Admin

A separate `admin` role, not a flag on the user that RLS would let them set. Admin reads aggregate counts (users, queue depth, token spend, error rate) and can disable a source or a user. Admin cannot read resume text or answer banks by default; that access should be an explicit, audited break-glass function.

### More sources

Additional public feeds behind `job_sources` rows. No new ATS submit adapter without the same dry-run, fact lock, and `needs_you` behavior. Company career pages that forbid automation stay off.

## Phase 3 — operate it as a product

- Per-tenant budgets and alerting when the platform OpenAI spend jumps.
- A second worker pool for Playwright so browser fills do not delay scoring.
- Stronger resume parsing (layout-aware) while keeping the grounding check.
- Team seats only if a real customer asks. That is a new tenancy key (`org_id`) and a migration, not a column sprinkled through policies in a hurry.
- SOC-style basics once other people's resumes are in the database: encryption at rest (Supabase provides disk encryption), access logs on the service role, a published deletion SLA, and a short privacy note in the product.

## Out of scope unless the ethics decision changes

- Captcha-solving vendors.
- Storing or asking for employer-site passwords.
- Sending applications the user has not approved and has not opted into via auto-apply.
- Inventing employment history to raise a match score.
