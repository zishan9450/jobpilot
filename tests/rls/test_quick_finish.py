"""Extension tokens stay on the owner, and Quick-Finish can mark a pipeline row submitted."""

from __future__ import annotations

import hashlib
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


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def test_users_only_manage_their_own_extension_tokens(conn) -> None:
    left = _user(conn, "left-ext@example.com")
    right = _user(conn, "right-ext@example.com")
    token_hash = _hash("jp_ext_left")
    with conn.transaction():
        _as(conn, left)
        conn.execute(
            "insert into extension_tokens (user_id, name, token_hash) values (%s, 'Chrome', %s)",
            (left, token_hash),
        )
    with conn.transaction():
        _as(conn, right)
        seen = conn.execute("select id from extension_tokens").fetchall()
        assert seen == []
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select token_hash from extension_tokens")
    with conn.transaction():
        _as(conn, left)
        rows = conn.execute("select name from extension_tokens").fetchall()
    assert [row["name"] for row in rows] == ["Chrome"]


def test_extension_queue_and_complete_use_the_token_hash(conn) -> None:
    user_id = _user(conn, "queue-ext@example.com")
    token = "jp_ext_queue"
    token_hash = _hash(token)
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    conn.execute(
        """
        insert into applications (user_id, company, title, url, status, ats, source, review, notes)
        values (
          %s, 'Notion', 'Engineer', 'https://jobs.ashbyhq.com/notion/abc',
          'needs_you', 'ashby', 'pipeline',
          '{"hold_reason":"captcha detected","human_challenge":"captcha"}'::jsonb,
          'captcha detected'
        )
        """,
        (user_id,),
    )
    conn.execute(
        "insert into extension_tokens (user_id, name, token_hash) values (%s, 'Chrome', %s)",
        (user_id, token_hash),
    )
    conn.commit()

    with conn.transaction():
        conn.execute("set local role anon")
        queue = conn.execute("select public.extension_queue(%s) as payload", (token_hash,)).fetchone()["payload"]
    assert queue["counts"]["captcha"] == 1
    assert queue["items"][0]["hold_reason"] == "captcha"
    assert queue["items"][0]["apply_url"].endswith("/application")
    application_id = queue["items"][0]["id"]

    with conn.transaction():
        conn.execute("set local role anon")
        done = conn.execute(
            "select public.complete_quick_finish(%s, 'submitted', 'from chrome', '', %s) as payload",
            (application_id, token_hash),
        ).fetchone()["payload"]
    assert done["status"] == "submitted"
    saved = conn.execute(
        "select status, submitted_at is not null as stamped from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert saved["status"] == "submitted"
    assert saved["stamped"] is True
    audit = conn.execute(
        "select outcome, confirmation from submit_audit where application_id = %s",
        (application_id,),
    ).fetchone()
    assert audit["outcome"] == "submitted"


def test_enqueue_apply_evaluations_skips_captcha_holds(conn) -> None:
    user_id = _user(conn, "eval-captcha@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    conn.execute(
        """
        insert into applications (user_id, company, title, status, notes, review) values
          (%s, 'Held', 'Role', 'needs_you', 'captcha detected', '{"hold_reason":"captcha detected"}'::jsonb),
          (%s, 'Ready', 'Role', 'prepared', '', '{}'::jsonb)
        """,
        (user_id, user_id),
    )
    conn.commit()
    with conn.transaction():
        _as(conn, user_id)
        queued = conn.execute("select public.enqueue_apply_evaluations() as n").fetchone()["n"]
    assert queued == 1
