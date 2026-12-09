"""Map an application form to profile fields and saved answers.

The mapping is pure: HTML in, a plan out. Tests use fixtures, not live sites.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, Tag
from rapidfuzz import fuzz

from jobpilot.answers.bank import AnswerEntry, match_question
from jobpilot.apply.standing import StandingAnswers, answer_for_label, is_sensitive_label
from jobpilot.profile import Profile

# Longer phrases first so "first name" wins over "name".
_SYNONYMS: tuple[tuple[str, str], ...] = (
    ("first name", "first_name"),
    ("given name", "first_name"),
    ("last name", "last_name"),
    ("family name", "last_name"),
    ("surname", "last_name"),
    ("full name", "full_name"),
    ("linkedin", "linkedin"),
    ("git hub", "github"),
    ("github", "github"),
    ("portfolio", "website"),
    ("website", "website"),
    ("e-mail", "email"),
    ("email", "email"),
    ("telephone", "phone"),
    ("mobile", "phone"),
    ("phone", "phone"),
    ("cover letter", "cover"),
    ("cover note", "cover"),
    ("curriculum", "resume"),
    ("resume", "resume"),
    ("current location", "location"),
    ("location", "location"),
    ("city", "location"),
    ("country", "country"),
    ("name", "full_name"),
)
_CONSENT = ("privacy", "consent", "terms", "gdpr", "i agree", "acknowledge")


@dataclass
class Control:
    selector: str
    label: str
    kind: str
    required: bool
    options: list[str] = field(default_factory=list)
    option_selectors: dict[str, str] = field(default_factory=dict)


@dataclass
class FieldPlan:
    selector: str
    label: str
    kind: str
    action: str
    value: str | None
    source: str
    question: str | None = None
    match_score: float | None = None


@dataclass
class ApplyPlan:
    ats: str
    url: str
    supported: bool
    manual_reason: str | None
    human_challenge: str | None
    fields: list[FieldPlan]
    unknown_questions: list[str]
    submit_selector: str
    will_submit: bool = False
    blocked_reason: str | None = None


def split_name(name: str) -> tuple[str, str]:
    parts = [part for part in name.split() if part]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _css_attr(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def selector_for(element: Tag) -> str:
    tag = element.name or "input"
    element_id = element.get("id")
    if isinstance(element_id, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", element_id):
        return f"#{element_id}"
    name = element.get("name")
    if isinstance(name, str) and name:
        return f'{tag}[name="{_css_attr(name)}"]'
    aria = element.get("aria-label")
    if isinstance(aria, str) and aria:
        return f'{tag}[aria-label="{_css_attr(aria)}"]'
    return ""


def _label_text(soup: BeautifulSoup, element: Tag) -> str:
    element_id = element.get("id")
    if isinstance(element_id, str):
        label = soup.find("label", attrs={"for": element_id})
        if isinstance(label, Tag):
            return label.get_text(" ", strip=True)
    parent = element.find_parent("label")
    if isinstance(parent, Tag):
        return parent.get_text(" ", strip=True)
    aria = element.get("aria-label")
    if isinstance(aria, str) and aria.strip():
        return aria.strip()
    labelledby = element.get("aria-labelledby")
    if isinstance(labelledby, str):
        parts: list[str] = []
        for item_id in labelledby.split():
            node = soup.find(id=item_id)
            if isinstance(node, Tag):
                parts.append(node.get_text(" ", strip=True))
        if parts:
            return " ".join(parts)
    placeholder = element.get("placeholder")
    if isinstance(placeholder, str) and placeholder.strip():
        return placeholder.strip()
    previous = element.find_previous("label")
    if isinstance(previous, Tag):
        return previous.get_text(" ", strip=True)
    return ""


def _kind(element: Tag) -> str:
    if element.name == "textarea":
        return "textarea"
    if element.name == "select":
        return "select"
    input_type = str(element.get("type") or "text").casefold()
    if input_type in {"hidden", "submit", "button", "image", "reset", "password"}:
        return input_type
    if input_type == "file":
        return "file"
    if input_type == "checkbox":
        return "checkbox"
    if input_type == "radio":
        return "radio"
    return "text"


def _block_question(element: Tag) -> str:
    """The question that owns a radio or checkbox, not the option text."""
    block = element.find_parent(
        class_=lambda value: isinstance(value, str)
        and ("application-question" in value or "custom-question" in value)
    )
    if not isinstance(block, Tag):
        block = element.find_parent("fieldset")
    if not isinstance(block, Tag):
        return ""
    for selector in (".application-label .text", ".application-label", "legend"):
        node = block.select_one(selector)
        if isinstance(node, Tag):
            text = node.get_text(" ", strip=True)
            if text:
                return text
    return ""


def _option_caption(element: Tag) -> str:
    parent = element.find_parent("label")
    if isinstance(parent, Tag):
        return parent.get_text(" ", strip=True)
    sibling = element.find_next(["span", "label"])
    if isinstance(sibling, Tag) and sibling.parent == element.parent:
        return sibling.get_text(" ", strip=True)
    return ""


def extract_controls(html: str) -> tuple[list[Control], str]:
    soup = BeautifulSoup(html, "html.parser")
    controls: list[Control] = []
    grouped: dict[tuple[str, str], Control] = {}
    for element in soup.find_all(["input", "textarea", "select"]):
        if not isinstance(element, Tag):
            continue
        kind = _kind(element)
        if kind in {"hidden", "submit", "button", "image", "reset", "password"}:
            continue
        selector = selector_for(element)
        required = element.has_attr("required") or element.get("aria-required") == "true"
        if kind in {"radio", "checkbox"}:
            question = _block_question(element)
            name = str(element.get("name") or "")
            caption = _option_caption(element)
            if question and name and caption:
                key = (question, name if kind == "radio" else f"check:{question}")
                control = grouped.get(key)
                if control is None:
                    control = Control(selector, question, "choice", required, [], {})
                    grouped[key] = control
                    controls.append(control)
                if caption not in control.options:
                    control.options.append(caption)
                    control.option_selectors[caption] = selector
                continue
        label = _label_text(soup, element)
        options: list[str] = []
        if kind == "select":
            for option in element.find_all("option"):
                if isinstance(option, Tag):
                    text = option.get_text(" ", strip=True)
                    if text:
                        options.append(text)
        controls.append(Control(selector, label, kind, required, options))
    submit = soup.select_one("button[type=submit], input[type=submit]")
    submit_selector = ""
    if isinstance(submit, Tag):
        submit_selector = selector_for(submit) or "button[type=submit]"
    return controls, submit_selector


def _profile_key(label: str) -> str | None:
    folded = label.casefold()
    best: tuple[int, str] | None = None
    for phrase, key in _SYNONYMS:
        if re.search(rf"\b{re.escape(phrase)}\b", folded) and (best is None or len(phrase) > best[0]):
            best = (len(phrase), key)
    return None if best is None else best[1]


def _is_consent(label: str) -> bool:
    folded = label.casefold()
    return any(word in folded for word in _CONSENT)


def _country(location: str) -> str:
    from jobpilot.score.fit import country_from_location

    return country_from_location(location)


def _profile_value(profile: Profile, key: str, cover: str) -> str:
    person = profile.person
    first, last = split_name(person.name)
    values = {
        "first_name": first,
        "last_name": last,
        "full_name": person.name,
        "email": person.email,
        "phone": person.phone,
        "linkedin": person.links.get("linkedin", ""),
        "github": person.links.get("github", ""),
        "website": person.links.get("website", ""),
        "location": person.location,
        "country": _country(person.location),
        "cover": cover,
        "resume": "",
    }
    return values.get(key, "")


def _option_match(answer: str, options: list[str]) -> str | None:
    folded = answer.casefold().strip()
    for option in options:
        if option.casefold().strip() == folded or folded in option.casefold():
            return option
    best_option = ""
    best_score = 0.0
    for option in options:
        score = float(fuzz.token_set_ratio(folded, option.casefold()))
        if score > best_score:
            best_score = score
            best_option = option
    if best_score >= 90:
        return best_option
    return None


_OPTION_TOKENS = frozenset(
    {
        "yes",
        "no",
        "male",
        "female",
        "other",
        "others",
        "naukri",
        "prefer not to disclose",
        "not applicable",
        "instahyre",
        "glassdoor",
        "iim jobs",
        "linkedin",
        "type your response",
        "meesho job site",
        "0 to 30 days",
        "30 to 60 days",
        "60 to 90 days",
    }
)
_PAST_EMPLOYER = re.compile(
    r"(?i)(been employed by|previously worked|have you previously|ever worked|worked for|worked at|"
    r"employed by)"
)


def is_option_only(label: str) -> bool:
    """A radio/checkbox caption, not a question. These must not enter the answer queue."""
    text = re.sub(r"\s+", " ", (label or "").strip().casefold()).strip(" *")
    return text in _OPTION_TOKENS


def past_employer_answer(profile: Profile, label: str) -> str | None:
    """Yes only when that employer is in the locked work history. Otherwise No."""
    if not label or not _PAST_EMPLOYER.search(label):
        return None
    folded = label.casefold()
    for role in profile.experience:
        name = (role.company or "").strip()
        if len(name) < 2:
            continue
        if name.casefold() in folded:
            return "Yes"
        short = name.split(",")[0].strip()
        if len(short) >= 3 and short.casefold() in folded:
            return "Yes"
    return "No"


def _remember_unknown(unknown: list[str], question: str) -> None:
    if question and not is_option_only(question):
        unknown.append(question)


def _map_choice(
    control: Control,
    profile: Profile,
    answers: list[AnswerEntry],
    standing: StandingAnswers | None,
    fields: list[FieldPlan],
    unknown: list[str],
) -> None:
    question = control.label.strip()
    saved = past_employer_answer(profile, question) or answer_for_label(standing, question, profile)
    source = "profile" if past_employer_answer(profile, question) else "standing"
    if not saved:
        found = match_question(question, answers)
        if found is not None:
            saved = found.answer
            source = "answer_bank"
    if saved and control.options:
        option = _option_match(saved, control.options)
        if option:
            fields.append(
                FieldPlan(
                    control.option_selectors.get(option, control.selector),
                    question,
                    "choice",
                    "check",
                    option,
                    source,
                    question,
                )
            )
            return
    _remember_unknown(unknown, question)
    fields.append(FieldPlan(control.selector, question, "choice", "review", None, "needs you", question))


def map_fields(
    html: str,
    profile: Profile,
    answers: list[AnswerEntry],
    *,
    url: str,
    ats: str,
    supported: bool,
    manual_reason: str | None,
    challenge: str | None,
    cover: str,
    resume_path: str,
    standing: StandingAnswers | None = None,
) -> ApplyPlan:
    controls, submit_selector = extract_controls(html)
    if not supported:
        return ApplyPlan(
            ats=ats,
            url=url,
            supported=supported,
            manual_reason=manual_reason,
            human_challenge=challenge,
            fields=[],
            unknown_questions=[],
            submit_selector=submit_selector,
            blocked_reason=challenge or manual_reason,
        )

    file_controls = [control for control in controls if control.kind == "file"]
    fields: list[FieldPlan] = []
    unknown: list[str] = []
    for control in controls:
        if not control.selector:
            fields.append(
                FieldPlan(control.selector, control.label, control.kind, "review", None, "unmapped")
            )
            continue
        if control.kind == "checkbox" and _is_consent(control.label):
            fields.append(
                FieldPlan(
                    control.selector,
                    control.label,
                    control.kind,
                    "consent",
                    None,
                    "human",
                    question=control.label,
                )
            )
            continue
        if control.kind == "checkbox":
            fields.append(
                FieldPlan(control.selector, control.label, control.kind, "review", None, "human")
            )
            continue
        if control.kind == "choice":
            _map_choice(control, profile, answers, standing, fields, unknown)
            continue
        if is_sensitive_label(control.label):
            saved = answer_for_label(standing, control.label, profile)
            bank = match_question(control.label.strip() or control.selector, answers)
            source = "standing"
            if not saved and bank is not None:
                saved = bank.answer
                source = "answer_bank"
            question = control.label.strip() or control.selector
            if saved:
                action = "select" if control.kind == "select" else "fill"
                option = _option_match(saved, control.options) if control.kind == "select" else saved
                if control.kind == "select" and option is None:
                    _remember_unknown(unknown, question)
                    fields.append(
                        FieldPlan(control.selector, control.label, control.kind, "review", None, "needs you", question)
                    )
                else:
                    fields.append(
                        FieldPlan(
                            control.selector,
                            control.label,
                            control.kind,
                            action,
                            option,
                            source,
                            question,
                        )
                    )
            else:
                _remember_unknown(unknown, question)
                fields.append(
                    FieldPlan(control.selector, control.label, control.kind, "review", None, "needs you", question)
                )
            continue
        key = _profile_key(control.label)
        if control.kind == "file" and (key == "resume" or len(file_controls) == 1):
            fields.append(
                FieldPlan(control.selector, control.label or "Resume", "file", "upload", resume_path, "profile")
            )
            continue
        if key:
            value = resume_path if key == "resume" else _profile_value(profile, key, cover)
            if not value:
                value = answer_for_label(standing, control.label, profile) or ""
            action = "upload" if key == "resume" or control.kind == "file" else "fill"
            if key == "cover" and not value:
                fields.append(FieldPlan(control.selector, control.label, control.kind, "skip", None, "empty"))
                continue
            fields.append(FieldPlan(control.selector, control.label, control.kind, action, value or None, "profile"))
            continue

        question = control.label.strip() or control.selector
        found = match_question(question, answers)
        employer = past_employer_answer(profile, question)
        if employer:
            if control.options:
                option = _option_match(employer, control.options) or employer
                fields.append(
                    FieldPlan(control.selector, control.label, control.kind, "select", option, "profile", question)
                )
            else:
                fields.append(
                    FieldPlan(control.selector, control.label, control.kind, "fill", employer, "profile", question)
                )
            continue
        direct = answer_for_label(standing, question, profile)
        if direct:
            if control.kind == "select":
                option = _option_match(direct, control.options)
                if option is None:
                    _remember_unknown(unknown, question)
                    fields.append(
                        FieldPlan(control.selector, control.label, control.kind, "review", None, "needs you", question)
                    )
                    continue
                fields.append(
                    FieldPlan(control.selector, control.label, control.kind, "select", option, "standing", question)
                )
                continue
            fields.append(
                FieldPlan(control.selector, control.label, control.kind, "fill", direct, "standing", question)
            )
            continue
        if found is None:
            _remember_unknown(unknown, question)
            fields.append(
                FieldPlan(control.selector, control.label, control.kind, "queue", None, "queued", question)
            )
            continue
        if control.kind == "select":
            option = _option_match(found.answer, control.options)
            if option is None:
                _remember_unknown(unknown, question)
                fields.append(
                    FieldPlan(
                        control.selector,
                        control.label,
                        control.kind,
                        "queue",
                        None,
                        "queued",
                        question,
                    )
                )
                continue
            fields.append(
                FieldPlan(
                    control.selector,
                    control.label,
                    control.kind,
                    "select",
                    option,
                    "answer_bank",
                    question,
                    found.score,
                )
            )
            continue
        fields.append(
            FieldPlan(
                control.selector,
                control.label,
                control.kind,
                "fill",
                found.answer,
                "answer_bank",
                question,
                found.score,
            )
        )
    return ApplyPlan(
        ats=ats,
        url=url,
        supported=True,
        manual_reason=None,
        human_challenge=challenge,
        fields=fields,
        unknown_questions=unknown,
        submit_selector=submit_selector,
    )
