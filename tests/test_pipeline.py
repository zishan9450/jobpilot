from __future__ import annotations

import json
from pathlib import Path

from jobpilot.cli import main
from jobpilot.config import load_settings
from jobpilot.db import Database
from jobpilot.discover.pipeline import discover
from jobpilot.profile import load_profile
from jobpilot.score.rank import score_jobs
from jobpilot.tailor.facts import audit_resume
from jobpilot.tailor.pipeline import tailor_jobs
from jobpilot.track.report import write_report

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class _MapClient:
    def __init__(self, mapping: dict[str, object]) -> None:
        self.mapping = mapping

    def get_json(self, url: str) -> object:
        return self.mapping[url]

    def get_text(self, url: str) -> str:
        return json.dumps(self.mapping[url])

    def close(self) -> None:
        return None


def _settings(tmp_path: Path):
    config = tmp_path / "jobpilot.yaml"
    config.write_text(
        f"""
profile: {ROOT / "config" / "profile.example.yaml"}
answers: {ROOT / "config" / "answers.example.yaml"}
database: {tmp_path / "jobs.db"}
discover:
  delay_seconds: 0
  companies:
    - name: Example Co
      ats: greenhouse
      board: example
score:
  provider: none
  prefilter_threshold: 0.18
apply:
  mode: dry-run
  max_per_run: 1
  storage_state_dir: {tmp_path / "sessions"}
track:
  report: {tmp_path / "report.html"}
tailor:
  output_dir: {tmp_path / "tailored"}
""",
        encoding="utf-8",
    )
    return load_settings(str(config))


def test_local_pipeline_discovers_scores_tailors_and_dry_runs(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    board = json.loads((FIXTURES / "greenhouse_board.json").read_text(encoding="utf-8"))
    client = _MapClient(
        {"https://boards-api.greenhouse.io/v1/boards/example/jobs?content=true": board}
    )
    db = Database(settings.database)
    stats = discover(settings, db, client=client)
    assert stats.inserted == 2
    profile = load_profile(settings.profile_path)
    scored = score_jobs(settings, db, profile, limit=10, use_llm=False)
    assert scored.scored == 2
    tailored = tailor_jobs(
        settings, db, profile, job_id=None, min_score=0, limit=5, strict=False, use_llm=False
    )
    assert tailored.written >= 1
    resume = next((tmp_path / "tailored").rglob("resume.md"))
    assert audit_resume(resume.read_text(encoding="utf-8"), profile) == []
    report = write_report(db, settings.report_path)
    assert "Data Engineer" in report.read_text(encoding="utf-8")
    db.close()

    code = main(
        [
            "--config",
            str(tmp_path / "jobpilot.yaml"),
            "apply",
            "--fixture",
            str(FIXTURES / "greenhouse_form.html"),
            "--url",
            "https://boards.greenhouse.io/example/jobs/101",
            "--company",
            "Example Co",
            "--title",
            "Data Engineer",
        ]
    )
    assert code == 0
    review = next((tmp_path / "reviews").glob("*.json"))
    payload = json.loads(review.read_text(encoding="utf-8"))
    assert payload["will_submit"] is False
    assert payload["status"] == "needs_answers"
    assert payload["human_challenge"] is None
    assert any(field["selector"] == "#first_name" and field["value"] == "Avery" for field in payload["fields"])
    assert any(action["action"] == "submit" for action in payload["actions"]) is False


def test_cli_refuses_submit_without_the_phrase(tmp_path: Path) -> None:
    _settings(tmp_path)
    code = main(
        [
            "--config",
            str(tmp_path / "jobpilot.yaml"),
            "apply",
            "--fixture",
            str(FIXTURES / "greenhouse_form.html"),
            "--mode",
            "submit",
            "--confirm",
            "please",
        ]
    )
    assert code == 2


def test_cli_enforces_the_daily_submit_cap(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    db = Database(settings.database)
    from jobpilot.db import utc_now
    from jobpilot.models import JobPosting

    job = JobPosting(
        source="fixture",
        external_id="already",
        company="Example Co",
        board="fixture",
        title="Data Engineer",
        location="",
        remote=None,
        url="https://boards.greenhouse.io/example/jobs/1",
        description="",
        department="",
        posted_at=None,
    )
    db.upsert_job(job)
    db.conn.execute(
        """
        INSERT INTO applications (job_id, status, ats, notes, resume_path, review_path, submitted_at, updated_at)
        VALUES (?, 'submitted', 'greenhouse', '', '', '', ?, ?)
        """,
        (job.id, utc_now(), utc_now()),
    )
    db.conn.commit()
    db.close()
    code = main(
        [
            "--config",
            str(tmp_path / "jobpilot.yaml"),
            "apply",
            "--fixture",
            str(FIXTURES / "greenhouse_form.html"),
            "--mode",
            "submit",
            "--confirm",
            "SUBMIT",
        ]
    )
    assert code == 2
