"""Draft a required free-text answer from locked facts only.

Legal and sensitive questions are never sent to a model. A draft that fails
the fact lock, or that names a skill the profile does not contain, is dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Protocol

from jobpilot.apply.mapping import ApplyPlan, FieldPlan, is_choice_kind
from jobpilot.apply.standing import StandingAnswers, is_sensitive_label
from jobpilot.profile import Profile
from jobpilot.tailor.facts import ProseContext, validate_prose
from jobpilot.worker.log import log_event

# Below this, the draft is shown for review and auto-submit stays blocked.
LLM_CONFIDENCE_GATE = 0.75
# A truncated country list must not be guessed from. Deterministic matching covers those.
_MAX_CHOICE_OPTIONS = 40
_APPLIED = {"fill", "select", "check"}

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


def _is_multi(kind: str) -> bool:
    folded = (kind or "").casefold()
    return "multi_select" in folded and "single" not in folded


def is_choice_question(field: FieldPlan) -> bool:
    """A required non-sensitive choice the model may answer from its own options."""
    if not field.required or field.action not in {"queue", "review"}:
        return False
    if (field.value or "").strip():
        return False
    if not is_choice_kind(field.kind or ""):
        return False
    if not field.options:
        return False
    return not blocks_llm(field.label or field.question or "")


def _exact_option(answer: str, options: list[str]) -> str | None:
    folded = (answer or "").strip().casefold().strip("\"'")
    if not folded:
        return None
    for option in options:
        if option.casefold().strip() == folded:
            return option
    return None


def accepted_option(answer: str, options: list[str], *, multi: bool) -> str | None:
    """The option text, or None when the draft is not one of the field's choices."""
    if multi:
        parts = [part.strip() for part in (answer or "").split("|") if part.strip()]
        picked: list[str] = []
        for part in parts:
            match = _exact_option(part, options)
            if match is None or match in picked:
                return None
            picked.append(match)
        return " | ".join(picked) if picked else None
    return _exact_option(answer, options)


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
    if standing.experience_summary.strip():
        lines.append(f"Experience summary: {standing.experience_summary.strip()}")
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
        field
        for field in fields
        if field.source == "llm" and field.action in _APPLIED and (field.value or "").strip()
    ]
    if not allow and (pending or filled):
        return "LLM answers are turned off for auto-submit"
    if pending or any((field.confidence or 0) < LLM_CONFIDENCE_GATE for field in filled):
        return "an LLM answer is below the confidence gate"
    return ""


def facts_fingerprint(profile: Profile, resume_text: str, standing: StandingAnswers | None) -> str:
    corpus = profile_corpus(profile, resume_text, standing)
    return hashlib.sha256(corpus.encode("utf-8")).hexdigest()


