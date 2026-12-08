"""Turn resume text into locked-profile facts. Nothing is kept unless it appears in the source."""

from __future__ import annotations

import io
import re
from typing import Any

from jobpilot.score.prefilter import skill_hit
from jobpilot.score.providers import LLMProvider
from jobpilot.textutil import parse_json_object

EXTRACT_SYSTEM = """You extract a resume into JSON.
Keys: skills (array of strings), experience (array of objects with company, title, start, end, location, bullets),
projects (array of objects with name, description, bullets), education (array of objects with school, degree, end).
Each bullet is an object with text.
Copy wording from the resume. Do not invent employers, dates, metrics, titles, tools, or projects.
If a field is not in the resume, use an empty string or an empty array.
"""

# Skills we may surface only when the resume text already contains them.
_SKILL_CATALOG = (
    "Python",
    "SQL",
    "PySpark",
    "Spark",
    "TypeScript",
    "JavaScript",
    "dbt",
    "Airflow",
    "BigQuery",
    "Snowflake",
    "Kafka",
    "PostgreSQL",
    "Postgres",
    "AWS",
    "GCP",
    "Azure",
    "Docker",
    "Kubernetes",
    "React",
    "Next.js",
    "Java",
    "Go",
    "Scala",
    "Terraform",
    "Pandas",
    "Tableau",
    "Looker",
)


def text_from_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts = [(page.extract_text() or "") for page in reader.pages]
    return "\n".join(parts).strip()


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).casefold().strip()


def _appears(needle: str, source: str) -> bool:
    folded = _flat(needle)
    return bool(folded) and folded in source


def _ground_bullets(raw: Any, source: str) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    kept: list[dict[str, str]] = []
    for item in raw:
        text = item.get("text") if isinstance(item, dict) else item
        text = str(text or "").strip()
        if text and _appears(text, source):
            kept.append({"text": text})
    return kept


def ground_facts(facts: dict[str, Any], resume_text: str) -> dict[str, Any]:
    """Drop any extracted string that is not a substring of the resume."""
    source = _flat(resume_text)
    skills = []
    for skill in facts.get("skills") or []:
        text = str(skill).strip()
        if text and _appears(text, source):
            skills.append(text)

    experience = []
    for item in facts.get("experience") or []:
        if not isinstance(item, dict):
            continue
        company = str(item.get("company") or "").strip()
        title = str(item.get("title") or "").strip()
        if company and not _appears(company, source):
            continue
        if title and not _appears(title, source):
            title = ""
        bullets = _ground_bullets(item.get("bullets"), source)
        if not company and not bullets:
            continue
        experience.append(
            {
                "company": company,
                "title": title,
                "start": str(item.get("start") or "").strip() if _appears(str(item.get("start") or ""), source) else "",
                "end": str(item.get("end") or "").strip() if _appears(str(item.get("end") or ""), source) else "",
                "location": str(item.get("location") or "").strip()
                if _appears(str(item.get("location") or ""), source)
                else "",
                "bullets": bullets,
            }
        )

    projects = []
    for item in facts.get("projects") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if name and not _appears(name, source):
            continue
        description = str(item.get("description") or "").strip()
        if description and not _appears(description, source):
            description = ""
        projects.append(
            {
                "name": name,
                "description": description,
                "bullets": _ground_bullets(item.get("bullets"), source),
            }
        )

    education = []
    for item in facts.get("education") or []:
        if not isinstance(item, dict):
            continue
        school = str(item.get("school") or "").strip()
        if school and not _appears(school, source):
            continue
        degree = str(item.get("degree") or "").strip()
        if degree and not _appears(degree, source):
            degree = ""
        end = str(item.get("end") or "").strip()
        education.append(
            {
                "school": school,
                "degree": degree,
                "end": end if _appears(end, source) else "",
            }
        )
    return {
        "skills": skills,
        "experience": experience,
        "projects": projects,
        "education": education,
    }


def heuristic_facts(resume_text: str) -> dict[str, Any]:
    skills = [skill for skill in _SKILL_CATALOG if skill_hit(skill, resume_text)]
    return ground_facts(
        {"skills": skills, "experience": [], "projects": [], "education": []},
        resume_text,
    )


def extract_facts(resume_text: str, provider: LLMProvider | None) -> tuple[dict[str, Any], str]:
    """Return grounded facts and the method name (`llm` or `heuristic`)."""
    if provider is None or not resume_text.strip():
        return heuristic_facts(resume_text), "heuristic"
    try:
        raw = parse_json_object(provider.complete(EXTRACT_SYSTEM, resume_text[:12000]))
    except Exception:
        return heuristic_facts(resume_text), "heuristic"
    if not isinstance(raw, dict):
        return heuristic_facts(resume_text), "heuristic"
    return ground_facts(raw, resume_text), "llm"
