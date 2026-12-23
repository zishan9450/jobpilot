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
    ("place of residence", "country"),
    ("location", "location"),
    ("city", "location"),
    ("country", "country"),
    ("name", "full_name"),
)
_CONSENT = (
    "privacy",
    "consent",
    "terms",
    "gdpr",
    "i agree",
    "acknowledge",
    "sms",
    "whatsapp",
    "text message",
    "text messages",
)
_FILE_BUTTON = frozenset({"attach", "browse", "upload", "choose file", "choose a file", "dropbox", "enter manually"})
_ACK_OPTION = re.compile(
    r"(?i)(acknowledge|confirm|i agree|i have read|i have reviewed|yes)"
)


@dataclass
class Control:
    selector: str
    label: str
    kind: str
    required: bool
    options: list[str] = field(default_factory=list)
    option_selectors: dict[str, str] = field(default_factory=dict)
    multi: bool = False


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
    required: bool = False
    confidence: float | None = None
    options: list[str] = field(default_factory=list)
    option_selectors: dict[str, str] = field(default_factory=dict)
    multi: bool = False
    context: str | None = None
    conditional: bool = False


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


def _file_label(soup: BeautifulSoup, element: Tag) -> str:
    """Greenhouse hides the file input and labels it Attach. Use the upload heading."""
    group = element.find_parent(attrs={"aria-labelledby": True})
    labelledby = ""
    if isinstance(group, Tag):
        labelledby = str(group.get("aria-labelledby") or "")
    if not labelledby:
        parent = element.find_parent(class_=lambda value: isinstance(value, str) and "file-upload" in value)
        if isinstance(parent, Tag):
            heading = parent.select_one(".upload-label, .label")
            if isinstance(heading, Tag):
                text = heading.get_text(" ", strip=True)
                if text:
                    return text
    for item_id in labelledby.split():
        node = soup.find(id=item_id)
        if isinstance(node, Tag):
            text = node.get_text(" ", strip=True)
            if text:
                return text
    element_id = str(element.get("id") or element.get("name") or "").casefold()
    if "cover" in element_id:
        return "Cover Letter"
    if "resume" in element_id or element_id in {"file", "cv"}:
        return "Resume/CV"
    return ""


def _label_text(soup: BeautifulSoup, element: Tag) -> str:
    if _kind(element) == "file":
        headed = _file_label(soup, element)
        if headed:
            return headed
    element_id = element.get("id")
    if isinstance(element_id, str):
        label = soup.find("label", attrs={"for": element_id})
        if isinstance(label, Tag):
            text = label.get_text(" ", strip=True)
            if text.casefold() not in _FILE_BUTTON:
                return text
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
    role = str(element.get("role") or "").casefold()
    popup = str(element.get("aria-haspopup") or "").casefold()
    if role == "combobox" or popup in {"listbox", "true"}:
        return "select"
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


def _is_hidden(element: Tag) -> bool:
    """A conditional follow-up that the live form has not revealed."""
    current: Tag | None = element
    while isinstance(current, Tag):
        if current.has_attr("hidden") or str(current.get("aria-hidden") or "").casefold() == "true":
            return True
        style = str(current.get("style") or "").casefold().replace(" ", "")
        if "display:none" in style or "visibility:hidden" in style:
            return True
        classes = current.get("class") or []
        if isinstance(classes, str):
            classes = classes.split()
        folded = {str(item).casefold() for item in classes}
        if "hidden" in folded or "d-none" in folded:
            return True
        if current.name in {"body", "html", "form"}:
            break
        parent = current.parent
        current = parent if isinstance(parent, Tag) else None
    return False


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
        if kind != "file" and _is_hidden(element):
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
                control.required = control.required or required
                if caption not in control.options:
                    control.options.append(caption)
                    control.option_selectors[caption] = selector
                if kind == "checkbox" and len(control.options) > 1:
                    control.multi = True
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
    # "By selecting YES, I consent ... at the phone number provided" is not a phone field.
    if _is_consent(label):
        return None
    best: tuple[int, str] | None = None
    for phrase, key in _SYNONYMS:
        if re.search(rf"\b{re.escape(phrase)}\b", folded) and (best is None or len(phrase) > best[0]):
            best = (len(phrase), key)
    if best is None:
        return None
    key = best[1]
    # "remote location" is not the person's city. Only short or explicit location labels map.
    if key == "location" and len(folded.split()) > 5 and not re.search(
        r"current location|your location|your city|city of residence|where do you live|where are you based",
        folded,
    ):
        return None
    return key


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


