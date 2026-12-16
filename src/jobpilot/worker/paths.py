"""Storage paths the worker may download with the service-role key."""

from __future__ import annotations

import re
from urllib.parse import quote

_RESUME_PATH = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"/[A-Za-z0-9][A-Za-z0-9._-]*$",
    re.IGNORECASE,
)


def safe_resume_path(user_id: str, storage_path: str) -> str:
    """Accept only `{user id}/{one file name}`.

    The old check was a prefix match, so `{user}/../../other/file` passed and
    the service-role download would follow it.
    """
    if not isinstance(user_id, str) or not isinstance(storage_path, str):
        raise ValueError("unsafe resume path")
    if storage_path != storage_path.strip():
        raise ValueError("unsafe resume path")
    if any(ord(char) < 32 for char in storage_path):
        raise ValueError("unsafe resume path")
    if ".." in storage_path or "\\" in storage_path or "%" in storage_path or "//" in storage_path:
        raise ValueError("unsafe resume path")
    if not _RESUME_PATH.fullmatch(storage_path):
        raise ValueError("unsafe resume path")
    owner, _, name = storage_path.partition("/")
    if owner.casefold() != str(user_id).casefold() or not name or name in {".", ".."}:
        raise ValueError("unsafe resume path")
    return storage_path


def quote_storage_path(storage_path: str) -> str:
    return "/".join(quote(part, safe="") for part in storage_path.split("/"))
