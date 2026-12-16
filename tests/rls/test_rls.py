"""Two tenants cannot read each other. The shared job catalog stays readable."""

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
        (user_id, email, json.dumps({"full_name": email.split("@")[0]})),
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


def test_users_only_see_their_own_rows(conn) -> None:
    left = _user(conn, "left@example.com")
    right = _user(conn, "right@example.com")
    with conn.transaction():
        _as(conn, left)
        conn.execute(
            "update profiles set full_name = 'Left Person', headline = 'Data engineer' where user_id = %s",
            (left,),
        )
        conn.execute(
            """
            insert into answer_bank (user_id, question, normalized, answer)
            values (%s, 'Work authorization?', 'work authorization', 'Yes')
            """,
            (left,),
        )
        conn.execute(
            """
            insert into applications (user_id, company, title, status, source)
            values (%s, 'Example Co', 'Data Engineer', 'manual', 'manual')
            """,
            (left,),
        )

    with conn.transaction():
        _as(conn, right)
        profiles = conn.execute("select user_id::text from profiles").fetchall()
        answers = conn.execute("select user_id::text from answer_bank").fetchall()
        applications = conn.execute("select user_id::text from applications").fetchall()
        facts = conn.execute("select user_id::text from profile_facts").fetchall()
        prefs = conn.execute("select user_id::text from preferences").fetchall()
    assert [row["user_id"] for row in profiles] == [right]
    assert answers == []
    assert applications == []
    assert facts == []
    assert [row["user_id"] for row in prefs] == [right]

    with conn.transaction():
        _as(conn, left)
        seen = conn.execute("select company from applications").fetchall()
    assert [row["company"] for row in seen] == ["Example Co"]


def test_user_cannot_write_the_shared_catalog_or_forge_submission(conn) -> None:
    user_id = _user(conn, "writer@example.com")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                """
                insert into jobs (id, source, external_id, company, board, title, content_hash)
                values ('greenhouse:x:1', 'greenhouse', '1', 'X', 'x', 'Role', 'hash')
                """
            )
    conn.rollback()

    conn.execute(
        """
        insert into applications (user_id, company, title, status, source)
        values (%s, 'Example Co', 'Data Engineer', 'prepared', 'pipeline')
        """,
        (user_id,),
    )
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update applications set status = 'submitted' where user_id = %s",
                (user_id,),
            )


def test_enqueue_stamps_the_caller_and_strips_user_id(conn) -> None:
    user_id = _user(conn, "queue@example.com")
    with conn.transaction():
        _as(conn, user_id)
        conn.execute(
            "select enqueue_work('refresh', %s::jsonb, 'refresh-queue-user-1234')",
            (json.dumps({"user_id": "someone-else", "html": "<script>"}),),
        )
    row = conn.execute(
        "select user_id::text, payload from work_queue where idempotency_key = 'refresh-queue-user-1234'"
    ).fetchone()
    assert row["user_id"] == user_id
    assert row["payload"] == {}


def test_jobs_are_visible_to_every_user_but_matches_are_not(conn) -> None:
    left = _user(conn, "match-left@example.com")
    right = _user(conn, "match-right@example.com")
    conn.execute(
        """
        insert into jobs (id, source, external_id, company, board, title, content_hash)
        values ('greenhouse:demo:1', 'greenhouse', '1', 'Demo', 'demo', 'Data Engineer', 'demo-hash')
        """
    )
    conn.execute(
        """
        insert into user_job_matches (user_id, job_id, final_score, label)
        values (%s, 'greenhouse:demo:1', 0.8, 'strong')
        """,
        (left,),
    )
    conn.commit()
    with conn.transaction():
        _as(conn, right)
        jobs = conn.execute("select id from jobs").fetchall()
        matches = conn.execute("select user_id::text from user_job_matches").fetchall()
    assert any(row["id"] == "greenhouse:demo:1" for row in jobs)
    assert matches == []


def test_second_account_cannot_read_secrets(conn) -> None:
    left = _user(conn, "secret-left@example.com")
    right = _user(conn, "secret-right@example.com")
    conn.execute(
        "insert into user_secrets (user_id, openai_key_ciphertext, key_hint) values (%s, 'cipher', '…1234')",
        (left,),
    )
    conn.commit()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, right)
            conn.execute("select key_hint from user_secrets")
