"""The web queue kinds must be allowed in SQL and handled by the worker."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _web_kinds() -> set[str]:
    kinds: set[str] = set()
    for path in (ROOT / "apps" / "web").rglob("*.tsx"):
        text = path.read_text(encoding="utf-8")
        kinds.update(re.findall(r'enqueueWork\(\s*"([a-z_]+)"', text))
    return kinds


def _sql_allowlist() -> set[str]:
    allowed: set[str] = set()
    for path in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        found = re.findall(r"allowed text\[\] := array\[(.*?)\]", text, flags=re.S)
        if found:
            allowed = set(re.findall(r"'([a-z_]+)'", found[-1]))
    return allowed


def _worker_kinds() -> set[str]:
    text = (ROOT / "src" / "jobpilot" / "worker" / "queue.py").read_text(encoding="utf-8")
    return set(re.findall(r'kind == "([a-z_]+)"', text))


def test_web_enqueue_kinds_are_allowed_and_dispatched() -> None:
    web = _web_kinds()
    assert web
    missing = web - _sql_allowlist()
    unhandled = web - _worker_kinds()
    assert not missing, f"web kinds missing from enqueue_work: {sorted(missing)}"
    assert not unhandled, f"web kinds the worker does not dispatch: {sorted(unhandled)}"
