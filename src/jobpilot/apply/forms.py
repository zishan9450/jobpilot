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
from jobpilot.apply.mapping import (
    ApplyPlan,
    FieldPlan,
    _profile_key,
    _profile_value,
    decline_option,
    is_choice_kind,
    is_option_only,
    match_option,
    resolve_answer,
    settle_optional,
)
from jobpilot.apply.questions import encode_choices, is_multi_kind, match_many, settle_conditionals
from jobpilot.apply.standing import StandingAnswers, is_sensitive_label
from jobpilot.profile import Profile
from jobpilot.worker.safehttp import install_public_route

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
                    required=field.required,
                    options=list(field.options),
                    option_selectors=dict(field.option_selectors),
                    multi=field.multi,
                    context=field.context,
                    conditional=field.conditional,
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
    company: str | None = None,
) -> ApplyPlan:
    """Map a public question payload (Greenhouse-style) onto a dry-run plan."""
    fields: list[FieldPlan] = []
    unknown: list[str] = []
    required = False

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
        required = bool(question.get("required"))
        multi = is_multi_kind(kind)

        def push(field: FieldPlan, choice_options: list[str] = options) -> None:
            field.required = field.required or required
            if choice_options and is_choice_kind(field.kind or "") and not field.options:
                field.options = list(choice_options)
            fields.append(field)

        if is_option_only(label):
            push(FieldPlan(selector, label, kind, "skip", None, "option"))
            continue
        if sensitive_label(label) and "consent" in label.casefold() and not is_choice_kind(kind):
            push(FieldPlan(selector, label, kind, "skip", None, "consent"))
            continue
        consent_words = ("privacy", "consent", "terms", "gdpr", "i agree", "acknowledge", "sms", "whatsapp")
        if is_choice_kind(kind) and any(word in label.casefold() for word in consent_words):
            from jobpilot.apply.mapping import consent_choice

            picked = consent_choice(label, options) or "Yes"
            if required:
                action = "select" if "select" in kind.casefold() else "check"
                push(FieldPlan(selector, label, kind, action, picked, "consent", label, options=list(options)))
            else:
                push(FieldPlan(selector, label, kind, "consent", None, "human", label))
            continue
        if "file" in kind:
            path = cover_path if "cover" in label.casefold() else resume_path
            field = FieldPlan(selector, label, "file", "upload", path, "profile")
            if "cover" not in label.casefold() and ats == "greenhouse":
                field.required = True
            push(field)
            continue
        key = _profile_key(label)
        if key in {"resume", "cover"}:
            path = cover_path or cover if key == "cover" else resume_path
            push(FieldPlan(selector, label, kind, "upload" if "file" in kind else "fill", path, "profile"))
            continue
        profile_value = _profile_value(profile, key, cover) if key else ""
        resolved = resolve_answer(label, profile, standing, answers, company)
        value = profile_value or (resolved[0] if resolved else "")
        source = "profile" if profile_value else (resolved[1] if resolved else "")
        if is_choice_kind(kind):
            if multi and options:
                picked = match_many(value, options) if value else []
                if not picked:
                    found = match_question(label, answers, company=company)
                    if found is not None and found.answer.strip():
                        picked = match_many(found.answer, options)
                        if picked:
                            source = "answer_bank"
                if picked:
                    push(
                        FieldPlan(
                            selector,
                            label,
                            kind,
                            "check",
                            encode_choices(picked),
                            source or "answer_bank",
                            label,
                            options=list(options),
                            multi=True,
                        )
                    )
                    continue
                unknown.append(label)
                push(
                    FieldPlan(
                        selector,
                        label,
                        kind,
                        "review",
                        None,
                        "needs you",
                        label,
                        options=list(options),
                        multi=True,
                    )
                )
                continue
            option = None
            if re.search(r"(?i)\b(gender|race|ethnic|veteran|disability|demographic)\b", label):
                specific = value if value and "prefer not" not in value.casefold() else ""
                option = match_option(specific, options) if specific else None
                if option is None:
                    option = decline_option(options)
                    source = source or "standing"
            elif value:
                option = match_option(value, options)
            if option is None and options:
                # A standing or profile value that is not one of the choices must not hide
                # the answer the person saved for this exact question.
                found = match_question(label, answers, company=company)
                if found is not None and found.answer.strip():
                    bank_option = match_option(found.answer, options)
                    if bank_option:
                        option = bank_option
                        source = "answer_bank"
            if option:
                push(
                    FieldPlan(
                        selector,
                        label,
                        kind,
                        "select",
                        option,
                        source or "standing",
                        label,
                        options=list(options),
                    )
                )
                continue
            if value and not options:
                push(FieldPlan(selector, label, kind, "fill", value, source or "standing", label))
                continue
            unknown.append(label)
            push(
                FieldPlan(
                    selector,
                    label,
                    kind,
                    "review",
                    None,
                    "needs you",
                    label,
                    options=list(options),
                )
            )
            continue
        if value:
            push(FieldPlan(selector, label, kind, "fill", value, source or "profile", label))
            continue
        unknown.append(label)
        action = "review" if sensitive_label(label) else "queue"
        source_name = "needs you" if action == "review" else "queued"
        push(FieldPlan(selector, label, kind, action, None, source_name, label))
    fields = dedupe_fields(fields)
    unknown = settle_conditionals(fields, unknown)
    unknown = settle_optional(fields, unknown)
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


