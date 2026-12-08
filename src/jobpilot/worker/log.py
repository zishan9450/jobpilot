"""JSON logs on stdout. Secret-looking fields are dropped."""

from __future__ import annotations

import json
import logging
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
    logging.basicConfig(level=logging.INFO, format="%(message)s")