def _norm_option(text: str) -> str:
    raw = (text or "").casefold().strip()
    raw = re.sub(r"[^a-z0-9+#.]+", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def _has_phrase(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack) is not None


def _prefix_collision(left: str, right: str) -> bool:
    """True when one string merely extends the other, as india/indiana or india/indian."""
    if not left or not right or left == right:
        return False
    short, long = (left, right) if len(left) <= len(right) else (right, left)
    if long.startswith(short) and not _has_phrase(short, long):
        return True
    return any(token.startswith(short) and token != short for token in long.split())


def _option_match(answer: str, options: list[str]) -> str | None:
    """Exact and whole-phrase matches win. A bare substring does not.

    ``India`` matches ``India`` and ``Republic of India``. It does not match
    ``Indiana`` or ``British Indian Ocean Territory``.
    """
    folded = _norm_option(answer)
    if not folded:
        return None
    exact = [option for option in options if _norm_option(option) == folded]
    if exact:
        return min(exact, key=len)
    bounded = [option for option in options if _has_phrase(folded, _norm_option(option))]
    if bounded:
        bounded.sort(key=lambda option: (len(_norm_option(option)), option))
        return bounded[0]
    best_option = ""
    best_score = 0.0
    for option in options:
        norm = _norm_option(option)
        if _prefix_collision(folded, norm):
            continue
        score = float(fuzz.token_set_ratio(folded, norm))
        if score > best_score:
            best_score = score
            best_option = option
    if best_score >= 90 and best_option:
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
        "none of the above",
        "none of these",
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
    r"(?i)(been employed by|previously worked|ever worked|worked for|worked at|employed by)"
)
_DURATION = re.compile(
    r"^(?:below\s+)?(?:<\s*)?\d+\s*\+?(?:\s*(?:yrs?|years?|days?|months?))?"
    r"(?:\s*(?:to|-)\s*(?:<\s*)?\d+\s*\+?(?:\s*(?:yrs?|years?|days?|months?))?)?$"
)
_DECLINE_OPTION = re.compile(
    r"(?i)(prefer not to (?:say|answer|disclose)|decline to|do not wish|don't wish|not to disclose|not to say)"
)
_DEMO_LABEL = re.compile(
    r"(?i)\b(gender|race|ethnic|veteran|disability|self-identify|demographic|diverse and inclusive)\b"
)
_CHOICE_KINDS = {"choice", "radio", "checkbox", "select"}


