"""Submit-claim casts, new preference defaults, and idempotent re-evaluation."""

from __future__ import annotations

import uuid

import psycopg
import pytest

from jobpilot.worker.store import Store

pytestmark = pytest.mark.rls


def _user(conn, email: str) -> str:
    user_id = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email) values (%s, %s)",
        (user_id, email),
    )
    conn.commit()
    return user_id


def _as(conn, user_id: str) -> None:
    conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_id,))
    conn.execute(
        "select set_config('request.jwt.claims', %s, true)",
        ('{"sub": "%s", "role": "authenticated"}' % user_id,),
    )
    conn.execute("set local role authenticated")


def test_new_user_submit_floor_is_065(conn) -> None:
    user_id = _user(conn, "floor@example.com")
    row = conn.execute(
        """
        select auto_submit_min_score, auto_submit_strong_only, auto_submit_allow_llm_answers
        from preferences where user_id = %s
        """,
        (user_id,),
    ).fetchone()
    assert float(row["auto_submit_min_score"]) == 0.65
    assert row["auto_submit_strong_only"] is False
    assert row["auto_submit_allow_llm_answers"] is True


def test_submit_claim_uses_a_typed_parameter(conn) -> None:
    user_id = _user(conn, "claim@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    row = conn.execute(
        """
        insert into applications (user_id, company, title, status)
        values (%s, 'Example', 'Data Engineer', 'prepared')
        returning id
        """,
        (user_id,),
    ).fetchone()
    application_id = str(row["id"])
    conn.commit()

    with pytest.raises(psycopg.errors.IndeterminateDatatype):
        conn.execute(
            """
            update applications
            set review = coalesce(review, '{}'::jsonb) || jsonb_build_object('submit_claim', %s)
            where id = %s
            """,
            ("untyped-claim", application_id),
        )
    conn.rollback()

    store = Store(conn)
    store.actor()
    assert store.claim_submit(user_id, application_id, "typed-claim") is True
    assert store.claim_submit(user_id, application_id, "second") is False
    saved = conn.execute(
        "select review->>'submit_claim' as claim from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert saved["claim"] == "typed-claim"
    store.enqueue("discover", None, {}, "discover:typed-null-user")
    conn.commit()


def test_apply_evaluations_are_idempotent_per_application(conn) -> None:
    user_id = _user(conn, "eval@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    conn.execute(
        """
        insert into applications (user_id, company, title, status) values
          (%s, 'Held', 'Role', 'needs_you'),
          (%s, 'Ready', 'Role', 'prepared'),
          (%s, 'Sent', 'Role', 'submitted')
        """,
        (user_id, user_id, user_id),
    )
    conn.commit()

    with conn.transaction():
        _as(conn, user_id)
        first = conn.execute("select public.enqueue_apply_evaluations() as n").fetchone()["n"]
        second = conn.execute("select public.enqueue_apply_evaluations() as n").fetchone()["n"]
    assert first == 2
    assert second == 0
    active = conn.execute(
        """
        select count(*) as n from work_queue
        where user_id = %s and kind = 'evaluate_application' and status = 'queued'
        """,
        (user_id,),
    ).fetchone()["n"]
    assert active == 2

    conn.execute(
        """
        update work_queue set status = 'done'
        where user_id = %s and kind = 'evaluate_application'
        """,
        (user_id,),
    )
    conn.commit()
    with conn.transaction():
        _as(conn, user_id)
        third = conn.execute("select public.enqueue_apply_evaluations() as n").fetchone()["n"]
    assert third == 2
    queued_again = conn.execute(
        """
        select count(*) as n from work_queue
        where user_id = %s and kind = 'evaluate_application' and status = 'queued'
        """,
        (user_id,),
    ).fetchone()["n"]
    assert queued_again == 2
