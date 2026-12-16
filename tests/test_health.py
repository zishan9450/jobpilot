"""A database outage is a degraded health check, not an unhandled 500."""

from __future__ import annotations

from pathlib import Path

from fastapi.responses import JSONResponse

from jobpilot.worker import app as worker_app
from jobpilot.worker.settings import WorkerSettings


def _settings() -> WorkerSettings:
    return WorkerSettings(
        database_url="postgresql://example",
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
        discover_limit=1,
        prepare_limit=1,
        llm_shortlist=0,
        discover_delay=0,
        prefilter_threshold=0.18,
        session_dir=Path("/tmp/jobpilot-sessions"),
    )


def test_health_reports_a_database_outage(monkeypatch) -> None:
    def fail(_url: str):
        raise RuntimeError("database down")

    monkeypatch.setattr(worker_app, "connect", fail)
    worker_app.app.state.settings = _settings()
    response = worker_app.health()
    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    assert b"unavailable" in response.body
    assert b"database down" not in response.body


def test_health_ok_when_the_database_answers(monkeypatch) -> None:
    class Conn:
        def execute(self, _sql: str):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(worker_app, "connect", lambda _url: Conn())
    worker_app.app.state.settings = _settings()
    assert worker_app.health() == {"ok": True, "database": "ok"}
