"""Min-label default, re-evaluation scheduling, and the daily stats view."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from jobpilot.worker.reeval import schedule_reevaluations
from jobpilot.worker.store import Store

pytestmark = pytest.mark.rls


def _user(conn, email: str) -> str:
    user_id = str(uuid.uuid4())
    conn.execute("insert into auth.users (id, email) values (%s, %s)", (user_id, email))
    conn.commit()
    return user_id


def _as(conn, user_id: str) -> None:
    conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_id,))
    conn.execute(
        "select set_config('request.jwt.claims', %s, true)",
        ('{"sub": "%s", "role": "authenticated"}' % user_id,),
    )
    conn.execute("set local role authenticated")


def test_new_preferences_default_to_partial_and_kolkata(conn) -> None:
    user_id = _user(conn, "scale@example.com")
    row = conn.execute(
        """
        select auto_submit_min_label, timezone, auto_submit_strong_only
        from preferences where user_id = %s
        """,
        (user_id,),
    ).fetchone()
    assert row["auto_submit_min_label"] == "partial"
    assert row["timezone"] == "Asia/Kolkata"
    assert row["auto_submit_strong_only"] is False


def _backdate(conn, application_id: str, when: datetime) -> None:
    """The guard trigger stamps updated_at. Tests need a stale row."""
    conn.execute("alter table applications disable trigger applications_guard")
    conn.execute("update applications set updated_at = %s where id = %s", (when, application_id))
    conn.execute("alter table applications enable trigger applications_guard")
    conn.commit()


def test_reeval_enqueue_is_idempotent_and_stops_at_three(conn) -> None:
    user_id = _user(conn, "reeval@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    stale = datetime.now(timezone.utc) - timedelta(hours=5)
    row = conn.execute(
        """
        insert into applications (user_id, company, title, status)
        values (%s, 'Held Co', 'Data Engineer', 'needs_you')
        returning id
        """,
        (user_id,),
    ).fetchone()
    application_id = str(row["id"])
    conn.commit()
    _backdate(conn, application_id, stale)
    store = Store(conn)
    store.actor()
    assert schedule_reevaluations(store) == 1
    assert schedule_reevaluations(store) == 0
    queued = conn.execute(
        """
        select count(*) as n from work_queue
        where user_id = %s and idempotency_key = %s and status = 'queued'
        """,
        (user_id, f"reeval:{application_id}:1"),
    ).fetchone()["n"]
    assert queued == 1
    for attempt in (1, 2):
        conn.execute(
            """
            update work_queue
            set status = 'done', updated_at = %s
            where user_id = %s and idempotency_key = %s
            """,
            (stale, user_id, f"reeval:{application_id}:{attempt}"),
        )
        conn.commit()
        assert schedule_reevaluations(store) == 1
    conn.execute(
        """
        update work_queue
        set status = 'done', updated_at = %s
        where user_id = %s and idempotency_key = %s
        """,
        (stale, user_id, f"reeval:{application_id}:3"),
    )
    conn.commit()
    before = conn.execute(
        "select count(*) as n from work_queue where user_id = %s and kind = 'evaluate_application'",
        (user_id,),
    ).fetchone()["n"]
    assert schedule_reevaluations(store) == 0
    after = conn.execute(
        "select count(*) as n from work_queue where user_id = %s and kind = 'evaluate_application'",
        (user_id,),
    ).fetchone()["n"]
    assert after == before
    assert before == 3


def test_embedding_update_does_not_reset_reeval_attempts(conn) -> None:
    user_id = _user(conn, "embed-reeval@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    conn.execute(
        """
        insert into profile_facts (
          user_id, skills, experience, projects, education, locked, locked_at, extraction_status
        ) values (
          %s, '{Python}', '[]'::jsonb, '[]'::jsonb, '[]'::jsonb, true, now(), 'ready'
        )
        """,
        (user_id,),
    )
    stale = datetime.now(timezone.utc) - timedelta(hours=5)
    row = conn.execute(
        """
        insert into applications (user_id, company, title, status)
        values (%s, 'Held Co', 'Data Engineer', 'needs_you')
        returning id
        """,
        (user_id,),
    ).fetchone()
    application_id = str(row["id"])
    conn.commit()
    _backdate(conn, application_id, stale)
    store = Store(conn)
    store.actor()
    for attempt in (1, 2, 3):
        assert schedule_reevaluations(store) == 1
        conn.execute(
            """
            update work_queue
            set status = 'done', updated_at = %s
            where user_id = %s and idempotency_key = %s
            """,
            (stale, user_id, f"reeval:{application_id}:{attempt}"),
        )
        conn.commit()
    before = conn.execute(
        "select updated_at from profile_facts where user_id = %s",
        (user_id,),
    ).fetchone()["updated_at"]
    vector = "[" + ",".join(["0.01"] * 256) + "]"
    conn.execute(
        "update profile_facts set embedding = %s::vector where user_id = %s and locked",
        (vector, user_id),
    )
    conn.commit()
    after = conn.execute(
        "select updated_at from profile_facts where user_id = %s",
        (user_id,),
    ).fetchone()["updated_at"]
    assert after == before
    assert schedule_reevaluations(store) == 0
    conn.execute(
        "update profile_facts set skills = '{Python,SQL}' where user_id = %s and locked",
        (user_id,),
    )
    conn.commit()
    assert schedule_reevaluations(store) == 1


def test_timer_reeval_skips_captcha_and_empty_form_holds(conn) -> None:
    user_id = _user(conn, "hold-reeval@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    stale = datetime.now(timezone.utc) - timedelta(hours=5)
    ids = []
    for reason in (
        "captcha detected",
        "the application form had no fields, so auto-submit is blocked",
        "unanswered required field",
    ):
        row = conn.execute(
            """
            insert into applications (user_id, company, title, status, notes, review)
            values (%s, 'Held Co', 'Data Engineer', 'needs_you', %s, %s::jsonb)
            returning id
            """,
            (user_id, reason, '{"hold_reason": "%s"}' % reason),
        ).fetchone()
        ids.append(str(row["id"]))
        conn.commit()
        _backdate(conn, str(row["id"]), stale)
    store = Store(conn)
    store.actor()
    queued = schedule_reevaluations(store)
    assert queued == 1
    keys = [
        item["idempotency_key"]
        for item in conn.execute(
            "select idempotency_key from work_queue where user_id = %s and kind = 'evaluate_application'",
            (user_id,),
        ).fetchall()
    ]
    assert keys == [f"reeval:{ids[2]}:1"]


def test_daily_pipeline_stats_counts_only_confirmed_submits(conn) -> None:
    user_id = _user(conn, "stats-submit@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    conn.execute(
        """
        insert into applications (user_id, company, title, status, source, submitted_at)
        values
          (%s, 'A', 'Role', 'submitted', 'pipeline', now()),
          (%s, 'B', 'Role', 'submit_unconfirmed', 'pipeline', now())
        """,
        (user_id, user_id),
    )
    conn.commit()
    conn.execute("set role service_role")
    row = conn.execute(
        "select submitted from daily_pipeline_stats where user_id = %s",
        (user_id,),
    ).fetchone()
    conn.execute("reset role")
    assert row is not None
    assert int(row["submitted"]) == 1


def test_daily_pipeline_stats_is_service_role_only(conn) -> None:
    columns = [
        row["column_name"]
        for row in conn.execute(
            """
            select column_name
            from information_schema.columns
            where table_schema = 'public' and table_name = 'daily_pipeline_stats'
            order by ordinal_position
            """
        ).fetchall()
    ]
    assert columns == [
        "day",
        "user_id",
        "discovered",
        "scored",
        "matched_strong",
        "matched_partial",
        "matched_reject",
        "matched_other",
        "matched_by_label",
        "prepared",
        "submitted",
        "held",
        "held_by_reason",
    ]
    conn.execute("set role service_role")
    conn.execute(
        "select day, discovered, scored, matched_by_label, held_by_reason from daily_pipeline_stats"
    ).fetchall()
    conn.execute("reset role")
    user_id = _user(conn, "stats@example.com")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute("select * from daily_pipeline_stats")
