"""No-fabrication check.

Companies, dates, metrics, titles, and named projects in free text have to be
grounded in the locked profile. The resume body is assembled from that profile
verbatim; this module is what rejects a draft that invents the rest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from jobpilot.profile import Profile

_GROWTH = ("doubled", "tripled", "quadrupled", "halved")
_SENIORITY = ("senior", "staff", "principal", "lead", "director", "head", "vp", "chief", "junior")
_WORD_NUMBERS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
}
_UNITS = (
    "%|percent|x|hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|weeks?|months?|"
    "years?|yrs?|tb|gb|mb|pb|lakh|lakhs|crore|crores|million|billion|k"
)
_NUMBER_RE = re.compile(
    rf"(?i)(?:[$₹€£]\s*)?(?P<num>\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?)\s*(?P<unit>{_UNITS})?"
)
_WORD_METRIC_RE = re.compile(
    rf"(?i)\b(?P<word>{'|'.join(_WORD_NUMBERS)})\s+(?P<unit>{_UNITS})\b"
)
_DATE_RE = re.compile(r"\b((?:19|20)\d{2})(?:-(0[1-9]|1[0-2]))?\b")
_ORG_RE = r"([A-Z][A-Za-z0-9&.'’+-]*(?:\s+[A-Z][A-Za-z0-9&.'’+-]*){0,4})"
_EMPLOYMENT_RE = re.compile(
    rf"(?i:\b(?:worked|working|employed|joined|joining|tenure|employee)\b)"
    rf"(?:\s+\w+){{0,4}}\s+(?i:\b(?:at|with|for)\s+){_ORG_RE}"
)
_AT_RE = re.compile(rf"(?i:\bat\s+){_ORG_RE}")
_JOINED_RE = re.compile(rf"(?i:\b(?:joined|joining)\s+){_ORG_RE}")
_QUOTED_RE = re.compile(r"[\"“]([^\"”]{3,80})[\"”]")
_PROJECT_CALLED_RE = re.compile(
    r"(?i)\bproject(?:\s+called)?\s+[\"“]?([A-Z][^\"\n.]{2,60})"
)
_BUILT_RE = re.compile(
    r"\b(?:built|created|launched|designed|shipped)\s+(?:the\s+|a\s+|an\s+)?"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})"
)
_APPLYING_RE = re.compile(
    r"(?i)\b(apply|applying|application|opening|role|position|opportunity)\b"
)


@dataclass(frozen=True)
class Violation:
    kind: str
    text: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "text": self.text, "detail": self.detail}


@dataclass(frozen=True)
class FactLedger:
    companies: tuple[str, ...]
    titles: tuple[str, ...]
    projects: tuple[str, ...]
    schools: tuple[str, ...]
    degrees: tuple[str, ...]
    skills: tuple[str, ...]
    locations: tuple[str, ...]
    dates: frozenset[str]
    years: frozenset[int]
    numbers: frozenset[float]
    allows_present: bool
    phrases: tuple[str, ...]

    def allows_number(self, value: float) -> bool:
        for known in self.numbers:
            if abs(known - value) < 1e-6:
                return True
        return False


@dataclass(frozen=True)
class ProseContext:
    """Mentions that are about the posting, not the candidate's history."""

    company: str = ""
    title: str = ""


def _date_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in _DATE_RE.finditer(text)]


def _inside(spans: list[tuple[int, int]], index: int) -> bool:
    return any(start <= index < end for start, end in spans)


def _add_numbers(bucket: set[float], text: str) -> None:
    spans = _date_spans(text)
    for match in _NUMBER_RE.finditer(text):
        if _inside(spans, match.start()):
            continue
        raw = match.group("num").replace(",", "")
        if raw.isdigit() and len(raw) == 4 and raw.startswith(("19", "20")) and not match.group("unit"):
            continue
        bucket.add(float(raw))


