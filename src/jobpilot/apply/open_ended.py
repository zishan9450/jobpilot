"""Draft a required free-text answer from locked facts only.

Legal and sensitive questions are never sent to a model. A draft that fails
the fact lock, or that names a skill the profile does not contain, is dropped.
"""

from __future__ import annotations

import json
import re
from typing import Protocol

from jobpilot.apply.mapping import ApplyPlan, FieldPlan, is_choice_kind
from jobpilot.apply.standing import StandingAnswers, is_sensitive_label
from jobpilot.profile import Profile
from jobpilot.tailor.facts import ProseContext, validate_prose

# Below this, the draft is shown for review and auto-submit stays blocked.
LLM_CONFIDENCE_GATE = 0.75

_NO_LLM = re.compile(
    r"(?i)("
    r"arbitrat|"
    r"\bagreements?\b|"
    r"criminal|felony|conviction|arrest record|"
    r"equal employment|\beeo\b|self-identify|"
    r"start date|earliest start|when can you start|available to start|date can you start|"
    r"date of birth|social security|\bssn\b"
    r")"
)
_TEXT_KINDS = {"text", "textarea", "input_text", "long_text", "short_text", ""}
_TOKEN = re.compile(r"\b[A-Z][A-Za-z0-9.+#]{2,}\b")
_STOP = {"The", "This", "That", "And", "For", "With", "From", "Your", "Role", "Team", "Why", "What", "How"}


class Completer(Protocol):
    def complete(self, system: str, user: str) -> str: ...


def blocks_llm(label: str) -> bool:
    """True when a model must not answer, even if the field is required."""
    text = label or ""
    if is_sensitive_label(text):
        return True
    return _NO_LLM.search(text) is not None


def is_open_ended(field: FieldPlan) -> bool:
    if not field.required or field.action not in {"queue", "review"}:
        return False
    if (field.value or "").strip():
        return False
    kind = (field.kind or "").casefold()
    if kind == "file" or is_choice_kind(kind):
        return False
    if kind not in _TEXT_KINDS and "text" not in kind:
        return False
    return not blocks_llm(field.label or field.question or "")


def public_standing_text(standing: StandingAnswers | None) -> str:
    """Non-sensitive standing facts. Salary, visa, and demographics stay out."""
    if standing is None:
        return ""
    lines: list[str] = []
    if standing.notice_period.strip():
        lines.append(f"Notice period: {standing.notice_period.strip()}")
    if standing.years_experience.strip():
        lines.append(f"Years of experience: {standing.years_experience.strip()}")
    if standing.pronouns.strip():
        lines.append(f"Pronouns: {standing.pronouns.strip()}")
    if standing.current_company.strip():
        lines.append(f"Current company: {standing.current_company.strip()}")
    if standing.current_title.strip():
        lines.append(f"Current title: {standing.current_title.strip()}")
    if standing.work_from_office_ok.strip():
        lines.append(f"Office attendance: {standing.work_from_office_ok.strip()}")
    for key, value in standing.links.items():
        if str(value).strip():
            lines.append(f"{key}: {str(value).strip()}")
    return "\n".join(lines)


def profile_corpus(profile: Profile, resume_text: str, standing: StandingAnswers | None) -> str:
    parts = [
        profile.person.name,
        profile.person.email,
        profile.person.phone,
        profile.person.location,
        profile.headline,
        ", ".join(profile.skills),
        resume_text or "",
        public_standing_text(standing),
    ]
    for role in profile.experience:
        parts.extend([role.company, role.title, role.start, role.end, role.location])
        parts.extend(bullet.text for bullet in role.bullets)
    for project in profile.projects:
        parts.extend([project.name, project.description])
        parts.extend(bullet.text for bullet in project.bullets)
    for school in profile.education:
        parts.extend([school.school, school.degree, school.end])
    return "\n".join(part for part in parts if part)


def invented_skill(answer: str, corpus: str, allowed: set[str]) -> str | None:
    """A capitalized token that is not in the locked text or the target role."""
    folded = corpus.casefold()
    allowed_folded = {item.casefold() for item in allowed if item}
    for token in _TOKEN.findall(answer or ""):
        if token in _STOP:
            continue
        if token.casefold() in allowed_folded or token.casefold() in folded:
            continue
        return token
    return None


def llm_submit_block(fields: list[FieldPlan], *, allow: bool) -> str:
    """Why an LLM draft must not be auto-submitted. Empty when it may."""
    pending = [field for field in fields if field.source == "llm" and _blocks(field)]
    filled = [
        field for field in fields if field.source == "llm" and field.action == "fill" and (field.value or "").strip()
    ]
    if not allow and (pending or filled):
        return "LLM answers are turned off for auto-submit"
    if pending or any((field.confidence or 0) < LLM_CONFIDENCE_GATE for field in filled):
        return "an LLM answer is below the confidence gate"
    return ""


def fill_open_ended(
    plan: ApplyPlan,
    *,
    profile: Profile,
    company: str,
    title: str,
    description: str,
    resume_text: str,
    standing: StandingAnswers | None,
    provider: Completer,
    allow: bool,
) -> None:
    """Replace required free-text gaps with a fact-locked draft. Mutates the plan."""
    corpus = profile_corpus(profile, resume_text, standing)
    allowed = {company, title}
    context = ProseContext(company=company, title=title)
    kept: list[str] = []
    for question in plan.unknown_questions:
        kept.append(question)
    for field in plan.fields:
        if not is_open_ended(field):
            continue
        draft = _ask(provider, field.label or field.question or "", corpus, company, title, description)
        if draft is None:
            continue
        answer, confidence = draft
        if validate_prose(answer, profile, context):
            continue
        skill = invented_skill(answer, corpus, allowed)
        if skill:
            continue
        field.value = answer
        field.source = "llm"
        field.confidence = confidence
        field.question = field.question or field.label
        usable = allow and confidence >= LLM_CONFIDENCE_GATE
        field.action = "fill" if usable else "review"
        if usable:
            label = (field.label or "").strip()
            question = (field.question or "").strip()
            kept = [item for item in kept if item.strip() not in {label, question}]
    plan.unknown_questions = kept


def _blocks(field: FieldPlan) -> bool:
    from jobpilot.apply.mapping import field_needs_answer

    return field_needs_answer(field)


def _ask(
    provider: Completer,
    label: str,
    corpus: str,
    company: str,
    title: str,
    description: str,
) -> tuple[str, float] | None:
    system = (
        "You write one short answer to a job-application question. "
        "Use ONLY the facts in the user message. "
        "Do not invent employers, titles, dates, numbers, or skills. "
        "If the facts are not enough, return an empty answer. "
        'Reply as JSON: {"answer": "...", "confidence": 0.0}'
    )
    user = (
        f"Question: {label}\n\n"
        f"Target role: {title} at {company}\n"
        f"Job description:\n{(description or '')[:4000]}\n\n"
        f"Locked facts:\n{corpus[:8000]}"
    )
    try:
        raw = provider.complete(system, user)
    except Exception:
        return None
    return _parse(raw)


def _parse(raw: str) -> tuple[str, float] | None:
    text = (raw or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    answer = str(payload.get("answer") or "").strip()
    if not answer:
        return None
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    return answer, confidence