def _clean_option_label(label: str) -> str:
    text = (label or "").casefold().replace("✱", " ")
    text = re.sub(r"[^a-z0-9 +<.-]", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .")


def is_option_only(label: str) -> bool:
    """A radio/checkbox caption, not a question. These must not enter the answer queue."""
    text = _clean_option_label(label)
    if text in _OPTION_TOKENS or text == "attach":
        return True
    return _DURATION.fullmatch(text) is not None


def is_choice_kind(kind: str) -> bool:
    folded = (kind or "").casefold()
    return folded in _CHOICE_KINDS or "select" in folded


def is_resume_field(field: FieldPlan) -> bool:
    selector = (field.selector or "").casefold()
    label = (field.label or "").casefold()
    if field.kind == "file" and "cover" not in selector and "cover" not in label:
        return True
    return "resume" in selector or label in {"resume", "resume/cv", "cv"} or _profile_key(field.label or "") == "resume"


def resume_upload_ready(
    plan_fields: list[FieldPlan],
    *,
    ats: str = "",
    resume_path: str = "",
    require_field: bool | None = None,
) -> bool:
    """True when a resume control, if present, has a real upload.

    Live Greenhouse submit also requires the resume control to be on the plan.
    The questions API sometimes omits the standard resume input, so a missing
    field is allowed only when require_field is false.
    """
    resume_fields = [field for field in plan_fields if is_resume_field(field)]
    greenhouse = (ats or "").casefold() == "greenhouse"
    must_have_field = greenhouse if require_field is None else require_field
    if not resume_fields:
        return not must_have_field
    path = (resume_path or "").strip()
    for item in resume_fields:
        value = (item.value or "").strip()
        if item.action == "upload" and value and not value.casefold().endswith(".md"):
            return True
        if item.action == "upload" and path and not path.casefold().endswith(".md") and value:
            return True
    return False


def field_needs_answer(field: FieldPlan) -> bool:
    """True when a required field still blocks submit.

    Optional questions never block. Blank labels are not questions. A required
    consent control is answered only once it is checked or a choice is selected.
    A skipped or empty resume upload still blocks.
    """
    label = (field.label or "").strip()
    if is_resume_field(field) and field.required:
        value = (field.value or "").strip()
        return field.action != "upload" or not value or value.casefold().endswith(".md")
    if not label or is_option_only(label):
        return False
    if field.action == "check":
        return False
    if field.action == "skip":
        return bool(field.required and _is_consent(label))
    if field.action in {"fill", "upload", "select"} and (field.value or "").strip():
        return False
    if not field.required:
        return False
    if field.kind not in {"checkbox", "radio", "choice", "select"} and _is_consent(label):
        return field.action in {"review", "queue", "consent"}
    if field.action in {"review", "queue", "fill", "upload", "select"}:
        return True
    if field.action == "consent":
        return True
    return False


def consent_choice(label: str, options: list[str]) -> str | None:
    """Yes, or the single acknowledge option Greenhouse uses for a privacy notice."""
    if options:
        yes = [option for option in options if option.casefold().strip(" .") == "yes"]
        if yes:
            return yes[0]
        ack = [option for option in options if _ACK_OPTION.search(option)]
        if ack:
            return min(ack, key=len)
        if len(options) == 1:
            return options[0]
        return None
    folded = (label or "").casefold()
    if "sms" in folded or "whatsapp" in folded or "text message" in folded:
        return "Yes"
    if "acknowledge" in folded or "privacy" in folded:
        return "Acknowledge/Confirm"
    return "Yes"


def stamp_required(fields: list[FieldPlan], controls: list[Control]) -> None:
    """Copy the HTML required flag onto the plan. Mapping builds plans first."""
    by_selector = {control.selector: control.required for control in controls if control.selector}
    by_label: dict[str, bool] = {}
    for control in controls:
        label = (control.label or "").strip()
        if label:
            by_label[label] = by_label.get(label, False) or control.required
    for item in fields:
        if item.selector in by_selector:
            item.required = item.required or by_selector[item.selector]
        label = (item.label or "").strip()
        if label in by_label:
            item.required = item.required or by_label[label]


def settle_optional(fields: list[FieldPlan], unknown: list[str]) -> list[str]:
    """Optional unknowns are skipped. They are not queued and they do not block."""
    dropped: set[str] = set()
    for item in fields:
        unanswered = item.action in {"queue", "review"} and not (item.value or "").strip()
        if is_resume_field(item):
            continue
        if unanswered and not item.required:
            item.action = "skip"
            item.source = "optional"
            if item.label:
                dropped.add(item.label.strip())
            if item.question:
                dropped.add(item.question.strip())
    return [item for item in unknown if item.strip() not in dropped]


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


def _remember_unknown(unknown: list[str], question: str, kind: str = "") -> None:
    if not question or not question.strip() or is_option_only(question):
        return
    if kind not in {"checkbox", "radio", "choice"} and _is_consent(question):
        return
    unknown.append(question)


def _plain_amount(answer: str) -> float | None:
    found = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?|days?|months?)?", answer.strip(), re.IGNORECASE)
    if found is None:
        return None
    return float(found.group(1))