def ledger_from_profile(profile: Profile) -> FactLedger:
    numbers: set[float] = set()
    dates: set[str] = set()
    years: set[int] = set()
    phrases: list[str] = [profile.person.name, profile.headline, profile.person.location, profile.person.email]
    allows_present = False

    def take_date(value: str) -> None:
        nonlocal allows_present
        if not value:
            return
        if value.casefold() == "present":
            allows_present = True
            return
        dates.add(value)
        year_match = re.match(r"((?:19|20)\d{2})", value)
        if year_match:
            years.add(int(year_match.group(1)))

    for role in profile.experience:
        phrases.extend([role.company, role.title, role.location, role.start, role.end])
        take_date(role.start)
        take_date(role.end)
        for bullet in role.bullets:
            phrases.append(bullet.text)
            _add_numbers(numbers, bullet.text)
            for metric in bullet.metrics:
                numbers.add(float(metric.value))
    for project in profile.projects:
        phrases.extend([project.name, project.description])
        _add_numbers(numbers, project.description)
        for bullet in project.bullets:
            phrases.append(bullet.text)
            _add_numbers(numbers, bullet.text)
            for metric in bullet.metrics:
                numbers.add(float(metric.value))
    for school in profile.education:
        phrases.extend([school.school, school.degree, school.end])
        take_date(school.end)
    for skill in profile.skills:
        phrases.append(skill)
        _add_numbers(numbers, skill)

    return FactLedger(
        companies=tuple(role.company for role in profile.experience if role.company),
        titles=tuple(role.title for role in profile.experience if role.title),
        projects=tuple(project.name for project in profile.projects if project.name),
        schools=tuple(item.school for item in profile.education if item.school),
        degrees=tuple(item.degree for item in profile.education if item.degree),
        skills=profile.skills,
        locations=tuple(
            dict.fromkeys(
                [profile.person.location, *[role.location for role in profile.experience]]
            )
        ),
        dates=frozenset(dates),
        years=frozenset(years),
        numbers=frozenset(numbers),
        allows_present=allows_present,
        phrases=tuple(phrase for phrase in phrases if phrase),
    )


def _close(candidate: str, allowed: tuple[str, ...] | list[str], threshold: float = 90) -> bool:
    folded = candidate.casefold().strip(" .,-")
    if not folded:
        return False
    for item in allowed:
        target = item.casefold().strip()
        if not target:
            continue
        if folded == target or folded in target or target in folded:
            return True
        if fuzz.token_set_ratio(folded, target) >= threshold:
            return True
    return False


def _allowed_phrase(phrase: str, ledger: FactLedger, context: ProseContext) -> bool:
    allowed = [
        *ledger.companies,
        *ledger.titles,
        *ledger.projects,
        *ledger.schools,
        *ledger.degrees,
        *ledger.skills,
        *ledger.locations,
        *ledger.phrases,
        context.company,
        context.title,
    ]
    return _close(phrase, allowed, threshold=88)


def _company_violation(
    org: str,
    *,
    employment: bool,
    applying: bool,
    ledger: FactLedger,
    context: ProseContext,
) -> Violation | None:
    if _close(org, [*ledger.skills, *ledger.titles, *ledger.locations]):
        return None
    if _close(org, ledger.companies):
        return None
    if employment:
        return Violation("company", org, "employer is not in the locked profile")
    if context.company and _close(org, [context.company]):
        return None
    if applying and context.company and _close(org, [context.company]):
        return None
    return Violation("company", org, "organization is not in the locked profile")


