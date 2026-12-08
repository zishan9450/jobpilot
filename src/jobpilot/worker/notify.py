"""Notifications. Email is optional; in-app rows are always written by the caller."""

from __future__ import annotations

from typing import Protocol

import httpx

from jobpilot.worker.log import log_event
from jobpilot.worker.settings import WorkerSettings


class Notifier(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


class LogNotifier:
    """Used when RESEND_API_KEY is unset. The message stays in the log and the in-app row."""

    def send(self, to: str, subject: str, body: str) -> None:
        log_event("notify.log", to_domain=to.split("@")[-1] if "@" in to else "", subject=subject)


class ResendNotifier:
    def __init__(self, api_key: str, sender: str) -> None:
        self._api_key = api_key
        self._sender = sender

    def send(self, to: str, subject: str, body: str) -> None:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"from": self._sender, "to": [to], "subject": subject, "text": body},
            timeout=20,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"resend HTTP {response.status_code}")


def build_notifier(settings: WorkerSettings) -> Notifier:
    if settings.resend_api_key and settings.resend_from:
        return ResendNotifier(settings.resend_api_key, settings.resend_from)
    return LogNotifier()