def _span(option: str) -> tuple[float, float] | None:
    raw = option.casefold().replace("years", " ").replace("year", " ").replace("yrs", " ").replace("yr", " ")
    raw = raw.replace("months", " ").replace("month", " ").replace("days", " ").replace("day", " ")
    below = re.search(r"below\s*(\d+(?:\.\d+)?)", raw)
    if below:
        return (0.0, float(below.group(1)) - 0.01)
    exclusive = re.search(r"<\s*(\d+(?:\.\d+)?)", raw)
    if exclusive and not re.search(r"\d\s*(?:to|-)\s*\d", raw):
        return (0.0, float(exclusive.group(1)) - 0.01)
    pair = re.search(r"(\d+(?:\.\d+)?)\s*(?:to|-)\s*(\d+(?:\.\d+)?)", raw)
    if pair:
        low, high = float(pair.group(1)), float(pair.group(2))
        return (min(low, high), max(low, high))
    opened = re.search(r"(\d+(?:\.\d+)?)\s*\+", raw)
    if opened:
        return (float(opened.group(1)), 100000.0)
    point = re.search(r"(\d+(?:\.\d+)?)", raw)
    if point and re.search(r"\d", option):
        value = float(point.group(1))
        return (value, value)
    return None


def _bucket(amount: float, options: list[str]) -> str | None:
    hits: list[tuple[int, float, str]] = []
    for option in options:
        span = _span(option)
        if span is None or not (span[0] <= amount <= span[1]):
            continue
        starts = 0 if span[0] == amount else 1
        hits.append((starts, span[1] - span[0], option))
    if not hits:
        return None
    hits.sort()
    return hits[0][2]


def _leading_word(text: str) -> str:
    parts = text.casefold().strip().split()
    return parts[0].strip(".,;:!?") if parts else ""


def _yes_no_option(answer: str, options: list[str]) -> str | None:
    folded = answer.strip().casefold()
    if folded.startswith("yes"):
        target = "yes"
    elif folded.startswith("no"):
        target = "no"
    else:
        return None
    exact = [option for option in options if option.casefold().strip(" .") == target]
    if exact:
        return exact[0]
    # "Yes" must select "Yes, I intend to work remotely." when that is the only Yes option.
    leading = [option for option in options if _leading_word(option) == target]
    if len(leading) == 1:
        return leading[0]
    return None


def _range_options(options: list[str]) -> bool:
    return any(
        _span(option) is not None and re.search(r"(?i)(yr|year|day|month|\bto\b|below|\+|<)", option)
        for option in options
    )


def match_option(answer: str, options: list[str]) -> str | None:
    """Pick an option, or None when the match would be a guess."""
    if not answer or not options:
        return None
    amount = _plain_amount(answer)
    if amount is not None and _range_options(options):
        return _bucket(amount, options)
    if answer.strip().casefold().startswith(("yes", "no")):
        picked = _yes_no_option(answer, options)
        if picked:
            return picked
    picked = _option_match(answer, options)
    if picked and _norm_option(picked) == _norm_option(answer):
        return picked
    country = _country(answer)
    if country and _norm_option(country) != _norm_option(answer):
        country_hit = _option_match(country, options)
        if country_hit and _norm_option(country_hit) == _norm_option(country) and picked is None:
            # "Pune" or "Pune, India" against a country dropdown. A city that is
            # itself one of the options still wins above, via the exact match.
            return country_hit
    return picked


def decline_option(options: list[str]) -> str | None:
    for option in options:
        if _DECLINE_OPTION.search(option):
            return option
    return None


def resolve_answer(
    label: str,
    profile: Profile,
    standing: StandingAnswers | None,
    answers: list[AnswerEntry],
    company: str | None = None,
) -> tuple[str, str] | None:
    """The same answer the DOM mapper and the Greenhouse question API both use."""
    employer = past_employer_answer(profile, label)
    if employer:
        return employer, "profile"
    direct = answer_for_label(standing, label, profile)
    if direct:
        return direct, "profile" if standing is None else "standing"
    key = _profile_key(label)
    if key and key not in {"resume", "cover"}:
        value = _profile_value(profile, key, "")
        if value:
            return value, "profile"
    found = match_question(label, answers, company=company)
    if found is not None and found.answer.strip():
        return found.answer, "answer_bank"
    return None