def validate_prose(text: str, profile: Profile, context: ProseContext | None = None) -> list[Violation]:
    ledger = ledger_from_profile(profile)
    ctx = context or ProseContext()
    violations: list[Violation] = []
    folded_profile = "\n".join(ledger.phrases).casefold()

    for word in _GROWTH:
        if re.search(rf"\b{word}\b", text, re.I) and word not in folded_profile:
            violations.append(Violation("metric", word, "growth wording is not in the locked profile"))

    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        checked = sentence
        if ctx.title and re.search(r"(?i)\b(apply|applying|application)\b", sentence):
            checked = re.sub(re.escape(ctx.title), " ", sentence, flags=re.I)
        for title in ledger.titles:
            pattern = rf"(?i)\b(?:{'|'.join(_SENIORITY)})\s+{re.escape(title)}\b"
            if re.search(pattern, checked) and not any(re.search(pattern, known) for known in ledger.titles):
                violations.append(
                    Violation("title", title, "title adds a seniority the profile does not use")
                )
            level = rf"(?i)\b{re.escape(title)}\s+(?:II|III|IV|V|\d)\b"
            if re.search(level, checked) and not any(re.search(level, known) for known in ledger.titles):
                violations.append(Violation("title", title, "title adds a level the profile does not use"))

    for match in _DATE_RE.finditer(text):
        year = int(match.group(1))
        month = match.group(2)
        shown = match.group(0)
        if month:
            if f"{year:04d}-{month}" not in ledger.dates:
                violations.append(Violation("date", shown, "month is not a start or end date in the profile"))
        elif year not in ledger.years:
            violations.append(Violation("date", shown, "year is not in the profile"))

    if re.search(r"(?i)\bpresent\b", text) and not ledger.allows_present:
        violations.append(Violation("date", "present", "profile has no current role"))

    seen_numbers: set[str] = set()
    spans = _date_spans(text)
    for match in _NUMBER_RE.finditer(text):
        if _inside(spans, match.start()):
            continue
        raw = match.group("num")
        unit = match.group("unit") or ""
        if raw.isdigit() and len(raw) == 4 and raw.startswith(("19", "20")) and not unit:
            continue
        value = float(raw.replace(",", ""))
        shown = match.group(0).strip()
        if shown in seen_numbers:
            continue
        seen_numbers.add(shown)
        if not ledger.allows_number(value):
            violations.append(Violation("metric", shown, "number is not in the locked profile"))

    for match in _WORD_METRIC_RE.finditer(text):
        value = _WORD_NUMBERS[match.group("word").casefold()]
        if not ledger.allows_number(float(value)):
            violations.append(
                Violation("metric", match.group(0), "written-out metric is not in the locked profile")
            )

    for pattern in (_EMPLOYMENT_RE, _JOINED_RE):
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 40) : match.start()]
            org = match.group(1).strip(" .,-")
            found = _company_violation(
                org,
                employment=True,
                applying=_APPLYING_RE.search(window) is not None,
                ledger=ledger,
                context=ctx,
            )
            if found:
                violations.append(found)

    for match in _AT_RE.finditer(text):
        window = text[max(0, match.start() - 48) : match.start()]
        if re.search(r"(?i)\b(?:worked|working|employed|joined|joining|tenure|employee)\b", window):
            continue
        org = match.group(1).strip(" .,-")
        found = _company_violation(
            org,
            employment=False,
            applying=_APPLYING_RE.search(window) is not None,
            ledger=ledger,
            context=ctx,
        )
        if found:
            violations.append(found)

    for match in _QUOTED_RE.finditer(text):
        phrase = match.group(1).strip()
        if not _allowed_phrase(phrase, ledger, ctx):
            violations.append(Violation("project", phrase, "quoted claim is not in the locked profile"))

    for pattern, kind in ((_PROJECT_CALLED_RE, "project"), (_BUILT_RE, "project")):
        for match in pattern.finditer(text):
            phrase = match.group(1).strip(" .,-\"“”")
            if _allowed_phrase(phrase, ledger, ctx):
                continue
            violations.append(Violation(kind, phrase, "named project is not in the locked profile"))

    return _dedupe(violations)


