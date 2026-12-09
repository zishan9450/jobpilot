"""Load the locked candidate profile."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Metric:
    value: float
    unit: str


@dataclass(frozen=True)
class Bullet:
    id: str
    text: str
    metrics: tuple[Metric, ...] = ()


@dataclass(frozen=True)
class Role:
    company: str
    title: str
    start: str
    end: str
    location: str
    bullets: tuple[Bullet, ...]


@dataclass(frozen=True)
class Project:
    name: str
    description: str
    bullets: tuple[Bullet, ...]


@dataclass(frozen=True)
class Education:
    school: str
    degree: str
    end: str


@dataclass(frozen=True)
class Person:
    name: str
    email: str
    phone: str
    location: str
    links: dict[str, str]


@dataclass(frozen=True)
class Preferences:
    locations: tuple[str, ...]
    remote: bool | None
    seniority: tuple[str, ...]
    target_titles: tuple[str, ...]
    dealbreakers: tuple[str, ...]
    max_years_required: int | None
    min_score: float
    prepare_min_score: float = 0.5
    salary_floor: int | None = None
    salary_currency: str = "USD"
    include_companies: tuple[str, ...] = ()
    exclude_companies: tuple[str, ...] = ()
    daily_application_cap: int = 5
    auto_apply: bool = False


@dataclass(frozen=True)
class Profile:
    person: Person
    headline: str
    skills: tuple[str, ...]
    experience: tuple[Role, ...]
    projects: tuple[Project, ...]
    education: tuple[Education, ...]
    preferences: Preferences
    source_path: str = ""

    def all_bullets(self) -> tuple[Bullet, ...]:
        found: list[Bullet] = []
        for role in self.experience:
            found.extend(role.bullets)
        for project in self.projects:
            found.extend(project.bullets)
        return tuple(found)

    def bullet_by_id(self) -> dict[str, Bullet]:
        return {bullet.id: bullet for bullet in self.all_bullets()}


def _metrics(raw: Any) -> tuple[Metric, ...]:
    items: list[Metric] = []
    if not isinstance(raw, list):
        return ()
    for item in raw:
        if not isinstance(item, dict) or "value" not in item:
            continue
        items.append(Metric(value=float(item["value"]), unit=str(item.get("unit") or "")))
    return tuple(items)


def _bullets(raw: Any, prefix: str) -> tuple[Bullet, ...]:
    if not isinstance(raw, list):
        return ()
    bullets: list[Bullet] = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            bullets.append(Bullet(id=f"{prefix}-b{index}", text=item.strip()))
            continue
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        bullet_id = str(item.get("id") or f"{prefix}-b{index}")
        bullets.append(Bullet(id=bullet_id, text=text, metrics=_metrics(item.get("metrics"))))
    return tuple(bullets)


def _as_str_tuple(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(str(item).strip() for item in raw if str(item).strip())


def _remote_flag(raw: Any) -> bool | None:
    if isinstance(raw, bool) or raw is None:
        return raw
    text = str(raw).strip().casefold()
    if text in {"remote", "true", "yes"}:
        return True
    if text in {"onsite", "on-site", "office", "false", "no"}:
        return False
    return None


def profile_from_mapping(data: Any, source_path: str = "") -> Profile:
    """Build a locked profile from YAML (CLI) or from database JSON (worker)."""
    if not isinstance(data, dict):
        raise ValueError("profile must be a mapping")
    person_raw = data.get("person") or {}
    if not isinstance(person_raw, dict):
        raise ValueError("profile.person must be a mapping")
    links_raw = person_raw.get("links") or {}
    links = (
        {str(key).casefold(): str(value) for key, value in links_raw.items()}
        if isinstance(links_raw, dict)
        else {}
    )
    person = Person(
        name=str(person_raw.get("name") or "").strip(),
        email=str(person_raw.get("email") or "").strip(),
        phone=str(person_raw.get("phone") or "").strip(),
        location=str(person_raw.get("location") or "").strip(),
        links=links,
    )
    if not person.name:
        raise ValueError("profile.person.name is required")

    roles: list[Role] = []
    experience = data.get("experience") or []
    if isinstance(experience, list):
        for index, item in enumerate(experience):
            if not isinstance(item, dict):
                continue
            company = str(item.get("company") or "").strip()
            roles.append(
                Role(
                    company=company,
                    title=str(item.get("title") or "").strip(),
                    start=str(item.get("start") or "").strip(),
                    end=str(item.get("end") or "").strip(),
                    location=str(item.get("location") or "").strip(),
                    bullets=_bullets(item.get("bullets"), f"exp{index}"),
                )
            )

    projects: list[Project] = []
    for index, item in enumerate(data.get("projects") or []):
        if not isinstance(item, dict):
            continue
        projects.append(
            Project(
                name=str(item.get("name") or "").strip(),
                description=str(item.get("description") or "").strip(),
                bullets=_bullets(item.get("bullets"), f"proj{index}"),
            )
        )

    education: list[Education] = []
    for item in data.get("education") or []:
        if not isinstance(item, dict):
            continue
        education.append(
            Education(
                school=str(item.get("school") or "").strip(),
                degree=str(item.get("degree") or "").strip(),
                end=str(item.get("end") or "").strip(),
            )
        )

    prefs_raw = data.get("preferences") or {}
    if not isinstance(prefs_raw, dict):
        prefs_raw = {}
    max_years = prefs_raw.get("max_years_required")
    salary = prefs_raw.get("salary_floor")
    cap = prefs_raw.get("daily_application_cap")
    preferences = Preferences(
        locations=_as_str_tuple(prefs_raw.get("locations")),
        remote=_remote_flag(prefs_raw.get("remote")),
        seniority=_as_str_tuple(prefs_raw.get("seniority")),
        target_titles=_as_str_tuple(prefs_raw.get("target_titles") or prefs_raw.get("titles")),
        dealbreakers=_as_str_tuple(prefs_raw.get("dealbreakers")),
        max_years_required=int(max_years) if max_years is not None else None,
        min_score=float(prefs_raw.get("min_score") or 0.28),
        prepare_min_score=float(prefs_raw.get("prepare_min_score") or 0.5),
        salary_floor=int(salary) if salary not in (None, "") else None,
        salary_currency=str(prefs_raw.get("salary_currency") or "USD"),
        include_companies=_as_str_tuple(prefs_raw.get("include_companies")),
        exclude_companies=_as_str_tuple(prefs_raw.get("exclude_companies")),
        daily_application_cap=int(cap) if cap not in (None, "") else 5,
        auto_apply=bool(prefs_raw.get("auto_apply") or False),
    )
    return Profile(
        person=person,
        headline=str(data.get("headline") or "").strip(),
        skills=_as_str_tuple(data.get("skills")),
        experience=tuple(roles),
        projects=tuple(projects),
        education=tuple(education),
        preferences=preferences,
        source_path=source_path,
    )


def load_profile(path: Path | str) -> Profile:
    source = Path(path)
    data = yaml.safe_load(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"profile at {source} must be a mapping")
    return profile_from_mapping(data, source_path=str(source))


def profile_corpus(profile: Profile) -> str:
    """Plain-text view of locked facts, used by the keyword pre-filter."""
    lines = [
        profile.person.name,
        profile.person.location,
        profile.headline,
        " ".join(profile.skills),
        " ".join(profile.preferences.target_titles),
    ]
    for role in profile.experience:
        lines.append(f"{role.title} {role.company} {role.location}")
        lines.extend(bullet.text for bullet in role.bullets)
    for project in profile.projects:
        lines.append(project.name)
        lines.append(project.description)
        lines.extend(bullet.text for bullet in project.bullets)
    for school in profile.education:
        lines.append(f"{school.degree} {school.school}")
    return "\n".join(line for line in lines if line)