def _choice_action(kind: str) -> str:
    if (kind or "").casefold() in {"checkbox", "radio", "choice"}:
        return "check"
    return "select"


def _annotate_choice(plan: FieldPlan, control: Control) -> FieldPlan:
    if control.options:
        plan.options = list(control.options)
    if control.option_selectors:
        plan.option_selectors = dict(control.option_selectors)
    plan.multi = control.multi
    return plan


def _map_choice(
    control: Control,
    profile: Profile,
    answers: list[AnswerEntry],
    standing: StandingAnswers | None,
    fields: list[FieldPlan],
    unknown: list[str],
    company: str | None = None,
) -> None:
    from jobpilot.apply.questions import encode_choices, match_many

    question = control.label.strip()
    if not question or is_option_only(question):
        fields.append(FieldPlan(control.selector, question, control.kind, "skip", None, "option"))
        return
    if _is_consent(question):
        if control.required:
            fields.append(
                _annotate_choice(
                    FieldPlan(
                        control.selector, question, control.kind, "check", "Yes", "consent", question, required=True
                    ),
                    control,
                )
            )
        else:
            fields.append(
                _annotate_choice(
                    FieldPlan(control.selector, question, control.kind, "consent", None, "human", question),
                    control,
                )
            )
        return
    resolved = resolve_answer(question, profile, standing, answers, company)
    saved = resolved[0] if resolved else ""
    source = resolved[1] if resolved else "standing"
    if control.multi and control.options:
        picked = match_many(saved, control.options) if saved else []
        if not picked:
            found = match_question(question, answers, company=company)
            if found is not None and found.answer.strip():
                picked = match_many(found.answer, control.options)
                if picked:
                    source = "answer_bank"
        if picked:
            fields.append(
                _annotate_choice(
                    FieldPlan(
                        control.selector,
                        question,
                        control.kind,
                        "check",
                        encode_choices(picked),
                        source,
                        question,
                    ),
                    control,
                )
            )
            return
        _remember_unknown(unknown, question, control.kind)
        fields.append(
            _annotate_choice(
                FieldPlan(control.selector, question, control.kind, "review", None, "needs you", question),
                control,
            )
        )
        return
    option: str | None = None
    if control.options and _DEMO_LABEL.search(question):
        specific = saved if saved and "prefer not" not in saved.casefold() else ""
        option = match_option(specific, control.options) if specific else None
        if option is None:
            option = decline_option(control.options)
            source = "standing"
    elif control.options and saved:
        option = match_option(saved, control.options)
    if control.options and option is None:
        found = match_question(question, answers, company=company)
        if found is not None and found.answer.strip():
            bank_option = match_option(found.answer, control.options)
            if bank_option:
                option = bank_option
                source = "answer_bank"
    if option:
        selector = control.option_selectors.get(option, control.selector)
        fields.append(
            _annotate_choice(
                FieldPlan(selector, question, control.kind, _choice_action(control.kind), option, source, question),
                control,
            )
        )
        return
    if saved and control.kind in {"checkbox", "radio"} and saved.casefold().startswith("yes"):
        fields.append(
            _annotate_choice(
                FieldPlan(control.selector, question, control.kind, "check", "Yes", source, question),
                control,
            )
        )
        return
    elif saved and control.kind in {"checkbox", "radio"} and saved.casefold().startswith("no"):
        fields.append(
            _annotate_choice(
                FieldPlan(control.selector, question, control.kind, "skip", "No", source, question),
                control,
            )
        )
        return
    if control.options or not saved:
        _remember_unknown(unknown, question, control.kind)
        fields.append(
            _annotate_choice(
                FieldPlan(control.selector, question, control.kind, "review", None, "needs you", question),
                control,
            )
        )
        return
    fields.append(
        _annotate_choice(
            FieldPlan(control.selector, question, control.kind, "fill", saved, source, question),
            control,
        )
    )


