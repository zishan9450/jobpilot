"""Title, remote-region, and seniority gates used before any model call."""

from __future__ import annotations

import re
from datetime import date

from jobpilot.profile import Profile
from jobpilot.textutil import tokens

_GENERIC = frozenset(
    {
        "engineer",
        "engineering",
        "senior",
        "sr",
        "staff",
        "principal",
        "junior",
        "associate",
        "ii",
        "iii",
        "iv",
        "sde",
        "swe",
        "software",
    }
)
_SENIOR_TITLE = re.compile(
    r"(?i)\b(staff|principal|distinguished|director|vice president|\bvp\b|head of|senior|\bsr\b)\b"
)
_BLOCKED_REGION = re.compile(
    r"(?i)\b(united states|u\.s\.a?\.?|usa|us|us only|united kingdom|uk|uk only|"
    r"europe|european|eu|eu only|canada|latam|emea|australia)\b"
)
_INDIA = re.compile(
    r"(?i)\b(india|pune|hyderabad|bengaluru|bangalore|mumbai|bombay|delhi|chennai|"
    r"noida|gurugram|gurgaon|kolkata)\b"
)


def experience_years(profile: Profile, *, today: date | None = None) -> float | None:
    """Span from the earliest start date to the latest end (present = today)."""
    today = today or date.today()
    starts: list[date] = []
    ends: list[date] = []
    for role in profile.experience:
        start = _year_month(role.start)
        if start is None:
            continue
        end = _year_month(role.end) or today
        starts.append(start)
        ends.append(end if end >= start else start)
    if not starts:
        return None
    return round((max(ends) - min(starts)).days / 365.25, 2)


def _year_month(value: str) -> date | None:
    text = (value or "").strip().casefold()
    if not text or text in {"present", "current", "now"}:
        return None
    match = re.match(r"(\d{4})(?:-(\d{1,2}))?", text)
    if not match:
        return None
    month = int(match.group(2) or 1)
    month = min(max(month, 1), 12)
    return date(int(match.group(1)), month, 1)


def too_senior(title: str, years: float | None) -> bool:
    """Staff, principal, and senior titles are a poor fit for about a year of experience."""
    if years is None or years >= 4:
        return False
    if not _SENIOR_TITLE.search(title or ""):
        return False
    if years < 3:
        return True
    # Three to four years can stretch to senior, not staff or principal.
    leadership = r"(?i)\b(staff|principal|distinguished|director|vice president|\bvp\b|head of)\b"
    return re.search(leadership, title) is not None


def remote_region_blocked(location: str, preferred: tuple[str, ...]) -> bool:
    """Remote is fine when it is global, India, APAC, or the restriction is unknown.

    US-only, EU-only, and similar restrictions are blocked when the person wants India.
    """
    if not preferred or not _INDIA.search(" ".join(preferred)):
        return False
    text = location or ""
    if _INDIA.search(text) or re.search(r"(?i)\b(apac|asia-pacific|asia pacific|worldwide|anywhere|global)\b", text):
        return False
    if _BLOCKED_REGION.search(text):
        return True
    return False


def title_fits(targets: tuple[str, ...], job_title: str) -> bool:
    """True when the posting is a target title or a close data/platform variant.

    Sharing only the word "engineer" is not enough, so Support Engineer does not
    match Data Engineer.
    """
    if not targets:
        return True
    job_tokens = set(tokens(job_title))
    folded = job_title.casefold()
    for target in targets:
        wanted = set(tokens(target))
        distinctive = wanted - _GENERIC
        if distinctive and distinctive <= job_tokens:
            return True
        if not distinctive:
            from jobpilot.score.prefilter import title_score

            if title_score((target,), job_title) >= 0.99:
                return True
            continue
        if "data" in wanted and "data" in job_tokens and any(
            word in folded for word in ("engineer", "engineering", "platform", "analytics", "sde")
        ):
            return True
        if "data" in wanted and "analytics" in job_tokens and "engineer" in folded:
            return True
    return False


def country_from_location(location: str) -> str:
    if _INDIA.search(location or ""):
        return "India"
    return ""
