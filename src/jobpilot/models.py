"""Shared records passed between pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class JobPosting:
    source: str
    external_id: str
    company: str
    board: str
    title: str
    location: str
    remote: bool | None
    url: str
    description: str
    department: str
    posted_at: str | None
    raw: dict[str, object] = field(default_factory=dict, compare=False)

    @property
    def id(self) -> str:
        return f"{self.source}:{self.board}:{self.external_id}"


@dataclass
class ScoreRecord:
    job_id: str
    prefilter_score: float
    embedding_score: float
    llm_score: float | None
    final_score: float
    label: str
    reasons: list[str]
    dealbreakers: list[str]
    model: str
    matched_skills: list[str] = field(default_factory=list)
    llm_error: str | None = None


@dataclass
class TailorRecord:
    job_id: str
    resume_md: str
    cover_note: str
    summary: str
    validation_ok: bool
    violations: list[dict[str, str]]
    rejected_drafts: list[dict[str, object]]
    used_fallback: bool
    bullet_ids: list[str]
    resume_path: str
    cover_path: str


@dataclass
class ApplicationRecord:
    job_id: str
    status: str
    ats: str
    notes: str
    resume_path: str
    review_path: str
    submitted_at: str | None = None
