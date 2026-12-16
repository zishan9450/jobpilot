"""SQLite storage for postings, scores, tailored files, and applications."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jobpilot.models import ApplicationRecord, JobPosting, ScoreRecord, TailorRecord
from jobpilot.textutil import canonical_apply_url, content_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  external_id TEXT NOT NULL,
  company TEXT NOT NULL,
  board TEXT NOT NULL,
  title TEXT NOT NULL,
  location TEXT,
  is_remote INTEGER,
  url TEXT,
  description TEXT,
  department TEXT,
  posted_at TEXT,
  content_hash TEXT,
  apply_url_key TEXT,
  raw_json TEXT,
  discovered_at TEXT NOT NULL,
  UNIQUE(source, board, external_id)
);

CREATE TABLE IF NOT EXISTS scores (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id),
  prefilter_score REAL,
  embedding_score REAL,
  llm_score REAL,
  final_score REAL,
  label TEXT,
  reasons TEXT,
  dealbreakers TEXT,
  matched_skills TEXT,
  model TEXT,
  llm_error TEXT,
  scored_at TEXT
);

CREATE TABLE IF NOT EXISTS tailored (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id),
  resume_md TEXT,
  cover_note TEXT,
  summary TEXT,
  validation_ok INTEGER,
  violations TEXT,
  rejected_drafts TEXT,
  used_fallback INTEGER,
  bullet_ids TEXT,
  resume_path TEXT,
  cover_path TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS applications (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id),
  status TEXT NOT NULL,
  ats TEXT,
  notes TEXT,
  resume_path TEXT,
  review_path TEXT,
  submitted_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS answers (
  id INTEGER PRIMARY KEY,
  question TEXT NOT NULL,
  normalized TEXT NOT NULL UNIQUE,
  answer TEXT NOT NULL,
  tags TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS answer_queue (
  id INTEGER PRIMARY KEY,
  job_id TEXT,
  question TEXT NOT NULL,
  normalized TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT,
  UNIQUE(job_id, normalized)
);

CREATE TABLE IF NOT EXISTS email_events (
  id INTEGER PRIMARY KEY,
  message_id TEXT UNIQUE,
  job_id TEXT,
  category TEXT,
  subject TEXT,
  received_at TEXT,
  snippet TEXT
);

CREATE INDEX IF NOT EXISTS idx_scores_final ON scores(final_score);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_jobs_hash ON jobs(content_hash);
CREATE INDEX IF NOT EXISTS idx_jobs_apply_url ON jobs(apply_url_key);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(jobs)")}
        if "apply_url_key" not in columns:
            self.conn.execute("ALTER TABLE jobs ADD COLUMN apply_url_key TEXT")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_apply_url ON jobs(apply_url_key)")

    def close(self) -> None:
        self.conn.close()

    def upsert_job(self, job: JobPosting) -> str:
        digest = content_hash(job.company, job.title, job.location)
        url_key = canonical_apply_url(job.url)
        if url_key:
            other_url = self.conn.execute(
                "SELECT id FROM jobs WHERE apply_url_key = ? AND id != ?",
                (url_key, job.id),
            ).fetchone()
            if other_url is not None:
                return "duplicate"
        other = self.conn.execute(
            "SELECT id FROM jobs WHERE content_hash = ? AND id != ?",
            (digest, job.id),
        ).fetchone()
        if other is not None:
            return "duplicate"
        existing = self.conn.execute("SELECT id FROM jobs WHERE id = ?", (job.id,)).fetchone()
        remote = None if job.remote is None else int(job.remote)
        payload = (
            job.id,
            job.source,
            job.external_id,
            job.company,
            job.board,
            job.title,
            job.location,
            remote,
            job.url,
            job.description,
            job.department,
            job.posted_at,
            digest,
            url_key,
            json.dumps(job.raw, default=str),
            utc_now(),
        )
        self.conn.execute(
            """
            INSERT INTO jobs (
              id, source, external_id, company, board, title, location, is_remote,
              url, description, department, posted_at, content_hash, apply_url_key, raw_json, discovered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title=excluded.title,
              location=excluded.location,
              is_remote=excluded.is_remote,
              url=excluded.url,
              description=excluded.description,
              department=excluded.department,
              posted_at=excluded.posted_at,
              content_hash=excluded.content_hash,
              apply_url_key=excluded.apply_url_key,
              raw_json=excluded.raw_json
            """,
            payload,
        )
        self.conn.commit()
        return "updated" if existing else "inserted"

    def find_duplicate(self, job: JobPosting) -> JobPosting | None:
        """The stored posting that already represents this company, title, or apply URL."""
        url_key = canonical_apply_url(job.url)
        if url_key:
            row = self.conn.execute(
                "SELECT * FROM jobs WHERE apply_url_key = ? AND id != ?",
                (url_key, job.id),
            ).fetchone()
            if row is not None:
                return _row_job(row)
        digest = content_hash(job.company, job.title, job.location)
        row = self.conn.execute(
            "SELECT * FROM jobs WHERE content_hash = ? AND id != ?",
            (digest, job.id),
        ).fetchone()
        if row is None:
            return None
        return _row_job(row)

    def get_job(self, job_id: str) -> JobPosting | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return _row_job(row)

    def list_jobs(self) -> list[JobPosting]:
        rows = self.conn.execute("SELECT * FROM jobs ORDER BY discovered_at DESC").fetchall()
        return [_row_job(row) for row in rows]

    def count_jobs(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()
        return int(row["n"]) if row else 0

    def upsert_score(self, score: ScoreRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO scores (
              job_id, prefilter_score, embedding_score, llm_score, final_score, label,
              reasons, dealbreakers, matched_skills, model, llm_error, scored_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
              prefilter_score=excluded.prefilter_score,
              embedding_score=excluded.embedding_score,
              llm_score=excluded.llm_score,
              final_score=excluded.final_score,
              label=excluded.label,
              reasons=excluded.reasons,
              dealbreakers=excluded.dealbreakers,
              matched_skills=excluded.matched_skills,
              model=excluded.model,
              llm_error=excluded.llm_error,
              scored_at=excluded.scored_at
            """,
            (
                score.job_id,
                score.prefilter_score,
                score.embedding_score,
                score.llm_score,
                score.final_score,
                score.label,
                json.dumps(score.reasons),
                json.dumps(score.dealbreakers),
                json.dumps(score.matched_skills),
                score.model,
                score.llm_error,
                utc_now(),
            ),
        )
        self.conn.commit()

    def jobs_to_score(self, *, limit: int, rescore: bool) -> list[JobPosting]:
        if rescore:
            query = "SELECT * FROM jobs ORDER BY discovered_at DESC"
            rows = self.conn.execute(query).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT jobs.* FROM jobs
                LEFT JOIN scores ON scores.job_id = jobs.id
                WHERE scores.job_id IS NULL
                ORDER BY jobs.discovered_at DESC
                """
            ).fetchall()
        jobs = [_row_job(row) for row in rows]
        if limit > 0:
            return jobs[:limit]
        return jobs

    def ranked_jobs(self, *, limit: int, min_score: float) -> list[tuple[JobPosting, sqlite3.Row]]:
        rows = self.conn.execute(
            """
            SELECT jobs.*, scores.final_score, scores.label, scores.dealbreakers, scores.reasons
            FROM jobs
            JOIN scores ON scores.job_id = jobs.id
            WHERE scores.final_score >= ?
              AND scores.label NOT IN ('reject', 'filtered')
            ORDER BY scores.final_score DESC, jobs.discovered_at DESC
            """,
            (min_score,),
        ).fetchall()
        picked = rows[:limit] if limit > 0 else rows
        result: list[tuple[JobPosting, sqlite3.Row]] = []
        for row in picked:
            result.append((_row_job(row), row))
        return result

    def upsert_tailored(self, record: TailorRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO tailored (
              job_id, resume_md, cover_note, summary, validation_ok, violations,
              rejected_drafts, used_fallback, bullet_ids, resume_path, cover_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
              resume_md=excluded.resume_md,
              cover_note=excluded.cover_note,
              summary=excluded.summary,
              validation_ok=excluded.validation_ok,
              violations=excluded.violations,
              rejected_drafts=excluded.rejected_drafts,
              used_fallback=excluded.used_fallback,
              bullet_ids=excluded.bullet_ids,
              resume_path=excluded.resume_path,
              cover_path=excluded.cover_path,
              created_at=excluded.created_at
            """,
            (
                record.job_id,
                record.resume_md,
                record.cover_note,
                record.summary,
                int(record.validation_ok),
                json.dumps(record.violations),
                json.dumps(record.rejected_drafts),
                int(record.used_fallback),
                json.dumps(record.bullet_ids),
                record.resume_path,
                record.cover_path,
                utc_now(),
            ),
        )
        self.conn.commit()

    def get_tailored(self, job_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM tailored WHERE job_id = ?", (job_id,)).fetchone()

    def upsert_application(self, record: ApplicationRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO applications (
              job_id, status, ats, notes, resume_path, review_path, submitted_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
              status=excluded.status,
              ats=excluded.ats,
              notes=excluded.notes,
              resume_path=excluded.resume_path,
              review_path=excluded.review_path,
              submitted_at=COALESCE(excluded.submitted_at, applications.submitted_at),
              updated_at=excluded.updated_at
            """,
            (
                record.job_id,
                record.status,
                record.ats,
                record.notes,
                record.resume_path,
                record.review_path,
                record.submitted_at,
                utc_now(),
            ),
        )
        self.conn.commit()

    def update_status(self, job_id: str, status: str, notes: str = "") -> None:
        current = self.conn.execute(
            "SELECT job_id FROM applications WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if current is None:
            self.upsert_application(
                ApplicationRecord(
                    job_id=job_id,
                    status=status,
                    ats="",
                    notes=notes,
                    resume_path="",
                    review_path="",
                )
            )
            return
        self.conn.execute(
            """
            UPDATE applications
            SET status = ?, notes = CASE WHEN ? != '' THEN ? ELSE notes END, updated_at = ?
            WHERE job_id = ?
            """,
            (status, notes, notes, utc_now(), job_id),
        )
        self.conn.commit()

    def upsert_answer(self, question: str, normalized: str, answer: str, tags: list[str]) -> None:
        self.conn.execute(
            """
            INSERT INTO answers (question, normalized, answer, tags, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(normalized) DO UPDATE SET
              question=excluded.question,
              answer=excluded.answer,
              tags=excluded.tags,
              updated_at=excluded.updated_at
            """,
            (question, normalized, answer, json.dumps(tags), utc_now()),
        )
        self.conn.commit()

    def list_answers(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM answers ORDER BY id").fetchall())

    def enqueue_question(self, job_id: str, question: str, normalized: str) -> None:
        self.conn.execute(
            """
            INSERT INTO answer_queue (job_id, question, normalized, status, created_at)
            VALUES (?, ?, ?, 'pending', ?)
            ON CONFLICT(job_id, normalized) DO NOTHING
            """,
            (job_id, question, normalized, utc_now()),
        )
        self.conn.commit()

    def list_pending(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM answer_queue WHERE status = 'pending' ORDER BY id"
            ).fetchall()
        )

    def dashboard_rows(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT
                  jobs.id AS job_id,
                  jobs.title,
                  jobs.company,
                  jobs.location,
                  jobs.url,
                  jobs.department,
                  scores.final_score,
                  scores.label,
                  scores.reasons,
                  scores.dealbreakers,
                  scores.matched_skills,
                  applications.status,
                  applications.ats,
                  applications.notes,
                  tailored.validation_ok,
                  tailored.used_fallback
                FROM jobs
                LEFT JOIN scores ON scores.job_id = jobs.id
                LEFT JOIN applications ON applications.job_id = jobs.id
                LEFT JOIN tailored ON tailored.job_id = jobs.id
                ORDER BY COALESCE(scores.final_score, -1) DESC, jobs.discovered_at DESC
                """
            ).fetchall()
        )

    def upsert_email(
        self,
        message_id: str,
        job_id: str | None,
        category: str,
        subject: str,
        received_at: str,
        snippet: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO email_events (message_id, job_id, category, subject, received_at, snippet)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(message_id) DO UPDATE SET
              job_id=excluded.job_id,
              category=excluded.category,
              subject=excluded.subject,
              received_at=excluded.received_at,
              snippet=excluded.snippet
            """,
            (message_id, job_id, category, subject, received_at, snippet),
        )
        self.conn.commit()


def _row_job(row: sqlite3.Row) -> JobPosting:
    raw: dict[str, Any] = {}
    if "raw_json" in row.keys() and row["raw_json"]:
        loaded = json.loads(row["raw_json"])
        if isinstance(loaded, dict):
            raw = loaded
    remote_value = row["is_remote"]
    remote = None if remote_value is None else bool(remote_value)
    return JobPosting(
        source=row["source"],
        external_id=row["external_id"],
        company=row["company"],
        board=row["board"],
        title=row["title"],
        location=row["location"] or "",
        remote=remote,
        url=row["url"] or "",
        description=row["description"] or "",
        department=row["department"] or "",
        posted_at=row["posted_at"],
        raw=raw,
    )
