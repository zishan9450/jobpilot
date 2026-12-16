"""New tables keep the grants RLS needs, including tables created later."""

from __future__ import annotations

import uuid

import pytest

from jobpilot.worker.pipeline import _maybe_auto_apply
from jobpilot.worker.settings import WorkerSettings
from jobpilot.worker.store import Store

pytestmark = pytest.mark.rls


def _privs(conn, table: str, grantee: str) -> set[str]:
    rows = conn.execute(
        """
        select privilege_type
        from information_schema.role_table_grants
        where table_schema = 'public' and table_name = %s and grantee = %s
        """,
        (table, grantee),
    ).fetchall()
    return {row["privilege_type"] for row in rows}


def test_submit_audit_is_readable_and_not_writable(conn) -> None:
    privs = _privs(conn, "submit_audit", "authenticated")
    assert "SELECT" in privs
    assert "INSERT" not in privs
    assert "UPDATE" not in privs
    assert "DELETE" not in privs


def test_standing_answers_are_owned_by_the_user_role(conn) -> None:
    privs = _privs(conn, "standing_answers", "authenticated")
    assert "SELECT" in privs
    assert "DELETE" in privs
    columns = conn.execute(
        """
        select column_name
        from information_schema.column_privileges
        where table_schema = 'public'
          and table_name = 'standing_answers'
          and grantee = 'authenticated'
          and privilege_type in ('INSERT', 'UPDATE')
        """
    ).fetchall()
    writable = {row["column_name"] for row in columns}
    assert "notice_period" in writable
    assert "sensitive_ciphertext" not in writable


def test_future_tables_inherit_authenticated_select(conn) -> None:
    conn.execute("create table public.grant_probe (id int)")
    try:
        conn.execute("set local role authenticated")
        conn.execute("select id from public.grant_probe")
    finally:
        conn.rollback()


def test_auto_submit_off_still_stores_the_hold_reason(conn, database_url: str, tmp_path) -> None:
    user_id = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email) values (%s, 'hold@example.com')",
        (user_id,),
    )
    conn.commit()
    row = conn.execute(
        """
        insert into applications (user_id, company, title, status, validation_ok, source)
        values (%s, 'Example', 'Data Engineer', 'prepared', true, 'pipeline')
        returning id
        """,
        (user_id,),
    ).fetchone()
    settings = WorkerSettings(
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
        discover_limit=1,
        prepare_limit=1,
        llm_shortlist=0,
        discover_delay=0,
        prefilter_threshold=0.18,
        session_dir=tmp_path / "sessions",
    )
    store = Store(conn)
    store.actor()
    _maybe_auto_apply(store, user_id, str(row["id"]), settings)
    saved = conn.execute("select review from applications where id = %s", (row["id"],)).fetchone()
    assert saved["review"]["hold_reason"] == "auto-submit is off"
