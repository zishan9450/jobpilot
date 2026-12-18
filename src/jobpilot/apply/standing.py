"""Standing application answers. Sensitive values stay out of logs and the model prompt."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from jobpilot.profile import Profile

_EXPECTED = re.compile(r"(?i)\b(expected|desired|target)\b")
_CTC = re.compile(r"(?i)\b(ctc|salary|compensation|\bpay\b|package)\b")
_NOTICE = re.compile(r"(?i)\bnotice\b")
_SPONSOR = re.compile(r"(?i)\bsponsor")
_AUTH = re.compile(r"(?i)(authori[sz]|work permit|eligible to work|right to work|\bvisa\b)")
_INDIA = re.compile(r"(?i)\bindia\b")
_RELOCATE = re.compile(r"(?i)\brelocat")
_PRONOUN = re.compile(r"(?i)\bpronoun")
_DEMO = re.compile(r"(?i)\b(gender|race|ethnic|veteran|disability|self-identify|demographic)\b")
_YEARS = re.compile(r"(?i)(years? of experience|experience in years|years of relevant|total years)")
_TWITTER = re.compile(r"(?i)\b(twitter|x\.com)\b|twitter\s*/\s*x|\bx\s*/\s*twitter")
_BASED = re.compile(r"(?i)\bbased out of\s+([A-Za-z][A-Za-z .'-]{1,40})")
_OVER18 = re.compile(r"(?i)(over the age of 18|at least 18|18 years of age|18 or older|\bover 18\b)")
_RELOCATE_TO = re.compile(
    r"(?i)(?:relocate to|relocation to|willing to relocate to|open to relocation to)\s+([A-Za-z][A-Za-z .'-]{1,40})"
)
_SENSITIVE = re.compile(
    r"(?i)(salary|ctc|\bpay\b|compensation|package|notice|"
    r"authori[sz]|sponsorship|\bvisa\b|work permit|"
    r"gender|race|ethnic|veteran|disability|pronoun|self-identify|demographic)"
)
_LINKEDIN = re.compile(r"(?i)\blinkedin\b")
_NATIONALITY = re.compile(r"(?i)\bnationalit")
_SUMMARY = re.compile(
    r"(?i)\b(experience summary|about yourself|professional summary|"
    r"tell us about your experience|brief summary of your experience)\b"
)
_CITY_Q = re.compile(r"(?i)\b(city|town)\b")
_STATE_Q = re.compile(r"(?i)\b(state|province)\b")
_POSTCODE = re.compile(r"(?i)\b(post\s*code|postal code|zip code|zipcode|pin code|pincode)\b")
_COUNTRY_Q = re.compile(r"(?i)\b(country of residence|which country|country)\b")
_GITHUB = re.compile(r"(?i)\b(github|git hub)\b")
_PORTFOLIO = re.compile(r"(?i)\b(portfolio|personal site|website)\b")
_NAUKRI = re.compile(r"(?i)\bnaukri\b")
_OTHER_URL = re.compile(r"(?i)\bother\s+url\b|\bother website\b")
_COMPANY = re.compile(
    r"(?i)(current company|current employer|most recently worked|recently worked at|"
    r"current or previous employer|where have you most recently worked)"
)
_TITLE = re.compile(r"(?i)(current title|current or previous job title|job title)")
_OFFICE = re.compile(
    r"(?i)(office attendance|in-person|in person|anchor day|"
    r"work(?:ing)? from (?:the |our |one of our )?offices?|able to work from)"
)


@dataclass
class StandingAnswers:
    links: dict[str, str] = field(default_factory=dict)
    notice_period: str = ""
    relocate: dict[str, bool] = field(default_factory=dict)
    pronouns: str = ""
    years_experience: str = ""
    current_company: str = ""
    current_title: str = ""
    work_from_office_ok: str = ""
    current_ctc: str = ""
    expected_ctc: str = ""
    ctc_currency: str = "INR"
    india_authorized: str = ""
    other_authorization: str = ""
    sponsorship: str = ""
    demographic: dict[str, str] = field(default_factory=dict)
    nationality: str = ""
    authorized_countries: str = ""
    experience_summary: str = ""
    no_linkedin: bool = False
    city: str = ""
    state: str = ""
    postcode: str = ""
    country: str = ""
    extra_answers: dict[str, str] = field(default_factory=dict)

    def sensitive_payload(self) -> dict[str, object]:
        return {
            "current_ctc": self.current_ctc,
            "expected_ctc": self.expected_ctc,
            "ctc_currency": self.ctc_currency,
            "india_authorized": self.india_authorized,
            "other_authorization": self.other_authorization,
            "sponsorship": self.sponsorship,
            "demographic": self.demographic,
        }

    @classmethod
    def from_parts(
        cls,
        *,
        links: dict[str, str] | None,
        notice_period: str,
        relocate: dict[str, bool] | None,
        pronouns: str,
        years_experience: str,
        sensitive: dict[str, object] | None,
        current_company: str = "",
        current_title: str = "",
        work_from_office_ok: str = "",
    ) -> StandingAnswers:
        raw = sensitive or {}
        demographic = raw.get("demographic") if isinstance(raw.get("demographic"), dict) else {}
        cities = relocate or {}
        return cls(
            links={str(key).casefold(): str(value) for key, value in (links or {}).items() if str(value).strip()},
            notice_period=notice_period or "",
            relocate={str(key): bool(value) for key, value in cities.items()},
            pronouns=pronouns or "",
            years_experience=str(years_experience or ""),
            current_company=current_company or "",
            current_title=current_title or "",
            work_from_office_ok=work_from_office_ok or "",
            current_ctc=str(raw.get("current_ctc") or ""),
            expected_ctc=str(raw.get("expected_ctc") or ""),
            ctc_currency=str(raw.get("ctc_currency") or "INR"),
            india_authorized=str(raw.get("india_authorized") or ""),
            other_authorization=str(raw.get("other_authorization") or ""),
            sponsorship=str(raw.get("sponsorship") or ""),
            demographic={str(key): str(value) for key, value in demographic.items()},
        )


def sensitive_json(payload: dict[str, object]) -> str:
    return json.dumps(payload, sort_keys=True)


def parse_sensitive(text: str) -> dict[str, object]:
    loaded = json.loads(text)
    if not isinstance(loaded, dict):
        return {}
    return loaded


def is_sensitive_label(label: str) -> bool:
    return _SENSITIVE.search(label or "") is not None


def latest_role(profile: Profile | None) -> tuple[str, str]:
    """Company and title of the current role, or the last one listed."""
    if profile is None or not profile.experience:
        return "", ""
    current = [
        role
        for role in profile.experience
        if (role.end or "").strip().casefold() in {"", "present", "current", "now"}
    ]
    role = current[-1] if current else profile.experience[-1]
    return role.company, role.title


def answer_for_label(
    standing: StandingAnswers | None,
    label: str,
    profile: Profile | None = None,
) -> str | None:
    """Return a saved answer for this field, or None when the person has not set one."""
    if not label:
        return None
    company, title = latest_role(profile)
    if standing is not None:
        company = standing.current_company.strip() or company
        title = standing.current_title.strip() or title
    if _COMPANY.search(label):
        return _blank(company)
    if _TITLE.search(label):
        return _blank(title)
    based = _based_out(profile, label)
    if based:
        return based
    if _OVER18.search(label):
        return "Yes"
    if standing is None:
        return None
    if _NAUKRI.search(label) and re.search(r"(?i)\b(url|link|profile)\b", label):
        return _link(standing, profile, "naukri")
    if _OTHER_URL.search(label):
        return _link(standing, profile, "other", "portfolio", "website")
    if _TWITTER.search(label):
        return _link(standing, profile, "twitter", "x")
    if _LINKEDIN.search(label):
        if standing.no_linkedin:
            return "I don't use LinkedIn"
        return _link(standing, profile, "linkedin")
    if _GITHUB.search(label):
        return _link(standing, profile, "github")
    if _PORTFOLIO.search(label):
        return _link(standing, profile, "portfolio", "website", "other")
    if _OFFICE.search(label):
        return _yes_no(standing.work_from_office_ok)
    if _NOTICE.search(label):
        return _blank(standing.notice_period)
    if _YEARS.search(label):
        return _blank(standing.years_experience)
    if _PRONOUN.search(label):
        return _blank(standing.pronouns)
    if _RELOCATE.search(label):
        return _relocate(standing, label)
    if _SPONSOR.search(label):
        return _yes_no(standing.sponsorship)
    if _AUTH.search(label):
        if _INDIA.search(label):
            return _yes_no(standing.india_authorized)
        return _blank(standing.other_authorization) or _yes_no(standing.india_authorized)
    if _DEMO.search(label):
        return _demographic(standing, label)
    if _CTC.search(label):
        amount = standing.expected_ctc if _EXPECTED.search(label) else standing.current_ctc
        amount = amount.strip()
        if not amount:
            return None
        return f"{amount} {standing.ctc_currency}".strip()
    extra = _extra_answer(standing, label)
    if extra:
        return extra
    if _NATIONALITY.search(label):
        return _blank(standing.nationality)
    if _SUMMARY.search(label):
        return _blank(standing.experience_summary)
    if _POSTCODE.search(label):
        return _blank(standing.postcode)
    if _CITY_Q.search(label) and "location" not in label.casefold():
        return _blank(standing.city)
    if _STATE_Q.search(label):
        return _blank(standing.state)
    if _COUNTRY_Q.search(label) and "authorization" not in label.casefold():
        return _blank(standing.country) or _blank(standing.authorized_countries)
    return None


def _extra_answer(standing: StandingAnswers, label: str) -> str | None:
    folded = (label or "").casefold().strip()
    if not folded or not standing.extra_answers:
        return None
    for key, value in standing.extra_answers.items():
        needle = key.casefold().strip()
        text = str(value).strip()
        if needle and text and (needle == folded or (len(needle) >= 8 and needle in folded)):
            return text
    return None


def _blank(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


def _link(standing: StandingAnswers | None, profile: Profile | None, *keys: str) -> str | None:
    for key in keys:
        if standing is not None:
            found = _blank(standing.links.get(key))
            if found:
                return found
        if profile is not None:
            found = _blank(profile.person.links.get(key))
            if found:
                return found
    return None


def _based_out(profile: Profile | None, label: str) -> str | None:
    found = _BASED.search(label or "")
    if found is None or profile is None or not profile.person.location.strip():
        return None
    city = found.group(1).strip(" ?*.✱")
    from jobpilot.score.places import location_hits

    home = profile.person.location
    if location_hits((home,), city) or location_hits((city,), home):
        return "Yes"
    return "No"


def _named_relocate_city(label: str) -> str | None:
    found = _RELOCATE_TO.search(label or "")
    if found is None:
        return None
    return found.group(1).strip(" ?*.✱") or None


def _yes_no(value: str) -> str | None:
    folded = value.strip().casefold()
    if folded in {"yes", "y", "true"}:
        return "Yes"
    if folded in {"no", "n", "false"}:
        return "No"
    return _blank(value)


def _open_to_anywhere(standing: StandingAnswers) -> bool:
    return any(ok and city.casefold() in {"yes", "y", "true"} for city, ok in standing.relocate.items())


def _willing_cities(standing: StandingAnswers) -> list[str]:
    return [city for city, ok in standing.relocate.items() if ok and city.casefold() not in {"yes", "y", "true"}]


def _city_is_willing(standing: StandingAnswers, city: str) -> bool:
    from jobpilot.score.places import location_hits

    willing = _willing_cities(standing)
    return location_hits(tuple(willing), city) or location_hits((city,), " ".join(willing))


def _relocate(standing: StandingAnswers, label: str) -> str | None:
    if not standing.relocate:
        return None
    named = _named_relocate_city(label)
    if named:
        if _open_to_anywhere(standing) or _city_is_willing(standing, named):
            return "Yes"
        return "No"
    folded = label.casefold()
    for city, willing in standing.relocate.items():
        if city.casefold() in {"yes", "y", "true"}:
            continue
        if city.casefold() in folded:
            return "Yes" if willing else "No"
    willing = _willing_cities(standing)
    if willing:
        return "Yes, " + ", ".join(willing)
    if _open_to_anywhere(standing):
        return "Yes, open to relocation"
    return "No"


def _demographic(standing: StandingAnswers, label: str) -> str | None:
    decline = standing.demographic.get("decline", "").strip().casefold()
    if decline in {"yes", "true", "prefer not to say", "decline"}:
        return "Prefer not to say"
    folded = label.casefold()
    for key, value in standing.demographic.items():
        if key == "decline":
            continue
        if key.casefold() in folded and value.strip():
            return value.strip()
    shared = standing.demographic.get("default", "").strip()
    return shared or None
