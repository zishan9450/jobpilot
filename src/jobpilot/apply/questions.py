"""Shared rules for repeated questions, checkbox answers, and conditional follow-ups.

The inbox and the form planner both use these helpers so one saved answer lines
up with the field that asked it.
"""

from __future__ import annotations

import json
import re

from jobpilot.apply.mapping import FieldPlan, match_option
from jobpilot.textutil import normalize_question

# "Why do you want to work here?" is the same sentence at every company, but the
# answer is not. Questions that name a company ("at Anthropic") already differ
# by text. These phrases still need a company before an answer can be reused.
_COMPANY_SPECIFIC = re.compile(
    r"(?i)("
    r"why (?:do you want to |would you |did you )?(?:work|join|apply)|"
    r"why (?:this|our) (?:company|team|role|mission|product)|"
    r"\bwhy us\b|"
    r"what (?:interests|excites) you|"
    r"why are you interested|"
    r"interested in (?:this|our) (?:company|role|team)|"
    r"\bwork here\b|"
    r"joining (?:us|our)"
    r")"
)
_NAMED_COMPANY = re.compile(
    r"\b(?:at|for|with|join)\s+([A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z][A-Za-z0-9&.'-]*){0,3})"
)
_NAME_STOP = frozenset(
    {
        "here",
        "us",
        "this",
        "the",
        "our",
        "your",
        "company",
        "team",
        "role",
        "position",
        "office",
    }
)

# A follow-up that only exists because of the previous answer. Mentioning
# "your previous response" inside an otherwise standalone question is not enough:
# Greenhouse repeats that phrase on ordinary work-authorization fields.
_CONDITIONAL = re.compile(
    r"(?i)("
    r"if you (?:selected|chose|answered|checked|indicated)|"
    r"\bif yes\b|"
    r"\bif no\b|"
    r"other than\s+['\"]?(?:none of the above|none|no|n/?a|not applicable)|"
    r"also applies to you|"
    r"\bif applicable\b|"
    r"depending on your (?:previous|prior|above)"
    r")"
)
_OTHER_THAN_NONE = re.compile(
    r"(?i)other than\s+['\"]?(?:none of the above|none|no|n/?a|not applicable)"
)
_IF_YES = re.compile(r"(?i)\bif\s+(?:you\s+(?:selected|chose|answered|checked|indicated)\s+)?yes\b")
_IF_NO = re.compile(r"(?i)\bif\s+(?:you\s+(?:selected|chose|answered|checked|indicated)\s+)?no\b")
_NEGATIVE = re.compile(
    r"(?i)^(?:"
    r"no|nope|none|none of the above|none of these|n/?a|not applicable|"
    r"does not apply|do not apply|none apply"
    r")(?:\b|[\s.,;:]|$)"
)
_MULTI_KIND = re.compile(r"(?i)(multi_value_multi_select|multi_select|multiselect|checkbox_group|checkboxes)")


def is_company_specific(question: str) -> bool:
    return bool(_COMPANY_SPECIFIC.search(question or ""))


def named_company(question: str) -> str | None:
    """The company written into the question, when the wording names one."""
    found = _NAMED_COMPANY.search(question or "")
    if found is None:
        return None
    name = found.group(1).strip(" ?.,")
    if not name or name.casefold() in _NAME_STOP:
        return None
    return name


def _company_key(name: str | None) -> str:
    return normalize_question(name or "")


def company_identity(question: str, company: str | None) -> str | None:
    named = named_company(question)
    if named:
        return _company_key(named)
    if is_company_specific(question) and _company_key(company):
        return _company_key(company)
    return None


def answers_compatible(
    asked: str,
    asked_company: str | None,
    saved: str,
    saved_company: str | None,
) -> bool:
    """True when a saved answer is safe to reuse for this asked question.

    Generic questions share across companies. "Why do you want to work here?"
    shares only inside one company. "Why Anthropic?" never fills "Why Databricks?".
    """
    asked_specific = is_company_specific(asked) or named_company(asked) is not None
    saved_specific = is_company_specific(saved) or named_company(saved) is not None
    if not asked_specific and not saved_specific:
        return True
    if not asked_specific or not saved_specific:
        return False
    left = company_identity(asked, asked_company)
    right = company_identity(saved, saved_company)
    if not left or not right:
        return False
    return left == right


