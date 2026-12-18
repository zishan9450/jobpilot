"""Deleting a copilot sticks, and linked applications and matches are kept."""

from __future__ import annotations

import json
import uuid

import psycopg
import pytest

pytestmark = pytest.mark.rls


def _user(conn, email: str) -> str:
    user_id = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email, raw_user_meta_data) values (%s, %s, %s::jsonb)",
        (user_id, email, json.dumps({"full_name": "Avery"})),
    )
    conn.commit()
    return user_id


def _as(conn, user_id: str) -> None:
    conn.execute("select set_config('jobpilot.actor', '', false)")
    conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_id,))
    conn.execute(
        "select set_config('request.jwt.claims', %s, true)",
        (json.dumps({"sub": user_id, "role": "authenticated"}),),
    )
    conn.execute("set local role authenticated")


def test_last_copilot_delete_sticks_and_clears_links(conn) -> None:
    user_id = _user(conn, "copilot-delete@example.com")
    conn.execute(
        "update profiles set onboarding_step = 'done', phone = '555' where user_id = %s",
        (user_id,),
    )
    conn.execute(
        """
        update preferences
        set titles = %s, locations = %s, remote = 'onsite'
        where user_id = %s
        """,
        (["Data Engineer"], ["Pune"], user_id),
    )
    conn.commit()

    with conn.transaction():
        _as(conn, user_id)
        first = conn.execute("select ensure_default_copilot() as id").fetchone()
        second = conn.execute("select ensure_default_copilot() as id").fetchone()
    assert first is not None and second is not None
    assert first["id"] == second["id"]
    assert first["id"] is not None
    copilot_id = first["id"]

    conn.execute("update profiles set default_copilot_seeded = false where user_id = %s", (user_id,))
    conn.commit()
    with conn.transaction():
        _as(conn, user_id)
        again = conn.execute("select ensure_default_copilot() as id").fetchone()
    assert again is not None
    assert again["id"] == copilot_id
    assert int(conn.execute("select count(*) as n from copilots where user_id = %s", (user_id,)).fetchone()["n"]) == 1

    seeded = conn.execute(
        "select name, status from copilots where id = %s",
        (copilot_id,),
    ).fetchone()
    flag = conn.execute(
        "select default_copilot_seeded from profiles where user_id = %s",
        (user_id,),
    ).fetchone()
    assert seeded is not None and flag is not None
    assert seeded["name"] == "Data Engineer Copilot"
    assert seeded["status"] == "active"
    assert flag["default_copilot_seeded"] is True

    job_id = f"greenhouse:copilot-delete:{uuid.uuid4()}"
    conn.execute(
        """
        insert into jobs (id, source, external_id, company, board, title, content_hash)
        values (%s, 'greenhouse', %s, 'Demo', 'demo', 'Data Engineer', %s)
        """,
        (job_id, str(uuid.uuid4()), str(uuid.uuid4())),
    )
    conn.execute(
        """
        insert into applications (user_id, company, title, status, source, copilot_id)
        values (%s, 'Example', 'Data Engineer', 'prepared', 'pipeline', %s)
        """,
        (user_id, copilot_id),
    )
    conn.execute(
        """
        insert into user_job_matches (user_id, job_id, final_score, label, copilot_id)
        values (%s, %s, 0.8, 'strong', %s)
        """,
        (user_id, job_id, copilot_id),
    )
    conn.commit()

    with conn.transaction():
        _as(conn, user_id)
        conn.execute("delete from copilots where id = %s", (copilot_id,))
        after = conn.execute("select ensure_default_copilot() as id").fetchone()
    assert after is not None
    assert after["id"] is None
    assert int(conn.execute("select count(*) as n from copilots where user_id = %s", (user_id,)).fetchone()["n"]) == 0
    application = conn.execute("select id, copilot_id from applications where user_id = %s", (user_id,)).fetchone()
    match = conn.execute("select copilot_id from user_job_matches where user_id = %s", (user_id,)).fetchone()
    still_seeded = conn.execute(
        "select default_copilot_seeded from profiles where user_id = %s",
        (user_id,),
    ).fetchone()
    assert application is not None and match is not None and still_seeded is not None
    assert application["copilot_id"] is None
    assert match["copilot_id"] is None
    assert still_seeded["default_copilot_seeded"] is True


def test_signed_in_user_cannot_retarget_copilot_id(conn) -> None:
    user_id = _user(conn, "copilot-guard@example.com")
    copilot_id = conn.execute(
        """
        insert into copilots (user_id, name, status)
        values (%s, 'Data Engineer Copilot', 'active')
        returning id
        """,
        (user_id,),
    ).fetchone()["id"]
    conn.execute(
        """
        insert into applications (user_id, company, title, status, source, copilot_id)
        values (%s, 'Example', 'Data Engineer', 'prepared', 'pipeline', %s)
        """,
        (user_id, copilot_id),
    )
    conn.commit()
    conn.execute("grant update (copilot_id) on public.applications to authenticated")
    try:
        with pytest.raises(psycopg.errors.RaiseException, match="cannot change worker-owned application fields"):
            with conn.transaction():
                _as(conn, user_id)
                conn.execute("update applications set copilot_id = null where user_id = %s", (user_id,))
    finally:
        conn.execute("revoke update (copilot_id) on public.applications from authenticated")


def test_seed_helper_is_not_executable_by_a_signed_in_user(conn) -> None:
    user_id = _user(conn, "copilot-seed-lock@example.com")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute("select seed_default_copilot_for(%s)", (user_id,))
