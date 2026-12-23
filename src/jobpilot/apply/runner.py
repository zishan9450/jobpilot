"""Execute an application plan. Dry-run is the default and never clicks submit."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from jobpilot.answers.bank import AnswerEntry, import_answers, resolve_question
from jobpilot.apply.detect import detect_ats
from jobpilot.apply.forms import redact_sensitive
from jobpilot.apply.mapping import ApplyPlan, FieldPlan, field_needs_answer, map_fields, resume_upload_ready
from jobpilot.apply.questions import decode_choices, fields_in_fill_order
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
    post_url: str = ""
    validation_errors: list[str] = field(default_factory=list)


def submit_allowed(mode: str, confirm: str | None, plan: ApplyPlan) -> tuple[bool, str | None]:
    """Human confirmation is a separate gate from having a filled form."""
    if plan.human_challenge:
        return False, f"paused for a person: {plan.human_challenge}"
    if not plan.supported:
        return False, plan.manual_reason or "unsupported ATS"
    if any(field_needs_answer(item) for item in plan.fields):
        return False, "a required field has no saved answer"
    if mode != "submit":
        return False, "dry-run stops before submit"
    if confirm != SUBMIT_PHRASE:
        return False, "submit requires --confirm SUBMIT"
    if not resume_upload_ready(plan.fields, ats=plan.ats, require_field=plan.ats == "greenhouse"):
        return False, "resume upload is required before submit"
    return True, None


def _checked_selectors(item: FieldPlan) -> list[str]:
    """One selector per checked box. A single checkbox uses its own selector."""
    labels = decode_choices(item.value or "") if item.multi else None
    if not labels:
        if item.value and item.option_selectors.get(item.value):
            return [item.option_selectors[item.value]]
        return [item.selector] if item.selector else []
    selectors: list[str] = []
    for label in labels:
        selector = item.option_selectors.get(label) or ""
        if selector:
            selectors.append(selector)
    return selectors


def _apply_fields(filler: FormFiller, fields: list[FieldPlan], *, consent: bool) -> None:
    for item in fields_in_fill_order(fields):
        if item.action == "fill" and item.value:
            filler.fill(item.selector, item.value)
        elif item.action == "upload" and item.value:
            filler.upload(item.selector, item.value)
        elif item.action == "select" and item.value:
            labels = decode_choices(item.value) if item.multi else None
            if labels:
                for label in labels:
                    filler.select(item.selector, label)
            else:
                filler.select(item.selector, item.value)
        elif item.action == "check":
            for selector in _checked_selectors(item):
                filler.check(selector)
        elif item.action == "consent" and consent and item.selector:
            filler.check(item.selector)


def execute_plan(
    plan: ApplyPlan,
    filler: FormFiller,
    *,
    mode: str,
    confirm: str | None,
    reveal: object | None = None,
) -> ApplyExecution:
    if not plan.supported:
        return ApplyExecution(False, "manual", plan.manual_reason, [])
    if plan.human_challenge:
        return ApplyExecution(False, "needs_human", plan.human_challenge, [])

    allowed, reason = submit_allowed(mode, confirm, plan)
    _apply_fields(filler, plan.fields, consent=allowed)
    # Selecting an earlier answer can reveal a follow-up. Fill that after the
    # fields that were on the page at the start, and do not submit while it
    # is still required and blank.
    if callable(reveal):
        extra = reveal()
        if isinstance(extra, list):
            revealed = [item for item in extra if isinstance(item, FieldPlan)]
            plan.fields.extend(revealed)
            _apply_fields(filler, revealed, consent=allowed)
            for item in revealed:
                if field_needs_answer(item):
                    allowed = False
                    reason = reason or "a required field has no saved answer"
                    label = (item.question or item.label or "").strip()
                    if label and label not in plan.unknown_questions:
                        plan.unknown_questions.append(label)

    uploaded = any(action == "upload" for action, _selector, _value in filler.actions)
    if allowed and plan.ats == "greenhouse" and not uploaded and any(
        item.kind == "file" and "cover" not in (item.label or "").casefold() for item in plan.fields
    ):
        allowed = False
        reason = "resume upload is required before submit"
    if allowed and plan.submit_selector:
        filler.submit(plan.submit_selector)
        return ApplyExecution(
            True,
            "submitted",
            None,
            list(filler.actions),
            confirmation_html=getattr(filler, "confirmation_html", "") or "",
            screenshot=getattr(filler, "screenshot", None),
            post_url=str(getattr(filler, "post_url", "") or ""),
            validation_errors=list(getattr(filler, "validation_errors", []) or []),
        )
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
    company: str | None = None,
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
        company=company,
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
    company: str | None = None,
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
            company=company,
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
