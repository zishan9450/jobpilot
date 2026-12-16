"""Score, tailor, dry-run, and confirm another user cannot see the packet."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from jobpilot.models import JobPosting
from jobpilot.worker.pipeline import prepare_application, run_apply, score_user
from jobpilot.worker.settings import WorkerSettings
from jobpilot.worker.store import Store

pytestmark = pytest.mark.rls
ROOT = Path(__file__).resolve().parents[2]


def _settings(database_url: str, tmp_path: Path) -> WorkerSettings:
    return WorkerSettings(
        database_url=database_url,
        supabase_url=None,
        service_role_key=None,
        jwt_secret=None,
        worker_token=None,
        encryption_key=None,
        openai_api_key=None,
        openai_base_url="https://api.openai.com/v1",
        openai_model="gpt-4o-mini",
        resend_api_key=None,
        resend_from=None,
        allow_live_submit=False,
        discover_limit=5,
        prepare_limit=5,
        llm_shortlist=0,
        discover_delay=0,
        prefilter_threshold=0.18,
        session_dir=tmp_path / "sessions",
    )


def test_dry_run_packet_is_private(conn, database_url: str, tmp_path: Path) -> None:
    owner = str(uuid.uuid4())
    other = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email) values (%s, 'owner@example.com'), (%s, 'other@example.com')",
        (owner, other),
    )
    conn.execute(
        """
        update profiles
        set full_name = 'Avery Shah', email = 'avery.shah@example.com',
            phone = '+91-00000-00000', location = 'Bengaluru, India',
            headline = 'Data engineer', onboarding_step = 'done'
        where user_id = %s
        """,
        (owner,),
    )
    conn.execute(
        """
        update preferences
        set titles = '{Data Engineer}', locations = '{Bengaluru}',
            dealbreakers = '{night shift}', max_years_required = 4, min_score = 0.2
        where user_id = %s
        """,
        (owner,),
    )
    experience = [
        {
            "company": "Northwind Analytics",
            "title": "Data Engineer",
            "start": "2022-06",
            "end": "present",
            "location": "Bengaluru, India",
            "bullets": [
                {"text": "Cut nightly ETL from 4 hours to 45 minutes for the analytics warehouse."}
            ],
        }
    ]
    conn.execute(
        """
        insert into profile_facts (
          user_id, skills, experience, projects, education, locked, locked_at, extraction_status
        ) values (
          %s, %s, %s::jsonb, '[]'::jsonb, '[]'::jsonb, true, now(), 'ready'
        )
        """,
        (owner, ["Python", "SQL", "PySpark"], json.dumps(experience)),
    )
    conn.execute(
        """
        insert into answer_bank (user_id, question, normalized, answer)
        values (%s, 'Are you authorized to work in India?', 'are you authorized to work in india', 'Yes')
        """,
        (owner,),
    )
    conn.commit()

    store = Store(conn)
    store.actor()
    job = JobPosting(
        source="greenhouse",
        external_id="8686",
        company="Example Co",
        board="example",
        title="Data Engineer",
        location="Bengaluru, India",
        remote=None,
        url="https://boards.greenhouse.io/example/jobs/8686",
        description="Build pipelines in Python, SQL, and PySpark. 2 years of experience.",
        department="Data",
        posted_at=None,
    )
    assert store.upsert_job(job) == "inserted"
    scored = score_user(store, owner, _settings(database_url, tmp_path))
    assert scored["scored"] >= 1
    match = conn.execute(
        "select label, final_score from user_job_matches where user_id = %s and job_id = %s",
        (owner, job.id),
    ).fetchone()
    assert match is not None
    assert match["label"] in {"strong", "partial", "weak"}
    html = (ROOT / "tests" / "fixtures" / "greenhouse_form.html").read_text(encoding="utf-8")
    settings = _settings(database_url, tmp_path)
    application_id = prepare_application(store, owner, job, settings, html=html)
    assert application_id
    application = store.get_application(owner, application_id)
    assert application is not None
    assert "Northwind Analytics" in application["resume_md"]
    assert "4 hours" in application["resume_md"]
    assert application["validation_ok"] is True
    assert application["status"] == "prepared"
    score_user(store, owner, settings, rescore=True)
    kept = store.get_application(owner, application_id)
    assert kept is not None
    assert kept["status"] == "prepared"

    result = run_apply(store, owner, application_id, settings, mode="dry-run", html=html)
    conn.commit()
    conn.execute("select set_config('jobpilot.actor', '', false)")
    assert result["mode"] == "dry-run"
    assert result["status"] == "needs_you"
    saved = store.get_application(owner, application_id)
    assert saved["apply_result"]["submitted"] is False
    assert saved["apply_result"]["status"] == "needs_answers"
    pending = conn.execute(
        "select question from pending_questions where user_id = %s",
        (owner,),
    ).fetchall()
    assert any("Why do you want" in row["question"] for row in pending)

    conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (other,))
    conn.execute("set local role authenticated")
    hidden = conn.execute("select id from applications").fetchall()
    hidden_matches = conn.execute("select job_id from user_job_matches").fetchall()
    visible_jobs = conn.execute("select id from jobs where id = %s", (job.id,)).fetchall()
    assert hidden == []
    assert hidden_matches == []
    assert len(visible_jobs) == 1
