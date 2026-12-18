-- Options, checkbox/multi-select shape, and follow-up context for the question inbox.
-- Existing rows keep an empty object. The worker fills detail the next time it queues a question.

alter table public.pending_questions
  add column if not exists detail jsonb not null default '{}'::jsonb;