def _copy_control_options(fields: list[FieldPlan], controls: list[Control]) -> None:
    """Copy choice options onto a plan row. The first control with that label wins."""
    by_label: dict[str, Control] = {}
    for control in controls:
        label = (control.label or "").strip()
        if label and control.options and label not in by_label:
            by_label[label] = control
    for item in fields:
        if item.options:
            continue
        control = by_label.get((item.label or "").strip())
        if control is None:
            continue
        item.options = list(control.options)
        if control.option_selectors and not item.option_selectors:
            item.option_selectors = dict(control.option_selectors)
        if control.multi:
            item.multi = True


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
    company: str | None = None,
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
        if not control.label.strip() and not (control.kind == "file" and len(file_controls) == 1):
            fields.append(FieldPlan(control.selector, "", control.kind, "skip", None, "blank"))
            continue
        if control.kind in {"checkbox", "radio", "choice"}:
            _map_choice(control, profile, answers, standing, fields, unknown, company)
            continue
        if control.kind == "select" and _is_consent(control.label):
            picked = consent_choice(control.label, control.options)
            question = control.label.strip()
            if picked:
                fields.append(
                    FieldPlan(
                        control.selector,
                        control.label,
                        control.kind,
                        "select",
                        picked,
                        "consent",
                        question,
                        required=control.required,
                        options=list(control.options),
                    )
                )
            else:
                _remember_unknown(unknown, question, control.kind)
                fields.append(
                    FieldPlan(
                        control.selector,
                        control.label,
                        control.kind,
                        "review",
                        None,
                        "needs you",
                        question,
                        required=control.required,
                        options=list(control.options),
                    )
                )
            continue
        if is_sensitive_label(control.label):
            saved = answer_for_label(standing, control.label, profile)
            bank = match_question(control.label.strip() or control.selector, answers, company=company)
            source = "standing"
            if not saved and bank is not None:
                saved = bank.answer
                source = "answer_bank"
            question = control.label.strip() or control.selector
            if control.kind == "select" and _DEMO_LABEL.search(question):
                specific = saved if saved and "prefer not" not in saved.casefold() else ""
                picked = match_option(specific, control.options) if specific else None
                if picked is None:
                    picked = decline_option(control.options)
                if picked:
                    fields.append(
                        FieldPlan(control.selector, control.label, control.kind, "select", picked, "standing", question)
                    )
                    continue
            if saved:
                action = "select" if control.kind == "select" else "fill"
                option = match_option(saved, control.options) if control.kind == "select" else saved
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
        resume_file = control.kind == "file" and (
            key == "resume"
            or "resume" in (control.selector or "").casefold()
            or (control.label or "").casefold() in {"resume", "resume/cv", "cv"}
            or (len(file_controls) == 1 and "cover" not in (control.selector or "").casefold())
        )
        if resume_file:
            fields.append(
                FieldPlan(
                    control.selector,
                    control.label or "Resume/CV",
                    "file",
                    "upload",
                    resume_path,
                    "profile",
                    required=True if ats == "greenhouse" else control.required,
                )
            )
            continue
        if control.kind == "file" and "cover" in ((control.selector or "") + (control.label or "")).casefold():
            fields.append(
                FieldPlan(control.selector, control.label or "Cover Letter", "file", "skip", None, "optional")
            )
            continue
        if control.kind == "file":
            fields.append(
                FieldPlan(control.selector, control.label or "Resume/CV", "file", "upload", resume_path, "profile")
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
        found = match_question(question, answers, company=company)
        employer = past_employer_answer(profile, question)
        if employer:
            if control.options:
                option = match_option(employer, control.options)
                if option is None:
                    _remember_unknown(unknown, question, control.kind)
                    fields.append(
                        FieldPlan(control.selector, control.label, control.kind, "review", None, "needs you", question)
                    )
                else:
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
                option = match_option(direct, control.options)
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
            option = match_option(found.answer, control.options)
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
    _copy_control_options(fields, controls)
    stamp_required(fields, controls)
    if ats == "greenhouse":
        for item in fields:
            if is_resume_field(item):
                item.required = True
    from jobpilot.apply.questions import settle_conditionals

    unknown = settle_conditionals(fields, unknown)
    unknown = settle_optional(fields, unknown)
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
