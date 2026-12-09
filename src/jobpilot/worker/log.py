"""JSON logs on stdout. Secret-looking fields are dropped."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

_SECRET = ("key", "token", "secret", "password", "authorization", "ciphertext", "api_key")


def log_event(event: str, **fields: Any) -> None:
    safe = {}
    for name, value in fields.items():
        folded = name.casefold()
        if any(part in folded for part in _SECRET):
            continue
        safe[name] = value
    payload = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **safe}
    logging.getLogger("jobpilot.worker").info(json.dumps(payload, default=str))


def configure_logging() -> None:
    # stdout, not stderr: Railway treats stderr lines as errors, including httpx 200s.
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout, force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
