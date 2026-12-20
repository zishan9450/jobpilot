"""Copilot filters, screening overlays, writing style, and one-application dedupe."""

from jobpilot.apply.forms import plan_from_questions
from jobpilot.apply.mapping import ApplyPlan, FieldPlan
from jobpilot.apply.open_ended import fill_open_ended
from jobpilot.apply.standing import StandingAnswers, answer_for_label
from jobpilot.copilot import (
    Copilot,
    apply_mode_for_auto_submit,
    apply_screening,
    assign_jobs,
    auto_submit_for_apply_modes,
    choose_copilot,
    expand_titles,
    job_matches_copilot,
    passes_match_level,
    should_auto_submit,
    similar_titles,
    writing_style_note,
)
from jobpilot.models import JobPosting
from jobpilot.profile import Person, Preferences, Profile
from jobpilot.tailor.pipeline import _system_prompt


def _job(**kwargs: object) -> JobPosting:
    data = {
        "source": "greenhouse",
        "external_id": "1",
        "company": "Northwind",
        "board": "northwind",
        "title": "Data Engineer",
        "location": "Pune, India",
        "remote": False,
        "url": "https://example.com/jobs/1",
        "description": "Build Python and SQL pipelines. English.",
        "department": "Data",
        "posted_at": None,
    }
    data.update(kwargs)
    return JobPosting(**data)  # type: ignore[arg-type]


def _copilot(**kwargs: object) -> Copilot:
    data = {
        "id": "copilot-1",
        "status": "active",
        "job_titles": ("Data Engineer",),
        "remote_enabled": True,
        "remote_regions": ("Worldwide",),
        "onsite_enabled": True,
        "onsite_locations": ("Anywhere in India",),
        "job_types": ("fulltime",),
        "seniority_levels": (),
        "time_zones": ("South Asia",),
        "include_flexible_timezone": True,
        "match_level": "high",
        "job_match_enabled": True,
        "apply_mode": "full_auto",
    }
    data.update(kwargs)
    return Copilot(**data)  # type: ignore[arg-type]


def _profile() -> Profile:
    return Profile(
        person=Person(name="Avery Shah", email="avery@example.com", phone="", location="Pune", links={}),
        headline="Data engineer",
        skills=("Python", "SQL"),
        experience=(),
        projects=(),
        education=(),
        preferences=Preferences(
            locations=("Pune",),
            remote=None,
            seniority=(),
            target_titles=("Data Engineer",),
            dealbreakers=(),
            max_years_required=None,
            min_score=0.28,
        ),
    )


def test_title_location_type_seniority_and_keywords() -> None:
    copilot = _copilot(
        seniority_levels=("Mid-to-Senior Level",),
        include_keywords=("Python",),
        exclude_keywords=("night shift",),
        exclude_companies=("Blocked Co",),
        industries=("Data",),
        languages=("English",),
    )
    assert job_matches_copilot(copilot, _job()).ok
    assert not job_matches_copilot(copilot, _job(title="Senior Director of Sales", description="Python")).ok
    assert not job_matches_copilot(copilot, _job(title="Data Engineer Intern")).ok
    assert job_matches_copilot(
        _copilot(job_types=("internship",)),
        _job(title="Data Engineer Intern"),
    ).ok
    assert not job_matches_copilot(copilot, _job(location="Austin, TX", remote=False)).ok
    assert job_matches_copilot(copilot, _job(location="Remote", remote=True, description="Python SQL English")).ok
    assert not job_matches_copilot(
        copilot, _job(description="Python pipelines. English. night shift required.")
    ).ok
    assert not job_matches_copilot(copilot, _job(company="Blocked Co")).ok
    assert not job_matches_copilot(
        _copilot(time_zones=("Middle East",), include_flexible_timezone=False),
        _job(),
    ).ok
    assert "analytics engineer" in {item.casefold() for item in similar_titles(("Data Engineer",))}
    assert title_matches_similar()


def title_matches_similar() -> bool:
    expanded = expand_titles(("Data Engineer",))
    from jobpilot.score.fit import title_fits

    return title_fits(expanded, "Analytics Engineer")


def test_match_levels() -> None:
    high = _copilot(match_level="high")
    higher = _copilot(match_level="higher")
    highest = _copilot(match_level="highest")
    assert passes_match_level(high, "partial", 0.55)
    assert not passes_match_level(high, "partial", 0.54)
    assert passes_match_level(higher, "partial", 0.65)
    assert not passes_match_level(higher, "partial", 0.64)
    assert passes_match_level(highest, "strong", 0.75)
    assert not passes_match_level(highest, "partial", 0.9)
    assert not passes_match_level(highest, "strong", 0.74)
    off = _copilot(job_match_enabled=False)
    assert passes_match_level(off, "weak", 0.1)
    assert not passes_match_level(off, "reject", 0.9)


