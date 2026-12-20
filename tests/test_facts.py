from __future__ import annotations

from dataclasses import replace

from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.tailor.assemble import assemble_resume, deterministic_cover, deterministic_summary
from jobpilot.tailor.facts import ProseContext, audit_resume, unknown_resume_skills, validate_prose
from jobpilot.tailor.pipeline import tailor_job


def _job() -> JobPosting:
    return JobPosting(
        source="ashby",
        external_id="1",
        company="Databricks",
        board="databricks",
        title="Data Engineer",
        location="Bengaluru, India",
        remote=None,
        url="https://jobs.ashbyhq.com/databricks/1",
        description="Python, SQL, and PySpark pipelines.",
        department="Data",
        posted_at=None,
    )


def test_locked_resume_passes(profile: Profile) -> None:
    job = _job()
    summary = deterministic_summary(profile)
    resume = assemble_resume(profile, summary)
    assert audit_resume(resume, profile) == []
    cover = deterministic_cover(profile, job)
    assert validate_prose(cover, profile, ProseContext(company=job.company, title=job.title)) == []


def test_invented_metric_company_date_and_title_are_rejected(profile: Profile) -> None:
    text = (
        "I am a Senior Data Engineer. I worked at Google and reduced costs by 40%. "
        "I joined Initech in 2019 and doubled revenue. "
        'I built the "Quantum Ledger" project.'
    )
    kinds = {item.kind for item in validate_prose(text, profile)}
    assert {"metric", "company", "date", "title", "project"} <= kinds


def test_shifted_month_is_rejected(profile: Profile) -> None:
    violations = validate_prose("I started in 2022-07.", profile)
    assert any(item.kind == "date" and "2022-07" in item.text for item in violations)


def test_applying_to_the_target_company_is_allowed(profile: Profile) -> None:
    text = (
        "I am applying for the Data Engineer role at Databricks. "
        "I am a Data Engineer at Northwind Analytics."
    )
    assert validate_prose(text, profile, ProseContext("Databricks", "Data Engineer")) == []


def test_claiming_the_target_company_as_an_employer_is_rejected(profile: Profile) -> None:
    text = "I worked at Databricks for two years."
    violations = validate_prose(text, profile, ProseContext("Databricks", "Data Engineer"))
    assert any(item.kind == "company" for item in violations)
    assert any(item.kind == "metric" for item in violations)


def test_tampered_bullet_fails_the_structural_lock(profile: Profile) -> None:
    resume = assemble_resume(profile, deterministic_summary(profile))
    tampered = resume.replace(
        "Cut nightly ETL from 4 hours to 45 minutes for the analytics warehouse.",
        "Collaborated cross-functionally to drive synergy and reduce costs by 40%.",
    )
    violations = audit_resume(tampered, profile)
    assert violations


def test_rewritten_project_description_fails(profile: Profile) -> None:
    resume = assemble_resume(profile, deterministic_summary(profile))
    tampered = resume.replace(
        "Tracked analytics warehouse spend for the data team.",
        "Invented a new platform that saved 70% of cloud spend.",
    )
    assert any(item.kind == "project" for item in audit_resume(tampered, profile))


class _BadModel:
    name = "bad"

    def complete(self, system: str, user: str) -> str:
        return (
            '{"summary": "Senior Data Engineer who reduced costs by 40% at Google.", '
            '"cover_note": "I worked at Google and doubled revenue in 2019."}'
        )


def test_bad_draft_is_discarded_for_the_locked_fallback(profile: Profile, tmp_path) -> None:
    record = tailor_job(profile, _job(), output_dir=tmp_path, provider=_BadModel(), strict=False)
    assert record is not None
    assert record.validation_ok
    assert record.used_fallback
    assert record.rejected_drafts
    assert "Google" not in record.resume_md
    assert "40%" not in record.resume_md
    assert "40%" not in record.cover_note
    assert audit_resume(record.resume_md, profile) == []


class _GoodModel:
    name = "good"

    def complete(self, system: str, user: str) -> str:
        return (
            '{"summary": "Data Engineer using Python and SQL. Current role at Northwind Analytics.", '
            '"cover_note": "I am applying for the Data Engineer role at Databricks. '
            "I am a Data Engineer at Northwind Analytics. "
            "A relevant example from my profile: Cut nightly ETL from 4 hours to 45 minutes "
            'for the analytics warehouse."}'
        )


def _with_skills(profile: Profile, *skills: str) -> Profile:
    return replace(profile, skills=skills)


def test_skills_with_commas_parentheses_and_slashes_pass_the_lock(profile: Profile) -> None:
    locked = _with_skills(
        profile,
        "Python",
        "Stripe (Connect, Checkout)",
        "CI/CD",
        "Node.js",
        "C++",
    )
    resume = assemble_resume(locked, deterministic_summary(locked))
    assert "Stripe (Connect, Checkout)" in resume
    assert audit_resume(resume, locked) == []
    assert unknown_resume_skills("Python, Stripe (Connect, Checkout), CI/CD", locked.skills) == []


def test_comma_skill_case_and_whitespace_still_match(profile: Profile) -> None:
    locked = _with_skills(profile, "Stripe (Connect, Checkout)", "Python")
    resume = assemble_resume(locked, "Data Engineer using Python.")
    loosened = resume.replace(
        "Stripe (Connect, Checkout), Python",
        "  stripe  (Connect,  Checkout) , python  ",
    )
    assert audit_resume(loosened, locked) == []
    assert unknown_resume_skills("STRIPE (CONNECT, CHECKOUT)", locked.skills) == []


def test_mixed_valid_and_fabricated_skills_are_rejected(profile: Profile) -> None:
    locked = _with_skills(profile, "Python", "Stripe (Connect, Checkout)", "SQL")
    resume = assemble_resume(locked, deterministic_summary(locked))
    tampered = resume.replace(
        "Python, Stripe (Connect, Checkout), SQL",
        "Python, Stripe (Connect, Checkout), Kubernetes, SQL",
    )
    violations = audit_resume(tampered, locked)
    assert any(item.text == "Kubernetes" for item in violations)
    assert unknown_resume_skills(
        "Python, Stripe (Connect, Checkout), Kubernetes, SQL",
        locked.skills,
    ) == ["Kubernetes"]
    fragments = unknown_resume_skills("Python, Fake (Bar, Baz)", locked.skills)
    assert fragments
    assert all(item not in locked.skills for item in fragments)


def test_partial_skill_names_are_not_treated_as_known(profile: Profile) -> None:
    locked = _with_skills(profile, "Java", "C")
    assert unknown_resume_skills("JavaScript, C++", locked.skills) == ["JavaScript", "C++"]


def test_tailor_keeps_a_resume_whose_skills_contain_commas(profile: Profile, tmp_path) -> None:
    locked = _with_skills(profile, *profile.skills, "Stripe (Connect, Checkout)")
    record = tailor_job(locked, _job(), output_dir=tmp_path, provider=None, strict=False)
    assert record is not None
    assert record.validation_ok
    assert record.resume_md
    assert "Stripe (Connect, Checkout)" in record.resume_md
    assert audit_resume(record.resume_md, locked) == []


def test_grounded_draft_is_kept(profile: Profile, tmp_path) -> None:
    record = tailor_job(profile, _job(), output_dir=tmp_path, provider=_GoodModel(), strict=False)
    assert record is not None
    assert record.validation_ok
    assert not record.used_fallback
    assert "Northwind Analytics" in record.summary
