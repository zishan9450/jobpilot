from __future__ import annotations

from pathlib import Path

from jobpilot.db import Database
from jobpilot.models import ApplicationRecord, JobPosting
from jobpilot.track.gmail import MailMessage, classify_email, ingest_messages, next_status
from jobpilot.track.report import render_report


def test_classifier_priority() -> None:
    assert classify_email("Update", "Unfortunately we will not be moving forward") == "rejection"
    assert classify_email("Update", "We are pleased to offer you the role") == "offer"
    assert classify_email("Hello", "Can you share your availability for a phone screen?") == "interview"
    assert classify_email("Thanks", "Thanks for applying to the data engineer role") == "recruiter"
    assert classify_email("Digest", "Your weekly newsletter") == "other"
    assert (
        classify_email("Update", "Unfortunately we cannot move forward with an offer")
        == "rejection"
    )


def test_status_does_not_regress() -> None:
    assert next_status("dry_run", "interview") == "interview"
    assert next_status("interview", "rejection") == "rejected"
    assert next_status("offer", "rejection") is None
    assert next_status("discovered", "recruiter") is None
    assert next_status("submitted", "recruiter") is None


def test_ingest_updates_only_eligible_applications(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    job = JobPosting(
        source="greenhouse",
        external_id="1",
        company="Northwind Analytics",
        board="example",
        title="Data Engineer",
        location="Bengaluru",
        remote=None,
        url="https://example.com/jobs/1",
        description="",
        department="",
        posted_at=None,
    )
    db.upsert_job(job)
    db.upsert_application(
        ApplicationRecord(job.id, "submitted", "greenhouse", "", "", "")
    )
    updated = ingest_messages(
        db,
        [job],
        [MailMessage("m1", "Northwind Analytics interview", "Please share your availability", "1")],
    )
    assert updated == 1
    status = db.conn.execute("SELECT status FROM applications WHERE job_id = ?", (job.id,)).fetchone()
    assert status["status"] == "interview"
    db.close()


def test_report_escapes_markup(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    job = JobPosting(
        source="greenhouse",
        external_id="1",
        company="<script>alert(1)</script>",
        board="example",
        title="Data Engineer",
        location="Remote",
        remote=True,
        url="https://example.com/jobs/1",
        description="",
        department="",
        posted_at=None,
    )
    db.upsert_job(job)
    html = render_report(db)
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    db.close()
