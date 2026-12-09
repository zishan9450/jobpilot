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


def _summarize(name: str, fields: list) -> None:
    filled = [field.label for field in fields if field.action in {"fill", "upload", "select"} and field.value]
    flagged = [field.label for field in fields if field.action == "review"]
    queued = [field.label for field in fields if field.action == "queue"]
    print(f"{name} fields={len(fields)} filled={len(filled)} flagged={len(flagged)} queued={len(queued)}")
    print("  filled:", "; ".join(filled[:12]))
    print("  flagged:", "; ".join(flagged[:12]))


def main() -> None:
    from jobpilot.apply.forms import application_url
    from jobpilot.apply.runner import apply_html

    client = HttpxClient("jobpilot/0.1 (form check)")
    try:
        board = client.get_json("https://boards-api.greenhouse.io/v1/boards/groww/jobs")
        jobs = board.get("jobs") or []
        picked = next((job for job in jobs if "engineer" in str(job.get("title", "")).casefold()), jobs[0])
        external_id = str(picked["id"])
        url = str(picked.get("absolute_url") or f"https://boards.greenhouse.io/groww/jobs/{external_id}")
        questions = fetch_greenhouse_questions("groww", external_id, client)
        lever = client.get_json("https://api.lever.co/v0/postings/cred?mode=json")
        lever_job = next((item for item in lever if "engineer" in str(item.get("text", "")).casefold()), lever[0])
        ashby = client.get_json("https://api.ashbyhq.com/posting-api/job-board/notion")
        ashby_job = next(
            (item for item in ashby.get("jobs") or [] if "engineer" in str(item.get("title", "")).casefold()),
            (ashby.get("jobs") or [None])[0],
        )
    finally:
        client.close()
    plan = plan_from_questions(
        questions,
        url=url,
        ats="greenhouse",
        profile=PROFILE,
        answers=[],
        cover="Hello from a locked profile.",
        resume_path="/tmp/resume.md",
        cover_path="/tmp/cover.md",
    )
    print(f"greenhouse title {picked.get('title')}")
    _summarize("greenhouse_api", plan.fields)
    html, shot, challenge = render_page(url)
    print(
        f"greenhouse_browser html={len(html)} screenshot={0 if shot is None else len(shot)} "
        f"challenge={challenge} stopped_before_submit"
    )

    lever_url = application_url("lever", str(lever_job.get("hostedUrl") or lever_job.get("applyUrl")))
    print(f"lever title {lever_job.get('text')} url {lever_url}")
    lever_html, lever_shot, lever_challenge = render_page(lever_url)
    lever_plan, _execution = apply_html(
        lever_html,
        url=lever_url,
        profile=PROFILE,
        answers=[],
        cover="Hello.",
        resume_path="/tmp/resume.md",
        mode="dry-run",
    )
    _summarize("lever_browser", lever_plan.fields)
    print(
        f"lever screenshot={0 if lever_shot is None else len(lever_shot)} "
        f"challenge={lever_challenge} stopped_before_submit"
    )

    ashby_url = application_url("ashby", str((ashby_job or {}).get("jobUrl") or (ashby_job or {}).get("applyUrl")))
    print(f"ashby title {(ashby_job or {}).get('title')} url {ashby_url}")
    ashby_html, ashby_shot, ashby_challenge = render_page(ashby_url)
    ashby_plan, _execution = apply_html(
        ashby_html,
        url=ashby_url,
        profile=PROFILE,
        answers=[],
        cover="Hello.",
        resume_path="/tmp/resume.md",
        mode="dry-run",
    )
    _summarize("ashby_browser", ashby_plan.fields)
    print(
        f"ashby screenshot={0 if ashby_shot is None else len(ashby_shot)} "
        f"challenge={ashby_challenge} stopped_before_submit"
    )


if __name__ == "__main__":
    main()
