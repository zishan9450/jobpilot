"""Postgres access for the worker. The connection bypasses RLS."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

from jobpilot.apply.limits import SubmitEvent, cap_count, company_blocked
from jobpilot.models import JobPosting
from jobpilot.profile import Profile, profile_from_mapping
from jobpilot.score.prefilter import hash_embed
from jobpilot.textutil import canonical_apply_url, content_hash

EMBED_DIMS = 256


def mark_worker(conn: psycopg.Connection) -> None:
    """Session-scoped. A transaction-local flag dies before the next autocommit statement."""
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")


def connect(database_url: str) -> psycopg.Connection:
    # Autocommit so a queue item does not hold one transaction open across HTTP calls.
    # clock_timestamp() is statement time, so timings stay honest across HTTP calls.
    conn = psycopg.connect(database_url, row_factory=dict_row, autocommit=True)
    mark_worker(conn)
    return conn


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in values) + "]"


class Store:
    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def actor(self) -> None:
        mark_worker(self.conn)

    def upsert_job(self, job: JobPosting) -> str:
        digest = content_hash(job.company, job.title, job.location)
        url_key = canonical_apply_url(job.url)
        if url_key:
            other_url = self.conn.execute(
                "select id from jobs where apply_url_key = %s and id <> %s",
                (url_key, job.id),
            ).fetchone()
            if other_url is not None:
                return "duplicate"
        other = self.conn.execute(
            "select id from jobs where content_hash = %s and id <> %s",
            (digest, job.id),
        ).fetchone()
        if other is not None:
            return "duplicate"
        existing = self.conn.execute("select id from jobs where id = %s", (job.id,)).fetchone()
        blob = f"{job.title}\n{job.location}\n{job.description}"
        embedding = vector_literal(hash_embed(blob, EMBED_DIMS))
        description = job.description[:50000]
        self.conn.execute(
            """
            insert into jobs (
              id, source, external_id, company, board, title, location, is_remote,
              url, description, department, posted_at, content_hash, apply_url_key, raw, embedding, discovered_at
            ) values (
              %s, %s, %s, %s, %s, %s, %s, %s,
              %s, %s, %s, %s, %s, %s, %s, %s::vector, clock_timestamp()
            )
            on conflict (id) do update set
              title = excluded.title,
              location = excluded.location,
              is_remote = excluded.is_remote,
              url = excluded.url,
              description = excluded.description,
              department = excluded.department,
              posted_at = excluded.posted_at,
              content_hash = excluded.content_hash,
              apply_url_key = excluded.apply_url_key,
              raw = excluded.raw,
              embedding = excluded.embedding
            """,
            (
                job.id,
                job.source,
                job.external_id,
                job.company,
                job.board,
                job.title,
                job.location,
                job.remote,
                job.url,
                description,
                job.department,
                job.posted_at,
                digest,
                url_key,
                Json({} if len(json.dumps(job.raw, default=str)) > 80000 else job.raw),
                embedding,
            ),
        )
        return "updated" if existing else "inserted"

    def list_sources(self) -> list[dict[str, Any]]:
        try:
            rows = self.conn.execute(
                """
                select name, kind, board, url, enabled, options, http_etag, http_modified, last_fetched_at
                from job_sources where enabled order by name
                """
            ).fetchall()
        except psycopg.errors.UndefinedColumn:
            self.conn.rollback()
            rows = self.conn.execute(
                "select name, kind, board, url, enabled from job_sources where enabled order by name"
            ).fetchall()
            return [
                {**row, "options": {}, "http_etag": None, "http_modified": None, "last_fetched_at": None}
                for row in rows
            ]
        return list(rows)

    def ensure_board_sources(self) -> int:
        """Insert curated boards. A row the operator disabled is left disabled."""
        from jobpilot.discover.boards import load_boards, source_url

        added = 0
        for board in load_boards():
            row = self.conn.execute(
                """
                insert into job_sources (name, kind, board, url, enabled)
                values (%s, %s, %s, %s, %s)
                on conflict (kind, board, url) do nothing
                returning id
                """,
                (board.name, board.kind, board.board, source_url(board.kind, board.board), board.enabled),
            ).fetchone()
            if row is not None:
                added += 1
        return added

    def mark_source_fetched(self, kind: str, board: str, *, etag: str | None, modified: str | None) -> None:
        self.conn.execute(
            """
            update job_sources
            set last_fetched_at = clock_timestamp(),
                http_etag = coalesce(%s, http_etag),
                http_modified = coalesce(%s, http_modified)
            where kind = %s and board = %s
            """,
            (etag, modified, kind, board),
        )

    def disable_source(self, kind: str, board: str) -> None:
        self.conn.execute(
            "update job_sources set enabled = false where kind = %s and board = %s",
            (kind, board),
        )

    def ingest_hints(self) -> tuple[list[str], list[str]]:
        rows = self.conn.execute(
            """
            select pref.titles, pref.locations
            from profiles p
            join preferences pref on pref.user_id = p.user_id
            where p.onboarding_step = 'done'
            """
        ).fetchall()
        titles: list[str] = []
        places: list[str] = []
        for row in rows:
            titles.extend(str(item) for item in (row["titles"] or []) if item)
            places.extend(str(item) for item in (row["locations"] or []) if item)
        return titles, places

    def load_profile(self, user_id: str) -> Profile | None:
        row = self.conn.execute(
            """
            select
              p.full_name, p.email, p.phone, p.location, p.headline, p.links, p.notify_email,
              f.skills, f.experience, f.projects, f.education, f.locked,
              pref.titles, pref.locations, pref.remote, pref.salary_floor, pref.salary_currency,
              pref.seniority, pref.dealbreakers, pref.include_companies, pref.exclude_companies,
              pref.daily_application_cap, pref.auto_apply, pref.max_years_required, pref.min_score,
              pref.prepare_min_score
            from profiles p
            left join lateral (
              select * from profile_facts
              where user_id = p.user_id and locked
              order by locked_at desc nulls last
              limit 1
            ) f on true
            left join preferences pref on pref.user_id = p.user_id
            where p.user_id = %s
            """,
            (user_id,),
        ).fetchone()
        if row is None or not row["locked"]:
            return None
        data = {
            "person": {
                "name": row["full_name"],
                "email": row["email"],
                "phone": row["phone"],
                "location": row["location"],
                "links": row["links"] or {},
            },
            "headline": row["headline"] or "",
            "skills": list(row["skills"] or []),
            "experience": row["experience"] or [],
            "projects": row["projects"] or [],
            "education": row["education"] or [],
            "preferences": {
                "titles": list(row["titles"] or []),
                "locations": list(row["locations"] or []),
                "remote": row["remote"],
                "salary_floor": row["salary_floor"],
                "salary_currency": row["salary_currency"],
                "seniority": list(row["seniority"] or []),
                "dealbreakers": list(row["dealbreakers"] or []),
                "include_companies": list(row["include_companies"] or []),
                "exclude_companies": list(row["exclude_companies"] or []),
                "daily_application_cap": row["daily_application_cap"],
                "auto_apply": row["auto_apply"],
                "max_years_required": row["max_years_required"],
                "min_score": float(row["min_score"]) if row["min_score"] is not None else 0.28,
                "prepare_min_score": float(row["prepare_min_score"])
                if row["prepare_min_score"] is not None
                else 0.5,
            },
        }
        return profile_from_mapping(data, source_path=f"user:{user_id}")

    def profile_contact(self, user_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            "select email, full_name, notify_email, onboarding_step from profiles where user_id = %s",
            (user_id,),
        ).fetchone()

    def save_profile_embedding(self, user_id: str, values: list[float]) -> None:
        literal = vector_literal(values)
        self.conn.execute(
            """
            update profile_facts
            set embedding = %s::vector
            where user_id = %s and locked
              and embedding is distinct from %s::vector
            """,
            (literal, user_id, literal),
        )

    def jobs_for_scoring(self, user_id: str, *, rescore: bool) -> list[JobPosting]:
        """Every stored posting the user has not scored yet, or all of them on a rescore.

        shortlist_jobs is intentionally not used here. The prefilter is a keyword
        pass over that full set; a vector neighborhood would drop matches it would
        have kept.
        """
        if rescore:
            rows = self.conn.execute("select * from jobs").fetchall()
        else:
            rows = self.conn.execute(
                """
                select jobs.* from jobs
                where not exists (
                  select 1 from user_job_matches m
                  where m.user_id = %s and m.job_id = jobs.id
                )
                """,
                (user_id,),
            ).fetchall()
        return [_job(row) for row in rows]

    def fresh_boards(self, hours: int = 6) -> set[str]:
        rows = self.conn.execute(
            """
            select board from jobs
            group by board
            having max(discovered_at) > clock_timestamp() - make_interval(hours => %s)
            """,
            (hours,),
        ).fetchall()
        return {str(row["board"]) for row in rows if row["board"]}

    def touch_lock(self, queue_id: str) -> None:
        self.conn.execute(
            "update work_queue set locked_at = clock_timestamp(), updated_at = clock_timestamp() where id = %s",
            (queue_id,),
        )

    def shortlist_jobs(
        self,
        user_id: str,
        embedding: list[float],
        limit: int,
        *,
        rescore: bool = False,
    ) -> list[JobPosting]:
        rows = self.conn.execute(
            """
            with shortlist as (
              (
                select id from jobs
                where embedding is not null
                order by embedding <=> %s::vector
                limit %s
              )
              union
              (
                select id from jobs
                order by discovered_at desc
                limit %s
              )
              union
              (
                select job_id as id from user_job_matches
                where user_id = %s and %s
              )
            )
            select jobs.* from jobs
            join shortlist on shortlist.id = jobs.id
            where %s or not exists (
              select 1 from user_job_matches m
              where m.user_id = %s and m.job_id = jobs.id
            )
            """,
            (vector_literal(embedding), limit, limit, user_id, rescore, rescore, user_id),
        ).fetchall()
        return [_job(row) for row in rows]

    def preferences_newer_than_scores(self, user_id: str) -> bool:
        row = self.conn.execute(
            """
            select
              (select max(updated_at) from preferences where user_id = %s) as prefs_at,
              (select max(updated_at) from profile_facts where user_id = %s and locked) as facts_at,
              (select max(updated_at) from copilots where user_id = %s) as copilots_at,
              (select max(scored_at) from user_job_matches where user_id = %s) as scored_at
            """,
            (user_id, user_id, user_id, user_id),
        ).fetchone()
        if row is None or row["scored_at"] is None:
            return False
        latest = row["scored_at"]
        return bool(
            (row["prefs_at"] is not None and row["prefs_at"] > latest)
            or (row["facts_at"] is not None and row["facts_at"] > latest)
            or (row["copilots_at"] is not None and row["copilots_at"] > latest)
        )

    def upsert_match(
        self,
        user_id: str,
        record: Any,
        *,
        copilot_id: str | None = None,
        set_copilot: bool = False,
    ) -> None:
        self.conn.execute(
            """
            insert into user_job_matches (
              user_id, job_id, prefilter_score, embedding_score, llm_score, final_score,
              label, reasons, dealbreakers, matched_skills, model, llm_error, status, scored_at,
              copilot_id
            ) values (
              %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'matched', clock_timestamp(),
              %s
            )
            on conflict (user_id, job_id) do update set
              prefilter_score = excluded.prefilter_score,
              embedding_score = excluded.embedding_score,
              llm_score = excluded.llm_score,
              final_score = excluded.final_score,
              label = excluded.label,
              reasons = excluded.reasons,
              dealbreakers = excluded.dealbreakers,
              matched_skills = excluded.matched_skills,
              model = excluded.model,
              llm_error = excluded.llm_error,
              scored_at = clock_timestamp(),
              copilot_id = case when %s then excluded.copilot_id else user_job_matches.copilot_id end
            where user_job_matches.status <> 'dismissed'
            """,
            (
                user_id,
                record.job_id,
                record.prefilter_score,
                record.embedding_score,
                record.llm_score,
                record.final_score,
                record.label,
                Json(record.reasons),
                Json(record.dealbreakers),
                Json(record.matched_skills),
                record.model,
                record.llm_error,
                copilot_id,
                set_copilot,
            ),
        )

    def matches_to_prepare(self, user_id: str, min_score: float, limit: int) -> list[JobPosting]:
        rows = self.conn.execute(
            """
            select jobs.*
            from user_job_matches m
            join jobs on jobs.id = m.job_id
            where m.user_id = %s
              and m.status = 'matched'
              and m.label not in ('reject', 'filtered')
              and m.final_score >= %s
              and not exists (
                select 1 from applications a
                where a.user_id = m.user_id and a.job_id = m.job_id
              )
            order by m.final_score desc, jobs.discovered_at desc
            limit %s
            """,
            (user_id, min_score, limit),
        ).fetchall()
        return [_job(row) for row in rows]

    def get_job(self, job_id: str) -> JobPosting | None:
        row = self.conn.execute("select * from jobs where id = %s", (job_id,)).fetchone()
        return _job(row) if row else None

    def answers(self, user_id: str) -> list[tuple[str, str, list[str]]]:
        rows = self.conn.execute(
            "select question, answer, tags from answer_bank where user_id = %s order by updated_at",
            (user_id,),
        ).fetchall()
        return [(row["question"], row["answer"], list(row["tags"] or [])) for row in rows]

    def queue_question(
        self,
        user_id: str,
        job_id: str,
        application_id: str,
        question: str,
        normalized: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        from jobpilot.apply.mapping import is_option_only

        if is_option_only(question):
            return
        # A question that is still unknown must come back, even if an earlier
        # answer was stored against this job. Conflict updates refresh the
        # options and follow-up context the inbox renders.
        self.conn.execute(
            """
            insert into pending_questions (
              user_id, application_id, job_id, question, normalized, status, detail
            )
            values (%s, %s, %s, %s, %s, 'pending', %s)
            on conflict (user_id, job_id, normalized) do update set
              question = excluded.question,
              application_id = excluded.application_id,
              detail = excluded.detail,
              status = 'pending'
            """,
            (user_id, application_id, job_id, question, normalized, Json(detail or {})),
        )

    def save_application(
        self,
        user_id: str,
        job: JobPosting,
        *,
        status: str,
        ats: str,
        notes: str,
        resume_md: str,
        cover_note: str,
        summary: str,
        validation_ok: bool,
        violations: list[dict[str, str]],
        rejected_drafts: list[dict[str, Any]],
        used_fallback: bool,
        bullet_ids: list[str],
        review: dict[str, Any],
        copilot_id: str | None = None,
    ) -> str:
        self.actor()
        row = self.conn.execute(
            """
            insert into applications (
              user_id, job_id, company, title, url, status, ats, notes,
              resume_md, cover_note, summary, validation_ok, violations, rejected_drafts,
              used_fallback, bullet_ids, review, source, copilot_id
            ) values (
              %s, %s, %s, %s, %s, %s, %s, %s,
              %s, %s, %s, %s, %s, %s,
              %s, %s, %s, 'pipeline', %s
            )
            on conflict (user_id, job_id) do update set
              company = excluded.company,
              title = excluded.title,
              url = excluded.url,
              status = excluded.status,
              ats = excluded.ats,
              notes = excluded.notes,
              resume_md = excluded.resume_md,
              cover_note = excluded.cover_note,
              summary = excluded.summary,
              validation_ok = excluded.validation_ok,
              violations = excluded.violations,
              rejected_drafts = excluded.rejected_drafts,
              used_fallback = excluded.used_fallback,
              bullet_ids = excluded.bullet_ids,
              review = excluded.review,
              copilot_id = coalesce(excluded.copilot_id, applications.copilot_id)
            where applications.status in ('matched', 'prepared')
            returning id
            """,
            (
                user_id,
                job.id,
                job.company,
                job.title,
                job.url,
                status,
                ats,
                notes,
                resume_md,
                cover_note,
                summary,
                validation_ok,
                Json(violations),
                Json(rejected_drafts),
                used_fallback,
                Json(bullet_ids),
                Json(review),
                copilot_id,
            ),
        ).fetchone()
        if row is None:
            current = self.conn.execute(
                "select id from applications where user_id = %s and job_id = %s",
                (user_id, job.id),
            ).fetchone()
            if current is None:
                raise RuntimeError("application was not saved")
            return str(current["id"])
        return str(row["id"])

    def get_application(self, user_id: str, application_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            "select * from applications where user_id = %s and id = %s",
            (user_id, application_id),
        ).fetchone()

    def record_apply(
        self,
        user_id: str,
        application_id: str,
        *,
        status: str,
        ats: str,
        notes: str,
        review: dict[str, Any],
        result: dict[str, Any],
        submitted: bool,
    ) -> None:
        self.actor()
        self.conn.execute(
            """
            update applications set
              status = %s,
              ats = %s,
              notes = %s,
              review = %s,
              apply_result = %s,
              submitted_at = case when %s then clock_timestamp() else submitted_at end
            where user_id = %s and id = %s
            """,
            (status, ats, notes, Json(review), Json(result), submitted, user_id, application_id),
        )

    def save_facts(
        self,
        user_id: str,
        resume_id: str,
        facts: dict[str, Any],
        source_text: str,
        status: str,
        error: str | None,
    ) -> None:
        self.conn.execute(
            "delete from profile_facts where user_id = %s and resume_id = %s and not locked",
            (user_id, resume_id),
        )
        self.conn.execute(
            """
            insert into profile_facts (
              user_id, resume_id, skills, experience, projects, education,
              extraction_status, extraction_error, source_text, locked
            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, false)
            """,
            (
                user_id,
                resume_id,
                facts.get("skills") or [],
                Json(facts.get("experience") or []),
                Json(facts.get("projects") or []),
                Json(facts.get("education") or []),
                status,
                error,
                source_text[:200000],
            ),
        )
        self.conn.execute(
            "update profiles set onboarding_step = 'facts' where user_id = %s and onboarding_step = 'resume'",
            (user_id,),
        )

    def copilot_count(self, user_id: str) -> int:
        row = self.conn.execute(
            "select count(*) as n from copilots where user_id = %s",
            (user_id,),
        ).fetchone()
        return int(row["n"] if row else 0)

    def active_copilots(self, user_id: str) -> list[dict[str, Any]]:
        return list(
            self.conn.execute(
                """
                select * from copilots
                where user_id = %s and status = 'active'
                order by created_at
                """,
                (user_id,),
            ).fetchall()
        )

    def load_copilot(self, user_id: str, copilot_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            "select * from copilots where user_id = %s and id = %s",
            (user_id, copilot_id),
        ).fetchone()

    def match_copilot_id(self, user_id: str, job_id: str) -> str | None:
        row = self.conn.execute(
            """
            select copilot_id::text as copilot_id
            from user_job_matches
            where user_id = %s and job_id = %s
            """,
            (user_id, job_id),
        ).fetchone()
        if row is None or not row["copilot_id"]:
            return None
        return str(row["copilot_id"])

    def primary_resume(self, user_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            """
            select storage_path, filename, mime_type
            from resumes
            where user_id = %s
            order by is_primary desc, created_at desc
            limit 1
            """,
            (user_id,),
        ).fetchone()

    def open_applications(self, user_id: str) -> list[dict[str, Any]]:
        return list(
            self.conn.execute(
                """
                select id::text as id, status
                from applications
                where user_id = %s
                  and status in ('prepared', 'approved', 'needs_you')
                order by updated_at
                """,
                (user_id,),
            ).fetchall()
        )

    def enqueue_evaluations(self, user_id: str) -> int:
        """Re-plan held and prepared applications. One queued job per application."""
        rows = self.open_applications(user_id)
        queued = 0
        for row in rows:
            held = self.conn.execute(
                """
                select coalesce(review->>'hold_reason', notes, '') as hold,
                       coalesce(review->>'human_challenge', '') as challenge
                from applications
                where user_id = %s and id = %s
                """,
                (user_id, row["id"]),
            ).fetchone()
            blob = f"{(held or {}).get('hold', '')} {(held or {}).get('challenge', '')}".casefold()
            if "captcha" in blob:
                continue
            application_id = str(row["id"])
            key = f"evaluate:{application_id}"
            self.conn.execute(
                """
                insert into work_queue (kind, user_id, payload, idempotency_key)
                values (
                  'evaluate_application',
                  %s::uuid,
                  jsonb_build_object('application_id', %s::text),
                  %s::text
                )
                on conflict (user_id, idempotency_key)
                  where status in ('queued', 'running') and user_id is not null
                  do nothing
                """,
                (user_id, application_id, key),
            )
            queued += 1
        return queued

    def resume_row(self, user_id: str, resume_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            "select * from resumes where user_id = %s and id = %s",
            (user_id, resume_id),
        ).fetchone()

    def mark_resume_text(self, resume_id: str, text: str) -> None:
        self.conn.execute(
            "update resumes set extracted_text = %s where id = %s",
            (text[:200000], resume_id),
        )

    def usage(self, user_id: str) -> tuple[int, int, int, int]:
        period = datetime.now(timezone.utc).strftime("%Y-%m")
        used = self.conn.execute(
            "select tokens_in, llm_calls from usage_monthly where user_id = %s and period = %s",
            (user_id, period),
        ).fetchone()
        cap = self.conn.execute(
            "select monthly_token_cap, monthly_llm_call_cap from quota_limits where user_id = %s",
            (user_id,),
        ).fetchone()
        tokens = int(used["tokens_in"]) if used else 0
        calls = int(used["llm_calls"]) if used else 0
        token_cap = int(cap["monthly_token_cap"]) if cap else 200000
        call_cap = int(cap["monthly_llm_call_cap"]) if cap else 400
        return tokens, calls, token_cap, call_cap

    def add_usage(self, user_id: str, tokens: int, calls: int, *, byo: bool = False) -> None:
        period = datetime.now(timezone.utc).strftime("%Y-%m")
        if byo:
            # Meter the user's own key without spending the platform cap.
            self.conn.execute(
                """
                insert into usage_monthly (
                  user_id, period, tokens_in, tokens_out, llm_calls, byo_tokens_in, byo_llm_calls
                ) values (%s, %s, 0, 0, 0, %s, %s)
                on conflict (user_id, period) do update set
                  byo_tokens_in = usage_monthly.byo_tokens_in + excluded.byo_tokens_in,
                  byo_llm_calls = usage_monthly.byo_llm_calls + excluded.byo_llm_calls
                """,
                (user_id, period, tokens, calls),
            )
            return
        self.conn.execute(
            """
            insert into usage_monthly (user_id, period, tokens_in, tokens_out, llm_calls)
            values (%s, %s, %s, 0, %s)
            on conflict (user_id, period) do update set
              tokens_in = usage_monthly.tokens_in + excluded.tokens_in,
              llm_calls = usage_monthly.llm_calls + excluded.llm_calls
            """,
            (user_id, period, tokens, calls),
        )

    def user_key_ciphertext(self, user_id: str) -> str | None:
        row = self.conn.execute(
            "select openai_key_ciphertext from user_secrets where user_id = %s",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        return row["openai_key_ciphertext"]

    def save_user_key(self, user_id: str, ciphertext: str, key_hint: str) -> None:
        self.conn.execute(
            """
            insert into user_secrets (user_id, openai_key_ciphertext, key_hint)
            values (%s, %s, %s)
            on conflict (user_id) do update set
              openai_key_ciphertext = excluded.openai_key_ciphertext,
              key_hint = excluded.key_hint,
              updated_at = clock_timestamp()
            """,
            (user_id, ciphertext, key_hint),
        )

    def clear_user_key(self, user_id: str) -> None:
        self.conn.execute("delete from user_secrets where user_id = %s", (user_id,))

    def key_hint(self, user_id: str) -> str | None:
        row = self.conn.execute(
            "select key_hint from user_secrets where user_id = %s",
            (user_id,),
        ).fetchone()
        return row["key_hint"] if row else None

    def notify(self, user_id: str, kind: str, payload: dict[str, Any], channel: str) -> None:
        self.conn.execute(
            """
            insert into notifications (user_id, kind, payload, channel, sent_at)
            values (%s, %s, %s, %s, case when %s = 'email' then clock_timestamp() else null end)
            """,
            (user_id, kind, Json(payload), channel, channel),
        )

    def ready_users(self) -> list[str]:
        rows = self.conn.execute(
            "select user_id from profiles where onboarding_step = 'done'"
        ).fetchall()
        return [str(row["user_id"]) for row in rows]

    def submits_today(self, user_id: str, tz: str = "UTC", *, exclude_application_id: str = "") -> int:
        start, end = _day_window(tz)
        events = self._submit_events(user_id, start, end)
        return cap_count(events, exclude_application_id=exclude_application_id)

    def submit_count_between(
        self,
        user_id: str,
        start: datetime,
        end: datetime,
        *,
        exclude_application_id: str = "",
    ) -> int:
        events = self._submit_events(user_id, start, end)
        return cap_count(events, exclude_application_id=exclude_application_id)

    def prepared_today(self, user_id: str, tz: str = "UTC") -> int:
        zone = _zone_name(tz)
        row = self.conn.execute(
            """
            select count(*) as n from applications
            where user_id = %s
              and source = 'pipeline'
              and created_at >= (date_trunc('day', clock_timestamp() at time zone %s) at time zone %s)
              and created_at < (date_trunc('day', clock_timestamp() at time zone %s) at time zone %s) + interval '1 day'
            """,
            (user_id, zone, zone, zone, zone),
        ).fetchone()
        return int(row["n"]) if row else 0

    def company_submitted_today(
        self,
        user_id: str,
        company: str,
        tz: str = "UTC",
        *,
        exclude_application_id: str = "",
    ) -> bool:
        start, end = _day_window(tz)
        events = self._submit_events(user_id, start, end, company)
        return company_blocked(events, exclude_application_id=exclude_application_id)

    def _submit_events(
        self,
        user_id: str,
        start: datetime,
        end: datetime,
        company: str = "",
    ) -> list[SubmitEvent]:
        """Submissions and apply jobs in [start, end). Company is optional.

        Counting rules live in jobpilot.apply.limits so a running submit does
        not count itself and a downgraded dry-run does not spend the daily cap.
        """
        rows = self.conn.execute(
            """
            select a.id::text as application_id,
                   a.status as application_status,
                   '' as queue_status,
                   'submit' as mode,
                   'submission' as kind
            from applications a
            where a.user_id = %s
              and a.status = 'submitted'
              and coalesce(a.submitted_at, a.updated_at) >= %s
              and coalesce(a.submitted_at, a.updated_at) < %s
              and (%s = '' or lower(a.company) = lower(%s))
            union all
            select a.id::text,
                   a.status,
                   w.status,
                   coalesce(w.payload->>'mode', ''),
                   'queue'
            from work_queue w
            join applications a
              on a.user_id = w.user_id
             and a.id::text = w.payload->>'application_id'
            where w.user_id = %s
              and w.kind = 'apply'
              and w.run_after >= %s
              and w.run_after < %s
              and (%s = '' or lower(a.company) = lower(%s))
            """,
            (user_id, start, end, company, company, user_id, start, end, company, company),
        ).fetchall()
        return [
            SubmitEvent(
                application_id=str(row["application_id"] or ""),
                application_status=str(row["application_status"] or ""),
                queue_status=str(row["queue_status"] or ""),
                mode=str(row["mode"] or ""),
                kind=str(row["kind"] or ""),
            )
            for row in rows
        ]

    def preferences_flags(self, user_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            """
            select auto_apply, auto_submit, auto_submit_min_score, daily_application_cap,
                   company_cooldown_days, ats_allowlist, pause_all, min_score,
                   auto_submit_strong_only, auto_submit_allow_llm_answers,
                   auto_submit_min_label, timezone
            from preferences where user_id = %s
            """,
            (user_id,),
        ).fetchone()

    def applications_for_reeval(self) -> list[dict[str, Any]]:
        return list(
            self.conn.execute(
                """
                select
                  a.id::text as id,
                  a.user_id::text as user_id,
                  a.status,
                  a.updated_at,
                  coalesce(a.review->>'hold_reason', a.notes, '') as hold_reason,
                  (
                    select count(*) from work_queue w
                    where w.user_id = a.user_id
                      and w.idempotency_key like 'reeval:' || a.id::text || ':%%'
                      and w.created_at >= coalesce(
                        (
                          select max(stamp) from (
                            select updated_at as stamp from preferences where user_id = a.user_id
                            union all
                            select updated_at from standing_answers where user_id = a.user_id
                            union all
                            select updated_at from profiles where user_id = a.user_id
                            union all
                            select updated_at from answer_bank where user_id = a.user_id
                            union all
                            select updated_at from profile_facts where user_id = a.user_id
                          ) stamps
                        ),
                        '-infinity'::timestamptz
                      )
                  ) as attempts,
                  (
                    select count(*) from work_queue w
                    where w.user_id = a.user_id
                      and w.idempotency_key like 'reeval:' || a.id::text || ':%%'
                  ) as sequence,
                  (
                    select max(w.updated_at) from work_queue w
                    where w.user_id = a.user_id
                      and w.status = 'done'
                      and (
                        w.idempotency_key like 'reeval:' || a.id::text || ':%%'
                        or w.idempotency_key = 'evaluate:' || a.id::text
                      )
                  ) as last_evaluated,
                  exists (
                    select 1 from work_queue w
                    where w.user_id = a.user_id
                      and w.status in ('queued', 'running')
                      and (
                        w.idempotency_key like 'reeval:' || a.id::text || ':%%'
                        or w.idempotency_key = 'evaluate:' || a.id::text
                      )
                  ) as in_flight
                from applications a
                where a.status in ('prepared', 'needs_you', 'approved')
                order by a.updated_at
                """
            ).fetchall()
        )

    def standing_row(self, user_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            """
            select links, notice_period, relocate, pronouns, years_experience, sensitive_ciphertext,
                   current_company, current_title, work_from_office_ok
            from standing_answers where user_id = %s
            """,
            (user_id,),
        ).fetchone()

    def save_standing(
        self,
        user_id: str,
        *,
        links: dict[str, str],
        notice_period: str,
        relocate: dict[str, bool],
        pronouns: str,
        years_experience: str,
        sensitive_ciphertext: str | None,
        current_company: str = "",
        current_title: str = "",
        work_from_office_ok: str = "",
    ) -> None:
        self.conn.execute(
            """
            insert into standing_answers (
              user_id, links, notice_period, relocate, pronouns, years_experience, sensitive_ciphertext,
              current_company, current_title, work_from_office_ok
            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (user_id) do update set
              links = excluded.links,
              notice_period = excluded.notice_period,
              relocate = excluded.relocate,
              pronouns = excluded.pronouns,
              years_experience = excluded.years_experience,
              sensitive_ciphertext = excluded.sensitive_ciphertext,
              current_company = excluded.current_company,
              current_title = excluded.current_title,
              work_from_office_ok = excluded.work_from_office_ok,
              updated_at = clock_timestamp()
            """,
            (
                user_id,
                Json(links),
                notice_period,
                Json(relocate),
                pronouns,
                years_experience,
                sensitive_ciphertext,
                current_company,
                current_title,
                work_from_office_ok,
            ),
        )
        self.conn.execute(
            "update profiles set links = coalesce(links, '{}'::jsonb) || %s::jsonb where user_id = %s",
            (Json(links), user_id),
        )

    def match_verdict(self, user_id: str, job_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            """
            select label, final_score from user_job_matches
            where user_id = %s and job_id = %s
            """,
            (user_id, job_id),
        ).fetchone()

    def company_recent(self, user_id: str, company: str, days: int) -> bool:
        row = self.conn.execute(
            """
            select 1 from applications
            where user_id = %s
              and lower(company) = lower(%s)
              and status in ('submitted', 'submit_unconfirmed')
              and coalesce(submitted_at, updated_at) > clock_timestamp() - make_interval(days => %s::int)
            limit 1
            """,
            (user_id, company, days),
        ).fetchone()
        return row is not None

    def has_submit_audit(self, user_id: str, job_id: str) -> bool:
        row = self.conn.execute(
            "select 1 from submit_audit where user_id = %s and job_id = %s",
            (user_id, job_id),
        ).fetchone()
        return row is not None

    def insert_audit(
        self,
        user_id: str,
        application_id: str,
        job_id: str,
        company: str,
        title: str,
        url: str,
        fields: list[dict[str, Any]],
        confirmation: str,
        outcome: str,
    ) -> None:
        self.conn.execute(
            """
            insert into submit_audit (
              user_id, application_id, job_id, company, title, url, fields, confirmation, outcome
            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (user_id, application_id, job_id, company, title, url, Json(fields), confirmation, outcome),
        )

    def claim_submit(self, user_id: str, application_id: str, claim: str) -> bool:
        row = self.conn.execute(
            """
            update applications
            set review = coalesce(review, '{}'::jsonb) || jsonb_build_object('submit_claim', %s::text)
            where user_id = %s and id = %s
              and status not in ('submitted', 'submit_unconfirmed')
              and coalesce(review->>'submit_claim', '') = ''
            returning id
            """,
            (claim, user_id, application_id),
        ).fetchone()
        return row is not None

    def clear_submit_claim(self, user_id: str, application_id: str) -> None:
        self.conn.execute(
            """
            update applications
            set review = coalesce(review, '{}'::jsonb) - 'submit_claim'
            where user_id = %s and id = %s
              and status not in ('submitted', 'submit_unconfirmed')
            """,
            (user_id, application_id),
        )

    def resolve_pending(self, user_id: str, application_id: str, still_pending: set[str]) -> None:
        """Mark pending questions answered when the new plan no longer asks them."""
        from jobpilot.textutil import normalize_question

        rows = self.conn.execute(
            """
            select id, normalized, question from pending_questions
            where user_id = %s and application_id = %s and status = 'pending'
            """,
            (user_id, application_id),
        ).fetchall()
        finished = []
        for row in rows:
            keys = {str(row["normalized"] or ""), normalize_question(str(row["question"] or ""))}
            keys.discard("")
            if keys.isdisjoint(still_pending):
                finished.append(row["id"])
        if not finished:
            return
        self.conn.execute(
            """
            update pending_questions set status = 'answered'
            where user_id = %s and id = any(%s::uuid[])
            """,
            (user_id, finished),
        )

    def open_questions(self, user_id: str) -> list[dict[str, Any]]:
        """Pending questions plus the company they belong to, for answer fan-out."""
        rows = self.conn.execute(
            """
            select q.application_id::text as application_id,
                   q.question,
                   q.normalized,
                   coalesce(q.detail->>'company', a.company, '') as company
            from pending_questions q
            left join applications a on a.id = q.application_id and a.user_id = q.user_id
            where q.user_id = %s and q.status = 'pending'
            """,
            (user_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def pending_count(self, user_id: str, application_id: str) -> int:
        row = self.conn.execute(
            """
            select count(*) as n from pending_questions
            where user_id = %s and application_id = %s and status = 'pending'
            """,
            (user_id, application_id),
        ).fetchone()
        return int(row["n"]) if row else 0

    def submissions_today(self, user_id: str) -> list[dict[str, Any]]:
        return list(
            self.conn.execute(
                """
                select company, title, confirmation, outcome
                from submit_audit
                where user_id = %s
                  and outcome = 'submitted'
                  and submitted_at >= date_trunc('day', clock_timestamp() at time zone 'utc')
                order by submitted_at
                """,
                (user_id,),
            ).fetchall()
        )

    def allow_rate(self, user_id: str, kind: str, *, maximum: int, window_seconds: int) -> bool:
        """Record one hit when the caller is still under the limit."""
        self.conn.execute(
            """
            delete from api_rate_limits
            where user_id = %s::uuid
              and kind = %s
              and created_at < clock_timestamp() - make_interval(secs => %s)
            """,
            (user_id, kind, window_seconds),
        )
        row = self.conn.execute(
            """
            insert into api_rate_limits (user_id, kind)
            select %s::uuid, %s
            where (
              select count(*) from api_rate_limits
              where user_id = %s::uuid
                and kind = %s
                and created_at > clock_timestamp() - make_interval(secs => %s)
            ) < %s
            returning id
            """,
            (user_id, kind, user_id, kind, window_seconds, maximum),
        ).fetchone()
        return row is not None

    def enqueue(
        self,
        kind: str,
        user_id: str | None,
        payload: dict[str, Any],
        key: str,
        run_after: datetime | None = None,
        *,
        active_only: bool = False,
    ) -> None:
        # Discover ticks stay single-use: any existing row blocks the key.
        # active_only is for a held submit. A finished row can be inserted
        # again; a queued or running row still blocks. Matches idempotency_blocks.
        when = run_after or datetime.now(timezone.utc)
        self.conn.execute(
            """
            insert into work_queue (kind, user_id, payload, idempotency_key, run_after)
            select %s::text, %s::uuid, %s::jsonb, %s::text, %s::timestamptz
            where not exists (
              select 1 from work_queue
              where idempotency_key = %s::text
                and user_id is not distinct from %s::uuid
                and (
                  %s::boolean = false
                  or status in ('queued', 'running')
                )
            )
            on conflict do nothing
            """,
            (kind, user_id, Json(payload), key, when, key, user_id, active_only),
        )

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        # A crash on the last attempt leaves the row running, and the old
        # reclaim required attempts < max_attempts, so it never ran.
        self.conn.execute(
            """
            update work_queue
            set status = 'failed',
                last_error = 'worker stopped during the last attempt',
                locked_at = null,
                updated_at = clock_timestamp()
            where status = 'running'
              and locked_at < clock_timestamp() - interval '45 minutes'
              and attempts >= max_attempts
            """
        )
        self.conn.execute(
            """
            update work_queue
            set status = 'queued', locked_at = null, updated_at = clock_timestamp(),
                run_after = clock_timestamp() + interval '30 seconds'
            where status = 'running'
              and locked_at < clock_timestamp() - interval '45 minutes'
              and attempts < max_attempts
            """
        )
        row = self.conn.execute(
            """
            update work_queue set
              status = 'running',
              locked_at = clock_timestamp(),
              locked_by = %s,
              attempts = attempts + 1,
              updated_at = clock_timestamp()
            where id = (
              select id from work_queue
              where status = 'queued' and run_after <= clock_timestamp()
              order by created_at
              for update skip locked
              limit 1
            )
            returning *
            """,
            (worker_id,),
        ).fetchone()
        return row

    def complete(self, job_id: str) -> None:
        self.conn.execute(
            """
            update work_queue
            set status = 'done', last_error = null, updated_at = clock_timestamp()
            where id = %s
            """,
            (job_id,),
        )

    def fail(self, job_id: str, message: str, attempts: int, max_attempts: int) -> None:
        if attempts >= max_attempts:
            self.conn.execute(
                """
                update work_queue
                set status = 'failed', last_error = %s, updated_at = clock_timestamp()
                where id = %s
                """,
                (message[:500], job_id),
            )
            return
        delay = 30 if attempts <= 1 else 120
        self.conn.execute(
            """
            update work_queue
            set status = 'queued', last_error = %s, locked_at = null,
                run_after = clock_timestamp() + make_interval(secs => %s), updated_at = clock_timestamp()
            where id = %s
            """,
            (message[:500], delay, job_id),
        )

    def mark_schedule(self, name: str) -> None:
        self.conn.execute(
            """
            insert into scheduler_state (name, ran_at) values (%s, clock_timestamp())
            on conflict (name) do update set ran_at = clock_timestamp()
            """,
            (name,),
        )


def _zone_name(tz: str) -> str:
    try:
        ZoneInfo(tz)
    except Exception:
        return "UTC"
    return tz or "UTC"


def _day_window(tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(_zone_name(tz))
    now = datetime.now(zone)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def _job(row: dict[str, Any]) -> JobPosting:
    raw = row["raw"] if isinstance(row["raw"], dict) else {}
    posted = row["posted_at"]
    return JobPosting(
        source=row["source"],
        external_id=row["external_id"],
        company=row["company"],
        board=row["board"],
        title=row["title"],
        location=row["location"] or "",
        remote=row["is_remote"],
        url=row["url"] or "",
        description=row["description"] or "",
        department=row["department"] or "",
        posted_at=posted.isoformat() if hasattr(posted, "isoformat") else posted,
        raw=raw,
    )
