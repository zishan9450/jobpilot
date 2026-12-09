"""Dry-run one public Greenhouse posting. Stops before submit. No captcha solving."""

from __future__ import annotations

from jobpilot.apply.forms import fetch_greenhouse_questions, plan_from_questions, render_page
from jobpilot.discover.http import HttpxClient
from jobpilot.profile import profile_from_mapping

PROFILE = profile_from_mapping(
    {
        "person": {
            "name": "Avery Shah",
            "email": "avery.shah@example.com",
            "phone": "+91-00000-00000",
            "location": "Pune, India",
            "links": {"linkedin": "https://www.linkedin.com/in/example"},
        },
        "headline": "Data engineer",
        "skills": ["Python", "SQL"],
        "experience": [
            {
                "company": "Northwind Analytics",
                "title": "Data Engineer",
                "start": "2022-06",
                "end": "present",
                "location": "Pune",
                "bullets": [{"text": "Built a warehouse in Python and SQL."}],
            }
        ],
        "preferences": {"target_titles": ["Data Engineer"], "locations": ["Pune"], "remote": "any"},
    }
)


def main() -> None:
    client = HttpxClient("jobpilot/0.1 (form check)")
    try:
        board = client.get_json("https://boards-api.greenhouse.io/v1/boards/groww/jobs")
        jobs = board.get("jobs") or []
        picked = next((job for job in jobs if "engineer" in str(job.get("title", "")).casefold()), jobs[0])
        external_id = str(picked["id"])
        url = str(picked.get("absolute_url") or f"https://boards.greenhouse.io/groww/jobs/{external_id}")
        questions = fetch_greenhouse_questions("groww", external_id, client)
    finally:
        client.close()
    plan = plan_from_questions(
        questions,
        url=url,
        ats="greenhouse",
        profile=PROFILE,
        answers=[],
        cover="Hello.",
        resume_path="/tmp/resume.md",
    )
    print(f"api_fields {len(plan.fields)} title {picked.get('title')} url {url}")
    for field in plan.fields:
        print(f"  {field.action:8} {field.label}")
    html, shot, challenge = render_page(url)
    print(f"browser html_bytes {len(html)} screenshot_bytes {0 if shot is None else len(shot)} challenge {challenge}")
    print("stopped_before_submit")


if __name__ == "__main__":
    main()
