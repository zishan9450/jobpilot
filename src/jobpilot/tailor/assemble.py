"""Build a resume from locked bullets. Free text is only the summary and cover note."""

from __future__ import annotations

from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.textutil import overlap


def select_bullet_ids(profile: Profile, job_text: str, *, per_role: int = 3) -> list[str]:
    chosen: list[str] = []
    groups = [role.bullets for role in profile.experience]
    groups.extend(project.bullets for project in profile.projects)
    for bullets in groups:
        ranked = sorted(
            enumerate(bullets),
            key=lambda item: (-overlap(item[1].text, job_text), item[0]),
        )
        chosen.extend(bullet.id for _, bullet in ranked[:per_role])
    return chosen


def deterministic_summary(profile: Profile) -> str:
    role = profile.experience[0]
    skills = ", ".join(profile.skills[:4])
    return f"{role.title} using {skills}. Current role at {role.company}."


def deterministic_cover(profile: Profile, job: JobPosting) -> str:
    role = profile.experience[0]
    bullet = role.bullets[0].text if role.bullets else profile.headline
    return (
        f"Hello,\n\n"
        f"I am applying for the {job.title} role at {job.company}. "
        f"I am a {role.title} at {role.company}. "
        f"A relevant example from my profile: {bullet}\n\n"
        f"Thank you,\n"
        f"{profile.person.name}\n"
    )


def assemble_resume(profile: Profile, summary: str, bullet_ids: list[str] | None = None) -> str:
    allowed = set(bullet_ids) if bullet_ids else None
    person = profile.person
    links = " · ".join(
        url
        for url in (
            person.links.get("github"),
            person.links.get("linkedin"),
            person.links.get("website"),
        )
        if url
    )
    contact = " · ".join(part for part in (person.location, person.email, person.phone) if part)
    lines = [f"# {person.name}", contact]
    if links:
        lines.append(links)
    lines.extend(["", "## Summary", summary.strip(), "", "## Skills", ", ".join(profile.skills), "", "## Experience"])

    for role in profile.experience:
        picked = [bullet for bullet in role.bullets if allowed is None or bullet.id in allowed]
        if allowed is not None and not picked:
            continue
        lines.append(f"### {role.title} — {role.company}")
        lines.append(f"{role.start} – {role.end} · {role.location}")
        for bullet in picked:
            lines.append(f"- {bullet.text}")
        lines.append("")

    if profile.projects:
        lines.append("## Projects")
        for project in profile.projects:
            picked = [bullet for bullet in project.bullets if allowed is None or bullet.id in allowed]
            if allowed is not None and not picked and not project.description:
                continue
            lines.append(f"### {project.name}")
            if project.description:
                lines.append(project.description)
            for bullet in picked:
                lines.append(f"- {bullet.text}")
            lines.append("")

    if profile.education:
        lines.append("## Education")
        for school in profile.education:
            lines.append(f"### {school.degree} — {school.school}")
            if school.end:
                lines.append(school.end)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