def _cache_key(label: str) -> str:
    return re.sub(r"\s+", " ", (label or "").strip().casefold())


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
    writing_style: str = "",
    draft_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replace required free-text gaps with a fact-locked draft. Mutates the plan.

    When the same blank question was already asked and the locked facts have
    not changed, the prior draft is reused and the model is not called again.
    """
    corpus = profile_corpus(profile, resume_text, standing)
    fingerprint = hashlib.sha256(corpus.encode("utf-8")).hexdigest()
    cache: dict[str, Any] = dict(draft_cache or {})
    allowed = {company, title}
    context = ProseContext(company=company, title=title)
    kept: list[str] = []
    for question in plan.unknown_questions:
        kept.append(question)
    for field in plan.fields:
        label = field.label or field.question or ""
        choice = is_choice_question(field)
        if not choice and not is_open_ended(field):
            continue
        if choice and len(field.options) > _MAX_CHOICE_OPTIONS:
            _skip("too_many_options", label, options=len(field.options))
            continue
        cached = cache.get(_cache_key(label))
        if isinstance(cached, dict) and cached.get("facts") == fingerprint:
            if cached.get("skipped"):
                _skip("cached", label, detail=str(cached.get("skipped") or ""))
                continue
            answer = str(cached.get("answer") or "")
            try:
                confidence = float(cached.get("confidence") or 0)
            except (TypeError, ValueError):
                confidence = 0.0
            draft = (answer, confidence) if answer else None
        else:
            draft = _ask(
                provider,
                label,
                corpus,
                company,
                title,
                description,
                options=list(field.options) if choice else None,
                multi=_is_multi(field.kind or ""),
                writing_style=writing_style,
            )
        if draft is None:
            cache[_cache_key(label)] = {"facts": fingerprint, "skipped": "empty"}
            continue
        answer, confidence = draft
        if choice:
            picked = accepted_option(answer, field.options, multi=_is_multi(field.kind or ""))
            if not picked:
                _skip("invalid_option", label)
                cache[_cache_key(label)] = {"facts": fingerprint, "skipped": "invalid_option"}
                continue
            answer = picked
        else:
            violations = validate_prose(answer, profile, context)
            if violations:
                _skip("validate_prose", label, detail=violations[0].kind)
                cache[_cache_key(label)] = {"facts": fingerprint, "skipped": "validate_prose"}
                continue
            skill = invented_skill(answer, corpus, allowed)
            if skill:
                _skip("invented_skill", label, detail=skill)
                cache[_cache_key(label)] = {"facts": fingerprint, "skipped": "invented_skill"}
                continue
        cache[_cache_key(label)] = {"facts": fingerprint, "answer": answer, "confidence": confidence}
        if confidence < LLM_CONFIDENCE_GATE:
            _skip("low_confidence", label, confidence=confidence)
        field.value = answer
        field.source = "llm"
        field.confidence = confidence
        field.question = field.question or field.label
        usable = allow and confidence >= LLM_CONFIDENCE_GATE
        if choice:
            field.action = "select" if usable else "review"
        else:
            field.action = "fill" if usable else "review"
        if usable:
            question = (field.question or "").strip()
            kept = [item for item in kept if item.strip() not in {(label or "").strip(), question}]
    plan.unknown_questions = kept
    return cache


def _blocks(field: FieldPlan) -> bool:
    from jobpilot.apply.mapping import field_needs_answer

    return field_needs_answer(field)


def _skip(reason: str, label: str, **fields: object) -> None:
    log_event("llm.draft_skipped", reason=reason, label=(label or "")[:180], **fields)


def _ask(
    provider: Completer,
    label: str,
    corpus: str,
    company: str,
    title: str,
    description: str,
    *,
    options: list[str] | None = None,
    multi: bool = False,
    writing_style: str = "",
) -> tuple[str, float] | None:
    if options:
        listed = "\n".join(f"- {option}" for option in options)
        system = (
            "You answer one job-application choice question. "
            "Use ONLY the facts in the user message. "
            "Reply with one of the listed options, copied exactly. "
            "Do not invent employers, titles, dates, numbers, skills, or options. "
            "If the facts do not support a listed option, return an empty answer. "
            'Reply as JSON: {"answer": "...", "confidence": 0.0}'
        )
        if multi:
            system += ' For more than one option, separate them with " | ".'
        style = _style_clause(writing_style)
        if style:
            system += " " + style
        user = (
            f"Question: {label}\n\n"
            f"Options:\n{listed}\n\n"
            f"Target role: {title} at {company}\n"
            f"Job description:\n{(description or '')[:4000]}\n\n"
            f"Locked facts:\n{corpus[:8000]}"
        )
    else:
        system = (
            "You write one short answer to a job-application question. "
            "Use ONLY the facts in the user message. "
            "Do not invent employers, titles, dates, numbers, or skills. "
            "If the facts are not enough, return an empty answer. "
            'Reply as JSON: {"answer": "...", "confidence": 0.0}'
        )
        style = _style_clause(writing_style)
        if style:
            system += " " + style
        user = (
            f"Question: {label}\n\n"
            f"Target role: {title} at {company}\n"
            f"Job description:\n{(description or '')[:4000]}\n\n"
            f"Locked facts:\n{corpus[:8000]}"
        )
    try:
        raw = provider.complete(system, user)
    except Exception as exc:
        _skip("error", label, error=type(exc).__name__)
        return None
    parsed = _parse(raw)
    if parsed is None:
        _skip("empty", label)
        return None
    return parsed


def _style_clause(style: str) -> str:
    from jobpilot.copilot import writing_style_note

    return writing_style_note(style)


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
    raw_answer = payload.get("answer")
    if isinstance(raw_answer, list):
        answer = " | ".join(str(item).strip() for item in raw_answer if str(item).strip())
    else:
        answer = str(raw_answer or "").strip()
    if not answer:
        return None
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    return answer, confidence
