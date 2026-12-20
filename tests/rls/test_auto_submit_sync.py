"""Auto-submit on preferences must be able to match copilot apply_mode."""

from __future__ import annotations

import json
import uuid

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


def test_default_copilot_follows_auto_submit_preference(conn) -> None:
    user_id = _user(conn, "auto-submit-seed@example.com")
    conn.execute(
        "update profiles set onboarding_step = 'done' where user_id = %s",
        (user_id,),
    )
    conn.execute(
        "update preferences set auto_submit = true, titles = %s where user_id = %s",
        (["Data Engineer"], user_id),
    )
    conn.commit()

    with conn.transaction():
        _as(conn, user_id)
        seeded = conn.execute("select ensure_default_copilot() as id").fetchone()
    assert seeded is not None and seeded["id"] is not None
    row = conn.execute(
        "select apply_mode from copilots where id = %s",
        (seeded["id"],),
    ).fetchone()
    assert row is not None
    assert row["apply_mode"] == "full_auto"


def test_owner_can_sync_apply_mode_with_auto_submit(conn) -> None:
    user_id = _user(conn, "auto-submit-sync@example.com")
    conn.execute(
        "update profiles set onboarding_step = 'done' where user_id = %s",
        (user_id,),
    )
    conn.commit()
    with conn.transaction():
        _as(conn, user_id)
        seeded = conn.execute("select ensure_default_copilot() as id").fetchone()
    assert seeded is not None
    mode = conn.execute("select apply_mode from copilots where id = %s", (seeded["id"],)).fetchone()
    assert mode is not None
    assert mode["apply_mode"] == "manual_review"

    with conn.transaction():
        _as(conn, user_id)
        conn.execute("update preferences set auto_submit = true where user_id = %s", (user_id,))
        conn.execute(
            "update copilots set apply_mode = 'full_auto' where user_id = %s and status = 'active'",
            (user_id,),
        )
    synced = conn.execute(
        "select apply_mode from copilots where user_id = %s",
        (user_id,),
    ).fetchone()
    pref = conn.execute(
        "select auto_submit from preferences where user_id = %s",
        (user_id,),
    ).fetchone()
    assert synced is not None and pref is not None
    assert pref["auto_submit"] is True
    assert synced["apply_mode"] == "full_auto"
