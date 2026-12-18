"""Write a tailored resume and cover note, then reject anything the profile cannot support."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from jobpilot.config import Settings
from jobpilot.db import Database
from jobpilot.models import JobPosting, TailorRecord
from jobpilot.profile import Profile
from jobpilot.score.providers import LLMProvider, build_provider
from jobpilot.tailor.assemble import (
    assemble_resume,
    deterministic_cover,
    deterministic_summary,
    select_bullet_ids,
)
from jobpilot.tailor.facts import ProseContext, Violation, audit_resume, validate_prose
from jobpilot.textutil import excerpt, parse_json_object, safe_id

TAILOR_SYSTEM = """You draft a short professional summary and a cover note.
Use only the FACTS list. Do not invent employers, dates, metrics, titles, tools, or projects.
Do not introduce numbers that are not in FACTS.
Return a JSON object with keys summary and cover_note.
The summary is 1 or 2 sentences. The cover note is under 120 words.
"""


def _system_prompt(writing_style: str = "") -> str:
    from jobpilot.copilot import writing_style_note

    note = writing_style_note(writing_style)
    if not note:
        return TAILOR_SYSTEM
    return TAILOR_SYSTEM + note + "\n"


@dataclass
class TailorStats:
    written: int = 0
    fallbacks: int = 0
    rejected: int = 0
    errors: list[str] = field(default_factory=list)


def _draft_with_llm(
    provider: LLMProvider,
    profile: Profile,
    job: JobPosting,
    bullet_ids: list[str],
    writing_style: str = "",
) -> tuple[str, str]:
    facts = [f"- {bullet.text}" for bullet in profile.all_bullets() if bullet.id in set(bullet_ids)]
    facts.extend(
        [
            f"Name: {profile.person.name}",
            f"Headline: {profile.headline}",
            f"Current title: {profile.experience[0].title} at {profile.experience[0].company}",
            "Skills: " + ", ".join(profile.skills),
        ]
    )
    user = "\n".join(
        [
            "FACTS",
            *facts,
            "",
            f"JOB TITLE: {job.title}",
            f"JOB COMPANY: {job.company}",
            "JOB POSTING:",
            excerpt(job.description, 2500),
        ]
    )
    payload = parse_json_object(provider.complete(_system_prompt(writing_style), user))
    summary = str(payload.get("summary") or "").strip()
    cover = str(payload.get("cover_note") or "").strip()
    if not summary or not cover:
        raise ValueError("LLM draft was missing summary or cover_note")
    return summary, cover


def _accept_pair(
    profile: Profile,
    job: JobPosting,
    summary: str,
    cover: str,
    bullet_ids: list[str],
) -> tuple[bool, list[Violation]]:
    context = ProseContext(company=job.company, title=job.title)
    violations = validate_prose(summary, profile, context)
    violations.extend(validate_prose(cover, profile, context))
    resume = assemble_resume(profile, summary, bullet_ids)
    violations.extend(audit_resume(resume, profile, context))
    unique: list[Violation] = []
    seen: set[tuple[str, str]] = set()
    for item in violations:
        key = (item.kind, item.text.casefold())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return not unique, unique


def tailor_job(
    profile: Profile,
    job: JobPosting,
    *,
    output_dir: Path,
    provider: LLMProvider | None,
    strict: bool,
    writing_style: str = "",
) -> TailorRecord | None:
    job_text = f"{job.title}\n{job.description}"
    bullet_ids = select_bullet_ids(profile, job_text)
    rejected: list[dict[str, object]] = []
    summary = deterministic_summary(profile)
    cover = deterministic_cover(profile, job)
    used_fallback = True

    if provider is not None:
        try:
            drafted_summary, drafted_cover = _draft_with_llm(
                provider, profile, job, bullet_ids, writing_style
            )
        except Exception as exc:
            rejected.append({"error": f"{type(exc).__name__}: {exc}"})
            drafted_summary, drafted_cover = "", ""
        if drafted_summary and drafted_cover:
            ok, violations = _accept_pair(profile, job, drafted_summary, drafted_cover, bullet_ids)
            if ok:
                summary, cover = drafted_summary, drafted_cover
                used_fallback = False
            else:
                rejected.append(
                    {
                        "summary": drafted_summary,
                        "cover_note": drafted_cover,
                        "violations": [item.as_dict() for item in violations],
                    }
                )
                if strict:
                    return TailorRecord(
                        job_id=job.id,
                        resume_md="",
                        cover_note="",
                        summary="",
                        validation_ok=False,
                        violations=[item.as_dict() for item in violations],
                        rejected_drafts=rejected,
                        used_fallback=True,
                        bullet_ids=bullet_ids,
                        resume_path="",
                        cover_path="",
                    )

    ok, violations = _accept_pair(profile, job, summary, cover, bullet_ids)
    if not ok:
        return TailorRecord(
            job_id=job.id,
            resume_md="",
            cover_note="",
            summary=summary,
            validation_ok=False,
            violations=[item.as_dict() for item in violations],
            rejected_drafts=rejected,
            used_fallback=True,
            bullet_ids=bullet_ids,
            resume_path="",
            cover_path="",
        )

    resume = assemble_resume(profile, summary, bullet_ids)
    destination = output_dir / safe_id(job.id)
    destination.mkdir(parents=True, exist_ok=True)
    from jobpilot.tailor.pdf import markdown_to_pdf

    resume_md_path = destination / "resume.md"
    resume_path = destination / "resume.pdf"
    cover_path = destination / "cover.md"
    resume_md_path.write_text(resume, encoding="utf-8")
    resume_path.write_bytes(markdown_to_pdf(resume))
    cover_path.write_text(cover, encoding="utf-8")
    (destination / "validation.json").write_text(
        json.dumps(
            {
                "validation_ok": True,
                "used_fallback": used_fallback,
                "rejected_drafts": rejected,
                "bullet_ids": bullet_ids,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return TailorRecord(
        job_id=job.id,
        resume_md=resume,
        cover_note=cover,
        summary=summary,
        validation_ok=True,
        violations=[],
        rejected_drafts=rejected,
        used_fallback=used_fallback,
        bullet_ids=bullet_ids,
        resume_path=str(resume_path),
        cover_path=str(cover_path),
    )


def tailor_jobs(
    settings: Settings,
    db: Database,
    profile: Profile,
    *,
    job_id: str | None,
    min_score: float | None,
    limit: int,
    strict: bool,
    use_llm: bool,
) -> TailorStats:
    provider = None
    if use_llm:
        chosen = settings.provider()
        if chosen is not None:
            provider = build_provider(chosen)
    stats = TailorStats()
    if job_id:
        job = db.get_job(job_id)
        jobs = [job] if job else []
        if not jobs:
            stats.errors.append(f"unknown job {job_id}")
    else:
        floor = profile.preferences.min_score if min_score is None else min_score
        jobs = [job for job, _row in db.ranked_jobs(limit=limit, min_score=floor)]
    for job in jobs:
        record = tailor_job(
            profile,
            job,
            output_dir=settings.tailored_dir,
            provider=provider,
            strict=strict,
        )
        if record is None:
            continue
        db.upsert_tailored(record)
        if record.validation_ok and record.resume_md:
            stats.written += 1
            if record.used_fallback:
                stats.fallbacks += 1
        else:
            stats.rejected += 1
    return stats
