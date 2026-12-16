"""Tenant-facing helpers that do not need Postgres."""

from __future__ import annotations

from cryptography.fernet import Fernet

from jobpilot.models import JobPosting
from jobpilot.profile import profile_from_mapping
from jobpilot.score.prefilter import prefilter
from jobpilot.worker.crypto import decrypt_secret, encrypt_secret, hint
from jobpilot.worker.extract import ground_facts
from jobpilot.worker.pipeline import product_status


def test_profile_from_mapping_reads_worker_preferences() -> None:
    profile = profile_from_mapping(
        {
            "person": {"name": "Avery Shah", "email": "a@example.com", "location": "Bengaluru"},
            "headline": "Data engineer",
            "skills": ["Python"],
            "experience": [
                {
                    "company": "Northwind Analytics",
                    "title": "Data Engineer",
                    "start": "2022-06",
                    "end": "present",
                    "location": "Bengaluru",
                    "bullets": [{"text": "Shipped a warehouse."}],
                }
            ],
            "preferences": {
                "titles": ["Data Engineer"],
                "remote": "remote",
                "salary_floor": 150000,
                "exclude_companies": ["Nightshift Inc"],
                "daily_application_cap": 3,
                "auto_apply": False,
            },
        }
    )
    assert profile.preferences.target_titles == ("Data Engineer",)
    assert profile.preferences.remote is True
    assert profile.preferences.salary_floor == 150000
    assert profile.preferences.daily_application_cap == 3
    assert profile.preferences.auto_apply is False
    assert profile.experience[0].bullets[0].text == "Shipped a warehouse."


def _job(company: str, description: str) -> JobPosting:
    return JobPosting(
        source="greenhouse",
        external_id="1",
        company=company,
        board="example",
        title="Data Engineer",
        location="Remote",
        remote=True,
        url="https://boards.greenhouse.io/example/jobs/1",
        description=description,
        department="",
        posted_at=None,
    )


def test_excluded_company_and_low_salary_are_dealbreakers(profile) -> None:
    blocked = profile_from_mapping(
        {
            "person": {"name": profile.person.name, "email": profile.person.email},
            "headline": profile.headline,
            "skills": list(profile.skills),
            "experience": [
                {
                    "company": role.company,
                    "title": role.title,
                    "start": role.start,
                    "end": role.end,
                    "location": role.location,
                    "bullets": [{"text": bullet.text} for bullet in role.bullets],
                }
                for role in profile.experience
            ],
            "preferences": {
                "target_titles": list(profile.preferences.target_titles),
                "locations": list(profile.preferences.locations),
                "dealbreakers": list(profile.preferences.dealbreakers),
                "max_years_required": profile.preferences.max_years_required,
                "exclude_companies": ["Example Co"],
                "salary_floor": 200000,
            },
        }
    )
    result = prefilter(
        blocked,
        _job("Example Co", "Python and SQL. Compensation: salary $80,000 per year."),
        threshold=0.18,
    )
    assert result.label == "reject"
    assert any("excluded company" in item for item in result.dealbreakers)
    assert any("salary" in item for item in result.dealbreakers)


def test_ground_facts_drops_invented_employers() -> None:
    source = "Avery Shah\nData Engineer at Northwind Analytics\nPython, SQL"
    facts = ground_facts(
        {
            "skills": ["Python", "Rust"],
            "experience": [
                {
                    "company": "Northwind Analytics",
                    "title": "Data Engineer",
                    "bullets": [{"text": "Invented a 40% speedup that is not on the resume."}],
                },
                {"company": "Imaginary Labs", "title": "Staff Engineer", "bullets": []},
            ],
            "projects": [{"name": "Not A Real Project", "description": "nope", "bullets": []}],
            "education": [],
        },
        source,
    )
    assert facts["skills"] == ["Python"]
    assert len(facts["experience"]) == 1
    assert facts["experience"][0]["company"] == "Northwind Analytics"
    assert facts["experience"][0]["bullets"] == []
    assert facts["projects"] == []


def test_secret_roundtrip_and_hint() -> None:
    key = Fernet.generate_key().decode()
    stored = encrypt_secret("sk-test-value-1234", key)
    assert "sk-test" not in stored
    assert decrypt_secret(stored, key) == "sk-test-value-1234"
    assert hint("sk-test-value-1234") == "…1234"


def test_product_status_maps_walls_to_needs_you() -> None:
    assert product_status("needs_human") == "needs_you"
    assert product_status("needs_answers") == "needs_you"
    assert product_status("manual") == "needs_you"
    assert product_status("dry_run") == "prepared"
    assert product_status("dry_run", current="approved") == "approved"
    assert product_status("submitted") == "submitted"