def entry_company(tags: tuple[str, ...] | list[str]) -> str | None:
    for tag in tags:
        text = str(tag)
        if text.startswith("company:"):
            name = text.split(":", 1)[1].strip()
            if name:
                return name
    return None


def is_conditional_question(label: str) -> bool:
    return bool(_CONDITIONAL.search(label or ""))


def answer_is_negative(answer: str | None) -> bool:
    text = (answer or "").strip()
    if not text:
        return False
    pieces = decode_choices(text) or [text]
    return all(_NEGATIVE.match(piece.strip()) is not None for piece in pieces if piece.strip())


def followup_applies(label: str, prior_answer: str | None) -> bool | None:
    """Whether a conditional follow-up is on the form.

    True means the prior answer revealed it. False means it stays hidden.
    None means the prior question has no answer yet, so the follow-up is not
    on the live form and must not block the application.
    """
    if not is_conditional_question(label):
        return True
    if prior_answer is None or not str(prior_answer).strip():
        return None
    negative = answer_is_negative(prior_answer)
    affirmative = str(prior_answer).strip().casefold().startswith("yes")
    if _OTHER_THAN_NONE.search(label):
        return not negative
    if _IF_NO.search(label) and not _IF_YES.search(label):
        return negative or str(prior_answer).strip().casefold().startswith("no")
    if _IF_YES.search(label):
        return affirmative and not negative
    if negative:
        return False
    return True


def is_multi_kind(kind: str) -> bool:
    return _MULTI_KIND.search(kind or "") is not None


def encode_choices(selected: list[str]) -> str:
    cleaned = [item.strip() for item in selected if item and item.strip()]
    return json.dumps(cleaned, ensure_ascii=False)


def decode_choices(answer: str) -> list[str] | None:
    text = (answer or "").strip()
    if text.startswith("["):
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(loaded, list) and all(isinstance(item, str) for item in loaded):
            return [item.strip() for item in loaded if item.strip()]
        return None
    if " | " in text:
        parts = [part.strip() for part in text.split(" | ") if part.strip()]
        return parts or None
    return None


def match_many(answer: str, options: list[str]) -> list[str]:
    """Map a saved answer onto every checkbox it names. Unknown extras are dropped."""
    if not answer or not options:
        return []
    encoded = decode_choices(answer)
    wanted = encoded if encoded is not None else [answer.strip()]
    picked: list[str] = []
    for item in wanted:
        found = match_option(item, options)
        if found and found not in picked:
            picked.append(found)
    if encoded is not None:
        return picked
    return picked[:1]


def question_detail(field: FieldPlan | None, company: str = "", title: str = "") -> dict[str, object]:
    """Metadata the inbox needs to render checkboxes and follow-up context."""
    detail: dict[str, object] = {}
    if company:
        detail["company"] = company
    if title:
        detail["title"] = title
    if field is None:
        return detail
    if field.kind:
        detail["kind"] = field.kind
    if field.options:
        detail["options"] = list(field.options)
    if field.multi:
        detail["multi"] = True
    if field.context:
        detail["context"] = field.context
    if field.conditional:
        detail["conditional"] = True
    return detail


def settle_conditionals(fields: list[FieldPlan], unknown: list[str]) -> list[str]:
    """Drop follow-ups the prior answer does not reveal.

    The prior question keeps its place. A follow-up that is still hidden is not
    queued and does not hold the application in needs-you. When the prior answer
    later reveals it, the next replan queues it with that prior question as context.
    """
    dropped: set[str] = set()
    prior_label = ""
    prior_value: str | None = None
    for item in fields:
        label = (item.label or item.question or "").strip()
        if not label or not is_conditional_question(label):
            if label:
                prior_label = label
                prior_value = (item.value or "").strip() or None
            continue
        item.conditional = True
        if prior_label:
            item.context = prior_label
        if not prior_label:
            continue
        applies = followup_applies(label, prior_value)
        if applies is True:
            continue
        item.action = "skip"
        item.required = False
        item.source = "conditional"
        item.value = None if applies is None else "N/A"
        dropped.add(label)
    return [item for item in unknown if item.strip() not in dropped]


def fields_in_fill_order(fields: list[FieldPlan]) -> list[FieldPlan]:
    """Fill independent fields before the follow-ups they reveal."""
    indexed = list(enumerate(fields))
    indexed.sort(key=lambda pair: (1 if pair[1].conditional else 0, pair[0]))
    return [item for _, item in indexed]
