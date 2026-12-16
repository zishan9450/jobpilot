"""Apply the Supabase migrations to a throwaway Postgres database."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _require_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    if os.environ.get("REQUIRE_DATABASE") == "1":
        pytest.fail("DATABASE_URL is required")
    pytest.skip("DATABASE_URL not set")
    return ""


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _require_url()
    reset = """
    drop schema if exists public cascade;
    drop schema if exists auth cascade;
    create schema public;
    grant all on schema public to public;
    """
    subprocess.run(["psql", url, "-v", "ON_ERROR_STOP=1", "-c", reset], check=True)
    files = [ROOT / "supabase" / "tests" / "bootstrap.sql"]
    files.extend(sorted((ROOT / "supabase" / "migrations").glob("*.sql")))
    for path in files:
        subprocess.run(["psql", url, "-v", "ON_ERROR_STOP=1", "-f", str(path)], check=True)
    return url


@pytest.fixture
def conn(database_url: str):
    import psycopg
    from psycopg.rows import dict_row

    connection = psycopg.connect(database_url, row_factory=dict_row)
    yield connection
    connection.rollback()
    connection.execute("reset role")
    connection.execute("select set_config('jobpilot.actor', '', false)")
    connection.execute("select set_config('jobpilot.deleting_account', '1', true)")
    connection.execute("delete from auth.users")
    connection.execute("delete from jobs")
    connection.execute("delete from work_queue")
    connection.commit()
    connection.close()