_BOARD_JOB = re.compile(
    r"https?://(?:job-boards|boards)\.greenhouse\.io/([A-Za-z0-9_-]+)/jobs/(\d+)",
    re.IGNORECASE,
)
_GH_FOR = re.compile(r"[?&]for=([A-Za-z0-9_-]+)", re.IGNORECASE)
_GH_JID = re.compile(r"gh_jid=(\d+)", re.IGNORECASE)
_ASHBY_JOB = re.compile(
    r"https?://jobs\.ashbyhq\.com/([A-Za-z0-9_-]+)/([0-9a-f-]{8,})(?:/application)?",
    re.IGNORECASE,
)


def resolve_form_url(url: str, html: str, source: str = "") -> str:
    """Prefer the real Greenhouse or Ashby form over a company-site shell.

    Embedded boards (Databricks and other company career pages) often return
    no inputs until the iframe or gh_jid target is opened.
    """
    text = html or ""
    found = url or ""
    board_job = _BOARD_JOB.search(text) or _BOARD_JOB.search(found)
    if board_job:
        host = "job-boards" if "job-boards" in board_job.group(0) else "boards"
        found = f"https://{host}.greenhouse.io/{board_job.group(1)}/jobs/{board_job.group(2)}"
    else:
        jid = _GH_JID.search(text) or _GH_JID.search(found)
        board = _GH_FOR.search(text) or _GH_FOR.search(found)
        if jid and board:
            found = f"https://job-boards.greenhouse.io/{board.group(1)}/jobs/{jid.group(1)}"
        else:
            ashby = _ASHBY_JOB.search(text)
            if ashby and "/application" not in (url or ""):
                found = ashby.group(0).rstrip("/")
    detected = source
    if not detected:
        if "greenhouse.io" in found or "gh_jid=" in found:
            detected = "greenhouse"
        elif "ashbyhq.com" in found:
            detected = "ashby"
        elif "lever.co" in found:
            detected = "lever"
    return application_url(detected, found or url)


def missing_core_fields(plan: ApplyPlan, *, trust_standard: bool = False) -> str | None:
    """Block auto-submit when the form did not render, or name/email/resume are absent.

    Greenhouse's questions API lists custom questions and omits the standard
    name, email, and resume inputs. Those plans set trust_standard.
    """
    if not plan.supported or plan.human_challenge:
        return None
    if not plan.fields:
        return "the application form had no fields, so auto-submit is blocked"
    if trust_standard:
        return None
    keys: set[str] = set()
    has_resume = False
    for field in plan.fields:
        key = _profile_key(field.label or "")
        if key:
            keys.add(key)
        value = (field.value or "").strip()
        resume_like = key == "resume" or (
            field.kind == "file" and "cover" not in (field.label or "").casefold()
        ) or field.action == "upload"
        if resume_like and field.action == "upload" and value and not value.casefold().endswith(".md"):
            has_resume = True
    missing: list[str] = []
    if not ({"first_name", "full_name"} & keys):
        missing.append("name")
    if "email" not in keys:
        missing.append("email")
    if not has_resume:
        missing.append("resume")
    if not missing:
        return None
    return "the form is missing " + ", ".join(missing) + ", so auto-submit is blocked"


def fetch_greenhouse_questions(board: str, external_id: str, client: Any) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{external_id}?questions=true"
    payload = client.get_json(url)
    questions = payload.get("questions") if isinstance(payload, dict) else None
    if not isinstance(questions, list):
        return []
    return [item for item in questions if isinstance(item, dict)]


def render_page(
    url: str,
    *,
    timeout_ms: int = 25000,
    source: str = "",
    html: str = "",
) -> tuple[str, bytes | None, str | None]:
    """Load a public application page in headless Chromium. Does not click submit.

    Ashby and Greenhouse embeds are followed to the board URL, then the form
    controls are waited on before the HTML is returned.
    """
    from playwright.sync_api import sync_playwright

    target = resolve_form_url(url, html, source)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            install_public_route(page)
            page.goto(target, wait_until="domcontentloaded", timeout=timeout_ms)
            embedded = resolve_form_url(target, page.content(), source)
            if embedded.rstrip("/") != target.rstrip("/"):
                page.goto(embedded, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_selector("input, textarea, select", timeout=12000)
            except Exception:
                pass
            html_out = page.content()
            challenge = detect_challenge(html_out)
            # A captcha script stops submission. Fields already on the page are still read.
            has_fields = "<input" in html_out.casefold() or "<textarea" in html_out.casefold()
            shot = page.screenshot(type="jpeg", quality=40) if has_fields else None
            return html_out, shot, challenge
        finally:
            browser.close()


def screenshot_b64(shot: bytes | None, *, limit: int = 280_000) -> str | None:
    if not shot or len(shot) > limit:
        return None
    return base64.b64encode(shot).decode("ascii")
