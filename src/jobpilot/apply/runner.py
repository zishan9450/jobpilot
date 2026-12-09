"""Execute an application plan. Dry-run is the default and never clicks submit."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from jobpilot.answers.bank import AnswerEntry, import_answers, resolve_question
from jobpilot.apply.detect import detect_ats
from jobpilot.apply.forms import redact_sensitive
from jobpilot.apply.mapping import ApplyPlan, FieldPlan, map_fields
from jobpilot.config import Settings
from jobpilot.db import Database, utc_now
from jobpilot.models import ApplicationRecord, JobPosting
from jobpilot.profile import Profile
from jobpilot.textutil import safe_id

SUBMIT_PHRASE = "SUBMIT"


class FormFiller(Protocol):
    actions: list[tuple[str, str, str | None]]
    submitted: bool

    def fill(self, selector: str, value: str) -> None: ...

    def upload(self, selector: str, path: str) -> None: ...

    def select(self, selector: str, value: str) -> None: ...

    def check(self, selector: str) -> None: ...

    def submit(self, selector: str) -> None: ...


@dataclass
class MemoryFiller:
    """Records fills. The fixture dry-run uses this instead of a browser."""

    actions: list[tuple[str, str, str | None]] = field(default_factory=list)
    submitted: bool = False

    def fill(self, selector: str, value: str) -> None:
        self._refuse_password(selector)
        self.actions.append(("fill", selector, value))

    def upload(self, selector: str, path: str) -> None:
        self._refuse_password(selector)
        self.actions.append(("upload", selector, path))

    def select(self, selector: str, value: str) -> None:
        self._refuse_password(selector)
        self.actions.append(("select", selector, value))

    def check(self, selector: str) -> None:
        self._refuse_password(selector)
        self.actions.append(("check", selector, None))

    def submit(self, selector: str) -> None:
        self.submitted = True
        self.actions.append(("submit", selector, None))

    @staticmethod
    def _refuse_password(selector: str) -> None:
        if "password" in selector.casefold():
            raise RuntimeError("refusing to touch a password field")


@dataclass
class ApplyExecution:
    submitted: bool
    status: str
    blocked_reason: str | None
    actions: list[tuple[str, str, str | None]]
    confirmation_html: str = ""
    screenshot: bytes | None = None


def submit_allowed(mode: str, confirm: str | None, plan: ApplyPlan) -> tuple[bool, str | None]:
    """Human confirmation is a separate gate from having a filled form."""
    if plan.human_challenge:
        return False, f"paused for a person: {plan.human_challenge}"
    if not plan.supported:
        return False, plan.manual_reason or "unsupported ATS"
    if plan.unknown_questions:
        return False, "screening questions are waiting in the answer queue"
    if any(item.action == "review" for item in plan.fields):
        return False, "a field still needs a person to review it"
    if mode != "submit":
        return False, "dry-run stops before submit"
    if confirm != SUBMIT_PHRASE:
        return False, "submit requires --confirm SUBMIT"
    return True, None


def execute_plan(
    plan: ApplyPlan,
    filler: FormFiller,
    *,
    mode: str,
    confirm: str | None,
) -> ApplyExecution:
    if not plan.supported:
        return ApplyExecution(False, "manual", plan.manual_reason, [])
    if plan.human_challenge:
        return ApplyExecution(False, "needs_human", plan.human_challenge, [])

    allowed, reason = submit_allowed(mode, confirm, plan)
    for item in plan.fields:
        if item.action == "fill" and item.value:
            filler.fill(item.selector, item.value)
        elif item.action == "upload" and item.value:
            filler.upload(item.selector, item.value)
        elif item.action == "select" and item.value:
            filler.select(item.selector, item.value)
        elif item.action == "check" and item.selector:
            filler.check(item.selector)
        elif item.action == "consent" and allowed:
            filler.check(item.selector)

    if allowed and plan.submit_selector:
        filler.submit(plan.submit_selector)
        return ApplyExecution(True, "submitted", None, list(filler.actions))
    if plan.unknown_questions:
        status = "needs_answers"
    else:
        status = "dry_run"
    return ApplyExecution(False, status, reason, list(filler.actions))


def _plan_payload(plan: ApplyPlan, execution: ApplyExecution) -> dict[str, object]:
    return {
        "ats": plan.ats,
        "url": plan.url,
        "supported": plan.supported,
        "manual_reason": plan.manual_reason,
        "human_challenge": plan.human_challenge,
        "unknown_questions": plan.unknown_questions,
        "will_submit": execution.submitted,
        "status": execution.status,
        "blocked_reason": execution.blocked_reason,
        "fields": [asdict(item) for item in plan.fields],
        "actions": [
            {"action": action, "selector": selector, "value": value}
            for action, selector, value in execution.actions
        ],
    }


def write_review(directory: Path, job_id: str, plan: ApplyPlan, execution: ApplyExecution) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{safe_id(job_id)}.json"
    path.write_text(json.dumps(_plan_payload(plan, execution), indent=2), encoding="utf-8")
    notes = directory / f"{safe_id(job_id)}.md"
    lines = [
        f"# Review {plan.ats}",
        "",
        f"Status: {execution.status}",
        f"URL: {plan.url}",
        "",
        "Submit was not clicked." if not execution.submitted else "Submit was confirmed by the operator.",
        "",
    ]
    if execution.blocked_reason:
        lines.append(f"Blocked: {execution.blocked_reason}")
        lines.append("")
    lines.append("| Field | Action | Source | Value |")
    lines.append("| --- | --- | --- | --- |")
    for item in plan.fields:
        value = (item.value or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {item.label or item.selector} | {item.action} | {item.source} | {value} |")
    if plan.unknown_questions:
        lines.extend(["", "## Answer these once", ""])
        lines.extend(f"- {question}" for question in plan.unknown_questions)
    notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def build_plan(
    html: str,
    *,
    url: str,
    profile: Profile,
    answers: list[AnswerEntry],
    cover: str,
    resume_path: str,
    standing: object | None = None,
) -> ApplyPlan:
    detection = detect_ats(url, html)
    return map_fields(
        html,
        profile,
        answers,
        url=url,
        ats=detection.ats,
        supported=detection.supported,
        manual_reason=detection.reason,
        challenge=detection.challenge,
        cover=cover,
        resume_path=resume_path,
        standing=standing,  # type: ignore[arg-type]
    )


def apply_html(
    html: str,
    *,
    url: str,
    profile: Profile,
    answers: list[AnswerEntry],
    cover: str,
    resume_path: str,
    mode: str = "dry-run",
    confirm: str | None = None,
    filler: MemoryFiller | None = None,
    standing: object | None = None,
) -> tuple[ApplyPlan, ApplyExecution]:
    plan = redact_sensitive(
        build_plan(
            html,
            url=url,
            profile=profile,
            answers=answers,
            cover=cover,
            resume_path=resume_path,
            standing=standing,
        )
    )
    execution = execute_plan(plan, filler or MemoryFiller(), mode=mode, confirm=confirm)
    return plan, execution


def _cover_for(db: Database, job_id: str) -> str:
    row = db.get_tailored(job_id)
    if row is None:
        return ""
    return str(row["cover_note"] or "")


def _resume_for(db: Database, job_id: str) -> str:
    row = db.get_tailored(job_id)
    if row is None:
        return ""
    return str(row["resume_path"] or "")


def apply_job(
    settings: Settings,
    db: Database,
    profile: Profile,
    job: JobPosting,
    html: str,
    *,
    mode: str,
    confirm: str | None,
) -> tuple[ApplyPlan, ApplyExecution, Path]:
    import_answers(db, settings.answers_path)
    from jobpilot.answers.bank import entries_from_db

    plan, execution = apply_html(
        html,
        url=job.url,
        profile=profile,
        answers=entries_from_db(db),
        cover=_cover_for(db, job.id),
        resume_path=_resume_for(db, job.id),
        mode=mode,
        confirm=confirm,
    )
    review = record_outcome(settings, db, job, plan, execution)
    return plan, execution, review


def record_outcome(
    settings: Settings,
    db: Database,
    job: JobPosting,
    plan: ApplyPlan,
    execution: ApplyExecution,
) -> Path:
    for question in plan.unknown_questions:
        resolve_question(db, job.id, question)
    review = write_review(settings.tailored_dir.parent / "reviews", job.id, plan, execution)
    db.upsert_application(
        ApplicationRecord(
            job_id=job.id,
            status=execution.status,
            ats=plan.ats,
            notes=execution.blocked_reason or "",
            resume_path=_resume_for(db, job.id),
            review_path=str(review),
            submitted_at=utc_now() if execution.submitted else None,
        )
    )
    return review


def queue_unknown(db: Database, job_id: str, questions: list[str]) -> None:
    for question in questions:
        resolve_question(db, job_id, question)


def field_values(fields: list[FieldPlan]) -> dict[str, str | None]:
    return {item.selector: item.value for item in fields}