def _dedupe(violations: list[Violation]) -> list[Violation]:
    seen: set[tuple[str, str]] = set()
    unique: list[Violation] = []
    for item in violations:
        key = (item.kind, item.text.casefold())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def audit_resume(
    markdown: str,
    profile: Profile,
    context: ProseContext | None = None,
) -> list[Violation]:
    """Structural lock: sections other than the summary are copied from the profile."""
    violations: list[Violation] = []
    sections = _sections(markdown)
    summary = sections.get("summary", "")
    summary_hits = validate_prose(summary, profile, context)
    violations.extend(summary_hits)

    known_bullets = {bullet.text for bullet in profile.all_bullets()}
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            bullet = stripped[2:].strip()
            if bullet not in known_bullets:
                violations.append(Violation("metric", bullet, "bullet is not copied from the locked profile"))

    skill_body = sections.get("skills", "")
    if skill_body:
        for skill in unknown_resume_skills(skill_body, profile.skills):
            violations.append(Violation("title", skill, "skill is not in the locked profile"))

    for project in profile.projects:
        header = f"### {project.name}"
        if header in markdown and project.description and project.description not in markdown:
            violations.append(
                Violation("project", project.name, "project description is not the locked text")
            )

    roles = {(role.title, role.company, role.start, role.end.casefold()) for role in profile.experience}
    for match in re.finditer(r"(?m)^### (.+) — (.+)$", markdown):
        title, company = match.group(1).strip(), match.group(2).strip()
        following = markdown[match.end() : match.end() + 80]
        date_match = re.search(r"(\d{4}-\d{2})\s+[–-]\s+(present|\d{4}-\d{2})", following)
        if date_match:
            key = (title, company, date_match.group(1), date_match.group(2).casefold())
            if key not in roles:
                violations.append(
                    Violation("company", f"{title} — {company}", "role header does not match the profile")
                )
        elif not any(role.title == title and role.company == company for role in profile.experience):
            if not any(project.name == title for project in profile.projects):
                if not any(school.degree == title and school.school == company for school in profile.education):
                    violations.append(
                        Violation("company", f"{title} — {company}", "header is not a profile role, project, or school")
                    )
    return _dedupe(violations)


_SKILL_TOKEN_CHAR = re.compile(r"[A-Za-z0-9+#./_-]")
_SKILL_SEPARATORS = frozenset(" \t\r\n,;•·")


def _normalize_skill(value: str) -> str:
    return " ".join(value.split())


def _skill_pattern(skill: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in _normalize_skill(skill).split(" ") if part]
    return re.compile(r"\s+".join(parts), re.IGNORECASE)


def _token_continues(text: str, index: int) -> bool:
    return 0 <= index < len(text) and _SKILL_TOKEN_CHAR.match(text[index]) is not None


def unknown_resume_skills(skill_body: str, known_skills: tuple[str, ...] | list[str]) -> list[str]:
    """Skills listed on a resume that are not in the locked profile.

    The assembled skills line is joined with commas, so a skill that itself
    contains a comma, parenthesis, or slash has to be matched as a whole
    instead of being split on every comma.
    """
    known = [_normalize_skill(skill) for skill in known_skills if _normalize_skill(skill)]
    known.sort(key=len, reverse=True)
    patterns = [(skill, _skill_pattern(skill)) for skill in known]
    unknown: list[str] = []
    index = 0
    text = skill_body or ""
    while index < len(text):
        while index < len(text) and text[index] in _SKILL_SEPARATORS:
            index += 1
        if index >= len(text):
            break
        if text[index] in "-*":
            index += 1
            continue
        matched_end: int | None = None
        for skill, pattern in patterns:
            found = pattern.match(text, index)
            if found is None:
                continue
            end = found.end()
            starts_token = _SKILL_TOKEN_CHAR.match(skill[0]) is not None
            ends_token = _SKILL_TOKEN_CHAR.match(skill[-1]) is not None
            if starts_token and _token_continues(text, index - 1):
                continue
            if ends_token and _token_continues(text, end):
                continue
            matched_end = end
            break
        if matched_end is not None:
            index = matched_end
            continue
        end = index
        while end < len(text) and text[end] not in ",;\n":
            end += 1
        fragment = text[index:end].strip(" \t-*")
        if fragment:
            unknown.append(fragment)
        index = end if end > index else index + 1
    return unknown


def _sections(markdown: str) -> dict[str, str]:
    chunks = re.split(r"(?m)^##\s+", markdown)
    found: dict[str, str] = {}
    for chunk in chunks[1:]:
        lines = chunk.splitlines()
        if not lines:
            continue
        name = lines[0].strip().casefold()
        found[name] = "\n".join(lines[1:]).strip()
    return found
