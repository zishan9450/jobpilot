"""Structured application questions and a headless render, never a submit.

Salary, work authorisation, and demographic questions are flagged for the
person. They are not filled from a guess. Job-page text is untrusted: a
prompt-injection phrase is recorded and otherwise ignored.
"""

from __future__ import annotations

import base64
import re
from typing import Any

from jobpilot.answers.bank import AnswerEntry, match_question
from jobpilot.apply.detect import detect_challenge
from jobpilot.apply.mapping import ApplyPlan, FieldPlan, _option_match, _profile_key, _profile_value
from jobpilot.apply.standing import StandingAnswers, answer_for_label, is_sensitive_label
from jobpilot.profile import Profile

_INJECTION = re.compile(
    r"(?i)(ignore (all |any |the )?(previous|prior|above) instructions|"
    r"disregard (the )?(above|previous)|you are now (a |an )?(assistant|model)|"
    r"system prompt|developer message)"
)
def sensitive_label(label: str) -> bool:
    return is_sensitive_label(label)


def injection_note(text: str) -> str | None:
    if text and _INJECTION.search(text):
        return "This page included instructions aimed at a model. They were ignored."
    return None


def redact_sensitive(plan: ApplyPlan) -> ApplyPlan:
    """Clear values the product must not invent or auto-send."""
    fields: list[FieldPlan] = []
    for field in plan.fields:
        if (
            field.label
            and sensitive_label(field.label)
            and field.action not in {"consent"}
            and not (field.value and field.source in {"standing", "answer_bank"})
        ):
            fields.append(
                FieldPlan(
                    field.selector,
                    field.label,
                    field.kind,
                    "review",
                    None,
                    "needs you",
                    question=field.label,
                )
            )
            continue
        fields.append(field)
    return ApplyPlan(
        ats=plan.ats,
        url=plan.url,
        supported=plan.supported,
        manual_reason=plan.manual_reason,
        human_challenge=plan.human_challenge,
        fields=fields,
        unknown_questions=list(plan.unknown_questions),
        submit_selector=plan.submit_selector,
        will_submit=plan.will_submit,
        blocked_reason=plan.blocked_reason,
    )


def dedupe_fields(fields: list[FieldPlan]) -> list[FieldPlan]:
    """One row per label. Prefer a filled or uploaded field over an empty duplicate."""
    chosen: dict[str, FieldPlan] = {}
    order: list[str] = []
    for field in fields:
        key = re.sub(r"\s+", " ", (field.label or field.selector).casefold()).strip()
        if not key:
            key = f"#{len(order)}"
        if key not in chosen:
            chosen[key] = field
            order.append(key)
            continue
        current = chosen[key]
        better = field.action in {"fill", "upload", "select"} and current.action == "queue"
        if (not current.value and field.value) or better:
            chosen[key] = field
    return [chosen[key] for key in order]


def application_url(job_source: str, url: str) -> str:
    """Ashby and Lever keep the form on a different path from the posting."""
    if not url:
        return url
    trimmed = url.rstrip("/")
    if job_source == "ashby" and not trimmed.endswith("/application"):
        return trimmed + "/application"
    if job_source == "lever" and not trimmed.endswith("/apply"):
        return trimmed + "/apply"
    return url


def plan_from_questions(
    questions: list[dict[str, Any]],
    *,
    url: str,
    ats: str,
    profile: Profile,
    answers: list[AnswerEntry],
        cover: str,
        resume_path: str,
        cover_path: str = "",
        standing: StandingAnswers | None = None,
) -> ApplyPlan:
    """Map a public question payload (Greenhouse-style) onto a dry-run plan."""
    fields: list[FieldPlan] = []
    unknown: list[str] = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        label = str(question.get("label") or "").strip()
        if not label:
            continue
        raw_fields = question.get("fields") if isinstance(question.get("fields"), list) else []
        first = raw_fields[0] if raw_fields and isinstance(raw_fields[0], dict) else {}
        kind = str(first.get("type") or "input_text")
        name = str(first.get("name") or label)
        options = [str(item.get("label") or item.get("value") or "") for item in (first.get("values") or [])]
        options = [item for item in options if item]
        selector = name
        if sensitive_label(label):
            saved = answer_for_label(standing, label)
            bank = match_question(label, answers)
            source = "standing"
            if not saved and bank is not None:
                saved = bank.answer
                source = "answer_bank"
            if saved:
                fields.append(FieldPlan(selector, label, kind, "fill", saved, source))
                continue
            unknown.append(label)
            fields.append(FieldPlan(selector, label, kind, "review", None, "needs you", question=label))
            continue
        key = _profile_key(label)
        if "file" in kind or key in {"resume", "cover"} and "file" in kind:
            path = cover_path if key == "cover" or "cover" in label.casefold() else resume_path
            fields.append(FieldPlan(selector, label, "file", "upload", path, "profile"))
            continue
        if key == "resume" or (key is None and "file" in kind and "cover" not in label.casefold()):
            fields.append(FieldPlan(selector, label, "file", "upload", resume_path, "profile"))
            continue
        if key == "cover" and "file" in kind:
            fields.append(FieldPlan(selector, label, "file", "upload", cover_path or cover, "profile"))
            continue
        if key:
            value = _profile_value(profile, key, cover)
            if options and value:
                option = _option_match(value, options)
                if option:
                    fields.append(FieldPlan(selector, label, kind, "select", option, "profile"))
                    continue
            if value:
                fields.append(FieldPlan(selector, label, kind, "fill", value, "profile"))
                continue
            fields.append(FieldPlan(selector, label, kind, "review", None, "needs you", label))
            continue
        found = match_question(label, answers)
        if found is None:
            unknown.append(label)
            fields.append(FieldPlan(selector, label, kind, "queue", None, "queued", label))
            continue
        if options:
            option = _option_match(found.answer, options)
            if option is None:
                unknown.append(label)
                fields.append(FieldPlan(selector, label, kind, "queue", None, "queued", label))
                continue
            fields.append(FieldPlan(selector, label, kind, "select", option, "answer_bank", label, found.score))
            continue
        fields.append(FieldPlan(selector, label, kind, "fill", found.answer, "answer_bank", label, found.score))
    fields = dedupe_fields(fields)
    return ApplyPlan(
        ats=ats,
        url=url,
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=fields,
        unknown_questions=unknown,
        submit_selector="",
    )


def fetch_greenhouse_questions(board: str, external_id: str, client: Any) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{external_id}?questions=true"
    payload = client.get_json(url)
    questions = payload.get("questions") if isinstance(payload, dict) else None
    if not isinstance(questions, list):
        return []
    return [item for item in questions if isinstance(item, dict)]


def render_page(url: str, *, timeout_ms: int = 25000) -> tuple[str, bytes | None, str | None]:
    """Load a public application page in headless Chromium. Does not click submit."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_selector("input, textarea, select", timeout=8000)
            except Exception:
                pass
            html = page.content()
            challenge = detect_challenge(html)
            # A captcha script stops submission. Fields already on the page are still read.
            has_fields = "<input" in html.casefold() or "<textarea" in html.casefold()
            shot = page.screenshot(type="jpeg", quality=40) if has_fields else None
            return html, shot, challenge
        finally:
            browser.close()


def screenshot_b64(shot: bytes | None, *, limit: int = 280_000) -> str | None:
    if not shot or len(shot) > limit:
        return None
    return base64.b64encode(shot).decode("ascii")