def test_modes_and_cross_copilot_dedupe() -> None:
    assert should_auto_submit(None, True) is True
    assert should_auto_submit(None, False) is False
    assert should_auto_submit("full_auto", False) is True
    assert should_auto_submit("manual_review", True) is False
    assert apply_mode_for_auto_submit(True) == "full_auto"
    assert apply_mode_for_auto_submit(False) == "manual_review"
    assert auto_submit_for_apply_modes(["manual_review", "full_auto"]) is True
    assert auto_submit_for_apply_modes(["manual_review"]) is False
    synced = apply_mode_for_auto_submit(True)
    assert should_auto_submit(synced, True) is True
    assert should_auto_submit(apply_mode_for_auto_submit(False), True) is False
    first = _copilot(id="a", job_titles=("Data Engineer",), created_at="2026-01-01")
    second = _copilot(id="b", job_titles=("Data Engineer", "Analytics Engineer"), created_at="2026-01-02")
    job = _job()
    chosen = choose_copilot([first, second], job, "partial", 0.7)
    assert chosen is not None
    assert chosen.id == "a"
    other = _job(external_id="2", title="Recruiter")
    assigned = assign_jobs([first, second], [(job, "partial", 0.7), (other, "partial", 0.9)])
    assert list(assigned.values()).count("a") + list(assigned.values()).count("b") == len(assigned)
    assert assigned[job.id] in {"a", "b"}
    assert "greenhouse:northwind:2" not in assigned


def test_screening_overrides_fill_repeated_questions() -> None:
    profile, standing = apply_screening(
        _profile(),
        StandingAnswers(),
        {
            "phone": "+91 7752899706",
            "country": "India",
            "city": "Pune",
            "state": "Maharashtra",
            "postcode": "411057",
            "current_title": "Software Engineer (Data Engineering)",
            "notice_period": "in 2 Months",
            "authorized_countries": ["India"],
            "requires_sponsorship": False,
            "nationalities": ["Indian"],
            "current_salary": "500000",
            "expected_salary": "1000000",
            "salary_currency": "INR",
            "linkedin_url": "https://linkedin.com/in/example",
            "experience_summary": "I build Python and SQL pipelines.",
            "additional_answers": {"Are you open to weekend on-call?": "No"},
        },
    )
    assert profile.person.phone == "+91 7752899706"
    assert "Pune" in profile.person.location
    assert answer_for_label(standing, "Notice period", profile) == "in 2 Months"
    assert answer_for_label(standing, "Will you now or in the future require sponsorship?", profile) == "No"
    assert answer_for_label(standing, "What is your nationality?", profile) == "Indian"
    assert answer_for_label(standing, "Current yearly salary", profile) == "500000 INR"
    assert answer_for_label(standing, "Expected yearly salary", profile) == "1000000 INR"
    assert answer_for_label(standing, "LinkedIn profile", profile) == "https://linkedin.com/in/example"
    assert answer_for_label(standing, "City", profile) == "Pune"
    assert "Python and SQL" in (answer_for_label(standing, "Experience summary", profile) or "")
    assert answer_for_label(standing, "Are you open to weekend on-call?", profile) == "No"

    plan = plan_from_questions(
        [
            {"label": "Notice period", "required": True, "fields": [{"type": "input_text"}]},
            {
                "label": "Will you require sponsorship?",
                "required": True,
                "fields": [{"type": "multi_value_single_select", "values": [{"label": "Yes"}, {"label": "No"}]}],
            },
        ],
        url="https://boards.greenhouse.io/acme/jobs/1",
        ats="greenhouse",
        profile=profile,
        answers=[],
        cover="",
        resume_path="",
        standing=standing,
    )
    notice = next(field for field in plan.fields if "notice" in field.label.casefold())
    sponsor = next(field for field in plan.fields if "sponsor" in field.label.casefold())
    assert notice.value == "in 2 Months"
    assert sponsor.value == "No"


def test_writing_style_is_injected_into_prompts() -> None:
    note = writing_style_note("  Warm, concise, and specific.  ")
    assert "Warm, concise" in note
    assert "never new facts" in note
    assert writing_style_note("   ") == ""
    assert "Warm, concise" in _system_prompt("Warm, concise, and specific.")
    assert "Writing style" not in _system_prompt("")

    seen: list[str] = []

    class _Provider:
        name = "test"

        def complete(self, system: str, user: str) -> str:
            seen.append(system)
            return '{"answer": "I build Python pipelines.", "confidence": 0.9}'

    plan = ApplyPlan(
        ats="greenhouse",
        url="https://example.com",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#q",
                "Tell us about a pipeline you built",
                "textarea",
                "review",
                None,
                "needs you",
                question="Tell us about a pipeline you built",
                required=True,
            )
        ],
        unknown_questions=["Tell us about a pipeline you built"],
        submit_selector="button",
    )
    profile, standing = apply_screening(
        _profile(),
        None,
        {"experience_summary": "I build Python and SQL pipelines at Northwind."},
    )
    fill_open_ended(
        plan,
        profile=profile,
        company="Northwind",
        title="Data Engineer",
        description="Python SQL",
        resume_text="Python SQL pipelines",
        standing=standing,
        provider=_Provider(),
        allow=True,
        writing_style="Warm and concise",
    )
    assert seen and "Warm and concise" in seen[0]
    assert plan.fields[0].value
