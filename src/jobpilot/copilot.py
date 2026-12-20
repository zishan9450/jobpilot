"""Per-role copilot filters, screening overlays, and apply-mode rules.

The worker still scores with the locked profile. When a person has copilot rows,
only an active copilot may claim a job, and two copilots never create two
applications for the same posting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from jobpilot.apply.standing import StandingAnswers
from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.fit import title_fits
from jobpilot.score.places import job_is_remote, location_hits

MATCH_FLOORS: dict[str, tuple[str, float]] = {
    "high": ("partial", 0.55),
    "higher": ("partial", 0.65),
    "highest": ("strong", 0.75),
}
_LABEL_RANK = {"filtered": 0, "reject": 0, "weak": 1, "partial": 2, "strong": 3}

_SIMILAR: dict[str, tuple[str, ...]] = {
    "data engineer": ("analytics engineer", "etl engineer", "data platform engineer", "big data engineer"),
    "software engineer": (
        "software developer",
        "backend engineer",
        "full stack engineer",
        "full stack developer",
    ),
    "data scientist": ("machine learning engineer", "ml engineer", "applied scientist"),
    "product manager": ("product owner", "technical product manager"),
    "frontend engineer": ("front end engineer", "frontend developer", "ui engineer"),
    "backend engineer": ("back end engineer", "backend developer"),
    "devops engineer": ("site reliability engineer", "platform engineer"),
    "data analyst": ("business intelligence analyst", "bi analyst"),
    "machine learning engineer": ("ml engineer", "data scientist", "applied scientist"),
}

_JOB_TYPE_INTERNSHIP = re.compile(r"(?i)\bintern(ship)?\b")
_JOB_TYPE_CONTRACT = re.compile(r"(?i)\b(contract(?:or)?|freelance|temporary|\btemp\b)\b")
_JOB_TYPE_PART = re.compile(r"(?i)\bpart[- ]?time\b")

_SENIORITY: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("director", re.compile(r"(?i)\b(director|vp|vice president|head of|chief)\b")),
    ("mid-to-senior", re.compile(r"(?i)\b(senior|sr\.?|mid[- ]?level|lead)\b")),
    ("associate", re.compile(r"(?i)\bassociate\b")),
    ("entry", re.compile(r"(?i)\b(junior|jr\.?|entry[- ]level|graduate|new grad|intern)\b")),
)
_LEVEL_ALIASES = {
    "entry": "entry",
    "entry level": "entry",
    "junior": "entry",
    "intern": "entry",
    "internship": "entry",
    "associate": "associate",
    "associate level": "associate",
    "mid": "mid-to-senior",
    "mid-level": "mid-to-senior",
    "mid-to-senior": "mid-to-senior",
    "mid-to-senior level": "mid-to-senior",
    "senior": "mid-to-senior",
    "lead": "mid-to-senior",
    "director": "director",
    "director level": "director",
    "director level and above": "director",
    "vp": "director",
    "principal": "director",
}

_ZONES: dict[str, tuple[str, ...]] = {
    "South Asia": (
        "india",
        "pune",
        "bengaluru",
        "bangalore",
        "mumbai",
        "delhi",
        "hyderabad",
        "chennai",
        "kolkata",
        "pakistan",
        "bangladesh",
        "sri lanka",
        "nepal",
    ),
    "Middle East": (
        "dubai",
        "uae",
        "united arab",
        "saudi",
        "qatar",
        "bahrain",
        "kuwait",
        "oman",
        "israel",
        "middle east",
    ),
    "Europe": (
        "london",
        "berlin",
        "paris",
        "amsterdam",
        "dublin",
        "europe",
        "germany",
        "france",
        "united kingdom",
        " uk",
        "netherlands",
    ),
    "Americas": (
        "united states",
        "usa",
        "u.s.",
        "canada",
        "new york",
        "san francisco",
        "austin",
        "seattle",
        "toronto",
        "brazil",
        "mexico",
    ),
    "East Asia": ("singapore", "japan", "tokyo", "china", "hong kong", "korea", "taiwan"),
    "Africa": ("africa", "nigeria", "kenya", "south africa", "cairo"),
    "Pacific": ("australia", "sydney", "melbourne", "new zealand", "auckland"),
}
_OPEN_REGION = ("worldwide", "anywhere", "global", "any region", "any location")
_LANG = re.compile(
    r"(?i)\b(english|german|french|spanish|hindi|portuguese|dutch|japanese|mandarin|chinese)\b"
)
_FLEXIBLE_TZ = re.compile(r"(?i)(any time ?zone|flexible hours|timezone flexible|time zone flexible)")


@dataclass(frozen=True)
class Copilot:
    id: str
    user_id: str = ""
    name: str = ""
    status: str = "draft"
    remote_enabled: bool = True
    remote_regions: tuple[str, ...] = ("Worldwide",)
    onsite_enabled: bool = True
    onsite_locations: tuple[str, ...] = ()
    job_types: tuple[str, ...] = ("fulltime",)
    search_method: str = "keywords"
    job_titles: tuple[str, ...] = ()
    job_match_enabled: bool = True
    match_level: str = "high"
    seniority_levels: tuple[str, ...] = ()
    time_zones: tuple[str, ...] = ()
    include_flexible_timezone: bool = True
    industries: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    include_keywords: tuple[str, ...] = ()
    exclude_keywords: tuple[str, ...] = ()
    exclude_companies: tuple[str, ...] = ()
    resume_path: str = ""
    resume_filename: str = ""
    cover_letter_mode: str = "tailored"
    cover_letter_path: str = ""
    screening_overrides: dict[str, Any] = field(default_factory=dict)
    apply_mode: str = "full_auto"
    writing_style: str = ""
    daily_application_cap: int = 20
    created_at: str = ""


@dataclass(frozen=True)
class FilterDecision:
    ok: bool
    reasons: tuple[str, ...] = ()


def _texts(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in raw if str(item).strip())


def _flag(raw: Any, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().casefold() in {"1", "true", "t", "yes", "y"}


def copilot_from_row(row: dict[str, Any]) -> Copilot:
    overrides = row.get("screening_overrides") or {}
    if isinstance(overrides, str):
        import json

        loaded = json.loads(overrides)
        overrides = loaded if isinstance(loaded, dict) else {}
    if not isinstance(overrides, dict):
        overrides = {}
    created = row.get("created_at")
    return Copilot(
        id=str(row.get("id") or ""),
        user_id=str(row.get("user_id") or ""),
        name=str(row.get("name") or ""),
        status=str(row.get("status") or "draft"),
        remote_enabled=_flag(row.get("remote_enabled"), True),
        remote_regions=_texts(row.get("remote_regions")) or ("Worldwide",),
        onsite_enabled=_flag(row.get("onsite_enabled"), True),
        onsite_locations=_texts(row.get("onsite_locations")),
        job_types=tuple(canonical_job_type(item) for item in _texts(row.get("job_types"))) or ("fulltime",),
        search_method=str(row.get("search_method") or "keywords"),
        job_titles=_texts(row.get("job_titles")),
        job_match_enabled=_flag(row.get("job_match_enabled"), True),
        match_level=str(row.get("match_level") or "high"),
        seniority_levels=_texts(row.get("seniority_levels")),
        time_zones=_texts(row.get("time_zones")),
        include_flexible_timezone=_flag(row.get("include_flexible_timezone"), True),
        industries=_texts(row.get("industries")),
        languages=_texts(row.get("languages")),
        include_keywords=_texts(row.get("include_keywords")),
        exclude_keywords=_texts(row.get("exclude_keywords")),
        exclude_companies=_texts(row.get("exclude_companies")),
        resume_path=str(row.get("resume_path") or ""),
        resume_filename=str(row.get("resume_filename") or ""),
        cover_letter_mode=str(row.get("cover_letter_mode") or "tailored"),
        cover_letter_path=str(row.get("cover_letter_path") or ""),
        screening_overrides=dict(overrides),
        apply_mode=str(row.get("apply_mode") or "full_auto"),
        writing_style=str(row.get("writing_style") or ""),
        daily_application_cap=int(row.get("daily_application_cap") or 20),
        created_at=created.isoformat() if hasattr(created, "isoformat") else str(created or ""),
    )


def canonical_job_type(value: str) -> str:
    text = (value or "").casefold().strip()
    if "intern" in text:
        return "internship"
    if "contract" in text or "temp" in text or "freelance" in text:
        return "contractor"
    if "part" in text:
        return "part-time"
    if "full" in text:
        return "fulltime"
    return text or "fulltime"


def job_type_of(title: str, description: str = "") -> str:
    if _JOB_TYPE_INTERNSHIP.search(title or ""):
        return "internship"
    blob = f"{title}\n{description}"
    if _JOB_TYPE_CONTRACT.search(blob):
        return "contractor"
    if _JOB_TYPE_PART.search(blob):
        return "part-time"
    return "fulltime"


def similar_titles(titles: tuple[str, ...] | list[str], *, limit: int = 5) -> tuple[str, ...]:
    """Suggestions that are not already selected."""
    owned = {item.casefold().strip() for item in titles}
    found: list[str] = []
    for title in titles:
        key = title.casefold().strip()
        for candidate in _SIMILAR.get(key, ()):
            if candidate.casefold() in owned or candidate.casefold() in {item.casefold() for item in found}:
                continue
            found.append(candidate)
            if len(found) >= limit:
                return tuple(found)
    return tuple(found)


def expand_titles(titles: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    expanded: list[str] = []
    seen: set[str] = set()
    for title in list(titles) + list(similar_titles(titles, limit=12)):
        key = title.casefold().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        expanded.append(title.strip())
    return tuple(expanded)


def match_floor(level: str) -> tuple[str, float]:
    return MATCH_FLOORS.get(level, MATCH_FLOORS["high"])


def passes_match_level(copilot: Copilot, label: str, score: float) -> bool:
    if not copilot.job_match_enabled:
        return label not in {"reject", "filtered"}
    minimum_label, minimum_score = match_floor(copilot.match_level)
    if score + 1e-9 < minimum_score:
        return False
    return _LABEL_RANK.get(label, 0) >= _LABEL_RANK.get(minimum_label, 2)


def should_auto_submit(apply_mode: str | None, preference_auto_submit: bool) -> bool:
    """A copilot mode replaces the account toggle. No copilot keeps the toggle."""
    if apply_mode is None:
        return preference_auto_submit
    return apply_mode == "full_auto"


def apply_mode_for_auto_submit(auto_submit: bool) -> str:
    """Settings Auto-submit maps onto the copilot apply mode the worker reads."""
    return "full_auto" if auto_submit else "manual_review"


def auto_submit_for_apply_modes(apply_modes: list[str] | tuple[str, ...]) -> bool:
    """Account Auto-submit is on when any attached copilot is in full auto."""
    return any(mode == "full_auto" for mode in apply_modes)


def writing_style_note(style: str) -> str:
    text = " ".join((style or "").split())
    if not text:
        return ""
    return "Writing style (tone only, never new facts): " + text[:500]


def normalized_seniority(levels: tuple[str, ...] | list[str]) -> set[str]:
    found: set[str] = set()
    for level in levels:
        key = _LEVEL_ALIASES.get(level.casefold().strip())
        if key:
            found.add(key)
    return found


def detected_seniority(title: str) -> set[str]:
    found: set[str] = set()
    for key, pattern in _SENIORITY:
        if pattern.search(title or ""):
            found.add(key)
    return found


def infer_time_zones(location: str) -> set[str]:
    folded = f" {location.casefold()} "
    found: set[str] = set()
    for zone, needles in _ZONES.items():
        if any(needle in folded for needle in needles):
            found.add(zone)
    return found


def _region_open(regions: tuple[str, ...]) -> bool:
    folded = " ".join(regions).casefold()
    return any(token in folded for token in _OPEN_REGION)


def _region_matches(regions: tuple[str, ...], location: str) -> bool:
    if not regions or _region_open(regions):
        return True
    if location_hits(regions, location):
        return True
    folded = location.casefold()
    for region in regions:
        token = region.casefold()
        if "india" in token and re.search(r"\bindia\b", folded):
            return True
        if token in {"united states", "usa", "us"} and re.search(r"\b(usa|u\.s\.|united states)\b", folded):
            return True
    return False


def _place_matches(places: tuple[str, ...], location: str) -> bool:
    if not places or _region_open(places):
        return True
    if location_hits(places, location):
        return True
    folded = location.casefold()
    for place in places:
        token = place.casefold()
        if "india" in token and re.search(r"\bindia\b", folded):
            return True
    return False


def _keyword_hit(keyword: str, blob: str) -> bool:
    needle = keyword.casefold().strip()
    if not needle:
        return False
    return needle in blob.casefold()


def _company_excluded(company: str, excluded: tuple[str, ...]) -> bool:
    folded = company.casefold().strip()
    for item in excluded:
        needle = item.casefold().strip()
        if needle and (needle == folded or needle in folded):
            return True
    return False


def job_matches_copilot(
    copilot: Copilot,
    job: JobPosting,
    *,
    favorite_ids: tuple[str, ...] = (),
    applied_ids: tuple[str, ...] = (),
) -> FilterDecision:
    """Structural filters only. Score floors are applied by passes_match_level."""
    reasons: list[str] = []
    if copilot.search_method == "favorites" and job.id not in set(favorite_ids):
        reasons.append("not a favorite")
    if copilot.search_method == "applied" and job.id not in set(applied_ids):
        reasons.append("not a previously applied role")
    if not copilot.job_titles:
        reasons.append("no job titles")
    elif not title_fits(expand_titles(copilot.job_titles), job.title):
        reasons.append("title")

    kind = job_type_of(job.title, job.description)
    allowed = {canonical_job_type(item) for item in copilot.job_types} or {"fulltime"}
    if kind not in allowed:
        reasons.append("job type")

    remote = job_is_remote(job.location, job.remote)
    hybrid = "hybrid" in (job.location or "").casefold()
    remote_ok = remote and copilot.remote_enabled and _region_matches(copilot.remote_regions, job.location)
    onsite_ok = ((not remote) or hybrid) and copilot.onsite_enabled and _place_matches(
        copilot.onsite_locations, job.location
    )
    if hybrid and copilot.remote_enabled and _region_matches(copilot.remote_regions, job.location):
        remote_ok = True
    if not remote_ok and not onsite_ok:
        reasons.append("location")

    levels = normalized_seniority(copilot.seniority_levels)
    found_levels = detected_seniority(job.title)
    if levels and found_levels and not (levels & found_levels):
        reasons.append("seniority")

    if copilot.time_zones:
        zones = infer_time_zones(job.location)
        wanted = set(copilot.time_zones)
        flexible_text = _FLEXIBLE_TZ.search(f"{job.location}\n{job.description}") is not None
        unspecified_remote = remote and not zones and copilot.include_flexible_timezone
        if not (zones & wanted or flexible_text or unspecified_remote):
            reasons.append("time zone")

    blob = f"{job.title}\n{job.company}\n{job.department}\n{job.description}"
    if copilot.industries and not any(_keyword_hit(item, blob) for item in copilot.industries):
        reasons.append("industry")
    if copilot.languages:
        wanted_langs = {item.casefold() for item in copilot.languages}
        mentioned = {match.group(1).casefold() for match in _LANG.finditer(job.description or "")}
        if mentioned:
            if not (mentioned & wanted_langs):
                reasons.append("language")
        elif "english" not in wanted_langs:
            reasons.append("language")
    if copilot.include_keywords and not any(_keyword_hit(item, blob) for item in copilot.include_keywords):
        reasons.append("include keywords")
    if any(_keyword_hit(item, blob) for item in copilot.exclude_keywords):
        reasons.append("exclude keywords")
    if _company_excluded(job.company, copilot.exclude_companies):
        reasons.append("excluded company")
    return FilterDecision(not reasons, tuple(reasons))


def choose_copilot(
    copilots: list[Copilot],
    job: JobPosting,
    label: str,
    score: float,
    *,
    favorite_ids: tuple[str, ...] = (),
    applied_ids: tuple[str, ...] = (),
) -> Copilot | None:
    """One copilot per job. The closer title match wins, then the older copilot."""
    ranked: list[tuple[int, str, Copilot]] = []
    for copilot in copilots:
        if copilot.status != "active":
            continue
        decision = job_matches_copilot(
            copilot, job, favorite_ids=favorite_ids, applied_ids=applied_ids
        )
        if not decision.ok or not passes_match_level(copilot, label, score):
            continue
        overlap = len(set(expand_titles(copilot.job_titles)) & {job.title})
        ranked.append((overlap, copilot.created_at, copilot))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (-item[0], item[1], item[2].id))
    return ranked[0][2]


def assign_jobs(
    copilots: list[Copilot],
    jobs: list[tuple[JobPosting, str, float]],
) -> dict[str, str]:
    """Map each job id to at most one copilot id."""
    assigned: dict[str, str] = {}
    for job, label, score in jobs:
        chosen = choose_copilot(copilots, job, label, score)
        if chosen is not None:
            assigned[job.id] = chosen.id
    return assigned


def profile_for_copilots(profile: Profile, copilots: list[Copilot]) -> Profile:
    """Widen the prefilter so a copilot title is not dropped by the account title list."""
    if not copilots:
        return profile
    titles: list[str] = []
    places: list[str] = []
    excluded = list(profile.preferences.exclude_companies)
    seniority = list(profile.preferences.seniority)
    remote_flags: list[bool | None] = []
    for copilot in copilots:
        titles.extend(expand_titles(copilot.job_titles))
        places.extend(copilot.onsite_locations)
        if not _region_open(copilot.remote_regions):
            places.extend(copilot.remote_regions)
        excluded.extend(copilot.exclude_companies)
        if "internship" in {canonical_job_type(item) for item in copilot.job_types}:
            seniority.append("internship")
        if copilot.remote_enabled and copilot.onsite_enabled:
            remote_flags.append(None)
        elif copilot.remote_enabled:
            remote_flags.append(True)
        elif copilot.onsite_enabled:
            remote_flags.append(False)
    remote = profile.preferences.remote
    if any(flag is None for flag in remote_flags) or (True in remote_flags and False in remote_flags):
        remote = None
    elif remote_flags:
        remote = remote_flags[0]
    preferences = replace(
        profile.preferences,
        target_titles=tuple(dict.fromkeys(item for item in titles if item)) or profile.preferences.target_titles,
        locations=tuple(dict.fromkeys(item for item in places if item)) or profile.preferences.locations,
        exclude_companies=tuple(dict.fromkeys(item for item in excluded if item)),
        seniority=tuple(dict.fromkeys(item for item in seniority if item)),
        remote=remote,
    )
    return replace(profile, preferences=preferences)


def relax_internship_block(record: Any, job: JobPosting, copilots: list[Copilot]) -> Any:
    """An internship copilot may keep a posting the account prefilter rejected as an internship."""
    wants = any("internship" in {canonical_job_type(item) for item in copilot.job_types} for copilot in copilots)
    if not wants or job_type_of(job.title, job.description) != "internship":
        return record
    blockers = [item for item in (record.dealbreakers or []) if "internship" not in str(item).casefold()]
    if blockers or not record.dealbreakers:
        return record
    record.dealbreakers = []
    record.final_score = max(float(record.final_score or 0), 0.66)
    if record.label in {"reject", "filtered", "weak"}:
        record.label = "partial"
    record.reasons = [item for item in record.reasons if "internship" not in str(item).casefold()]
    return record


def _clean(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _list(value: Any) -> tuple[str, ...]:
    return _texts(value)


def composed_location(overrides: dict[str, Any], fallback: str) -> str:
    parts = [
        _clean(overrides.get("city")),
        _clean(overrides.get("state")),
        _clean(overrides.get("postcode")),
        _clean(overrides.get("country")),
    ]
    parts = [item for item in parts if item]
    return ", ".join(parts) if parts else fallback


def _yes_no_text(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value or "").strip().casefold()
    if text in {"yes", "y", "true", "1"}:
        return "Yes"
    if text in {"no", "n", "false", "0"}:
        return "No"
    return ""


def apply_screening(
    profile: Profile,
    standing: StandingAnswers | None,
    overrides: dict[str, Any] | None,
) -> tuple[Profile, StandingAnswers]:
    """Overlay Step 3 answers onto the profile and standing answers used by the form mapper."""
    data = overrides or {}
    current = standing or StandingAnswers()
    current = replace(current)
    phone = _clean(data.get("phone")) or profile.person.phone
    location = composed_location(data, profile.person.location)
    links = dict(profile.person.links)
    standing_links = dict(current.links)
    linkedin = _clean(data.get("linkedin_url"))
    no_linkedin = bool(data.get("no_linkedin"))
    if no_linkedin:
        links.pop("linkedin", None)
        standing_links.pop("linkedin", None)
        current.no_linkedin = True
    elif linkedin:
        links["linkedin"] = linkedin
        standing_links["linkedin"] = linkedin
    person = replace(profile.person, phone=phone, location=location, links=links)
    profile = replace(profile, person=person)

    title = _clean(data.get("current_title"))
    if title:
        current.current_title = title
    notice = _clean(data.get("notice_period"))
    if notice:
        current.notice_period = notice
    countries = _list(data.get("authorized_countries"))
    if countries:
        current.authorized_countries = ", ".join(countries)
        current.other_authorization = ", ".join(countries)
        if any(re.search(r"(?i)\bindia\b", item) for item in countries):
            current.india_authorized = "Yes"
    sponsorship = _yes_no_text(data.get("requires_sponsorship"))
    if sponsorship:
        current.sponsorship = sponsorship
    nationalities = _list(data.get("nationalities"))
    if nationalities:
        current.nationality = ", ".join(nationalities)
    current_salary = _clean(data.get("current_salary"))
    expected_salary = _clean(data.get("expected_salary"))
    currency = _clean(data.get("salary_currency"))
    if current_salary:
        current.current_ctc = current_salary
    if expected_salary:
        current.expected_ctc = expected_salary
    if currency:
        current.ctc_currency = currency
    summary = _clean(data.get("experience_summary"))
    if summary:
        current.experience_summary = summary
    city = _clean(data.get("city"))
    state = _clean(data.get("state"))
    postcode = _clean(data.get("postcode"))
    country = _clean(data.get("country"))
    if city:
        current.city = city
    if state:
        current.state = state
    if postcode:
        current.postcode = postcode
    if country:
        current.country = country
    extra = data.get("additional_answers")
    if isinstance(extra, dict):
        current.extra_answers = {
            str(key): str(value)
            for key, value in extra.items()
            if str(key).strip() and str(value).strip()
        }
    current.links = standing_links
    return profile, current
