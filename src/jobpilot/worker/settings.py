"""Worker configuration. Secrets come from the environment only."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _optional_int(name: str) -> int | None:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return None
    return int(raw)


def platform_token_cap(stored: int, override: int | None) -> int:
    """MONTHLY_TOKEN_CAP overrides the per-user row. Unset keeps the stored cap."""
    if override is not None:
        return override
    return stored


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    supabase_url: str | None
    service_role_key: str | None
    jwt_secret: str | None
    worker_token: str | None
    encryption_key: str | None
    openai_api_key: str | None
    openai_base_url: str
    openai_model: str
    resend_api_key: str | None
    resend_from: str | None
    allow_live_submit: bool
    discover_limit: int
    prepare_limit: int
    llm_shortlist: int
    discover_delay: float
    prefilter_threshold: float
    user_agent: str = "jobpilot/0.1 (multi-tenant job search)"
    session_dir: Path = Path("data/sessions")
    monthly_token_cap: int | None = None


def load_worker_settings() -> WorkerSettings:
    load_dotenv(Path(".env"), override=False)
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required for the worker")
    return WorkerSettings(
        database_url=database_url,
        supabase_url=(os.environ.get("SUPABASE_URL") or "").strip() or None,
        service_role_key=(os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip() or None,
        jwt_secret=(os.environ.get("SUPABASE_JWT_SECRET") or "").strip() or None,
        worker_token=(os.environ.get("WORKER_TOKEN") or "").strip() or None,
        encryption_key=(os.environ.get("APP_ENCRYPTION_KEY") or "").strip() or None,
        openai_api_key=(os.environ.get("OPENAI_API_KEY") or "").strip() or None,
        openai_base_url=(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip(),
        openai_model=(os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip(),
        resend_api_key=(os.environ.get("RESEND_API_KEY") or "").strip() or None,
        resend_from=(os.environ.get("RESEND_FROM") or "").strip() or None,
        allow_live_submit=_flag("JOBPILOT_ALLOW_LIVE_SUBMIT", False),
        discover_limit=_int("DISCOVER_LIMIT", 80),
        prepare_limit=_int("PREPARE_LIMIT", 24),
        llm_shortlist=_int("LLM_SHORTLIST", 15),
        discover_delay=float(os.environ.get("DISCOVER_DELAY_SECONDS") or 0.5),
        prefilter_threshold=float(os.environ.get("PREFILTER_THRESHOLD") or 0.18),
        monthly_token_cap=_optional_int("MONTHLY_TOKEN_CAP"),
    )
