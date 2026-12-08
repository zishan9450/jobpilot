from __future__ import annotations

import pytest

from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.prefilter import cosine, hash_embed, prefilter, years_required
from jobpilot.score.rank import score_job


def _job(title: str, description: str, location: str = "Bengaluru, India") -> JobPosting:
    return JobPosting(
        source="greenhouse",
        external_id=title.casefold().replace(" ", "-"),
        company="Example Co",
        board="example",
        title=title,
        location=location,
        remote=None,
        url="https://boards.greenhouse.io/example/jobs/1",
        description=description,
        department="Data",
        posted_at=None,
    )


def test_data_role_outranks_unrelated(profile: Profile) -> None:
    data = _job(
        "Data Engineer",
        "Build warehouse pipelines in Python, SQL, PySpark, and dbt. 2+ years of experience.",
    )
    sales = _job("Account Executive", "Quota-carrying enterprise sales role.", "New York")
    data_score = prefilter(profile, data, threshold=0.18)
    sales_score = prefilter(profile, sales, threshold=0.18)
    assert data_score.score > sales_score.score
    assert "Python" in data_score.matched_skills
    assert "SQL" in data_score.matched_skills
    assert data_score.label in {"strong", "partial"}
    assert sales_score.label == "filtered"


def test_night_shift_and_years_are_dealbreakers(profile: Profile) -> None:
    job = _job(
        "Support Associate",
        "Night shifts required. 5+ years of experience in a call centre.",
        "Remote",
    )
    result = prefilter(profile, job, threshold=0.18)
    assert result.label == "reject"
    assert result.score == 0
    assert any("night shift" in item for item in result.dealbreakers)
    assert any("5+" in item for item in result.dealbreakers)


def test_years_parser_ignores_company_history() -> None:
    assert years_required("This company spent 4+ years of research before launch.") is None
    assert years_required("Requirements: 5+ years of experience with SQL.") == 5
    assert years_required("At least 2 years of experience with Python.") == 2


def test_hash_embedding_is_deterministic() -> None:
    text = "python sql pyspark pipelines"
    assert hash_embed(text) == hash_embed(text)
    assert cosine(hash_embed(text), hash_embed(text)) == pytest.approx(1)
    assert cosine(hash_embed(text), hash_embed("pastry chef wedding cakes")) < 0.8


class _Boom:
    name = "boom"

    def complete(self, system: str, user: str) -> str:
        raise AssertionError("dealbreaker jobs must not call the LLM")


def test_dealbreaker_skips_llm(profile: Profile) -> None:
    job = _job("Support Associate", "Night shift and 6+ years of experience required.")
    record = score_job(profile, job, threshold=0.18, provider=_Boom())
    assert record.model == "prefilter"
    assert record.label == "reject"
    assert record.llm_score is None


class _Fake:
    name = "fake"

    def complete(self, system: str, user: str) -> str:
        return '{"score": 81, "label": "strong", "reasons": ["python match"], "dealbreakers": []}'


def test_llm_score_overrides_prefilter(profile: Profile) -> None:
    job = _job("Data Engineer", "Python, SQL, PySpark, dbt, and Airflow. 2+ years of experience.")
    record = score_job(profile, job, threshold=0.18, provider=_Fake())
    assert record.llm_score == 81
    assert record.final_score == 0.81
    assert record.label == "strong"
    assert record.model == "fake"
