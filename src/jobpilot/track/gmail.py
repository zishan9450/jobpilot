"""Optional read-only Gmail classification. Scope: gmail.readonly."""

from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from jobpilot.db import Database
from jobpilot.models import JobPosting

REJECTION = (
    "unfortunately",
    "not moving forward",
    "other candidates",
    "not selected",
    "we regret",
    "decided to pursue other",
    "will not be progressing",
)
OFFER = (
    "pleased to offer",
    "offer letter",
    "extending an offer",
    "we are delighted to offer",
    "compensation package",
)
INTERVIEW = (
    "phone screen",
    "invite you to interview",
    "schedule a call",
    "your availability",
    "book a time",
    "interview",
)
RECRUITER = (
    "thanks for applying",
    "thank you for applying",
    "talent acquisition",
    "your application",
    "recruiter",
)

_STATUS_FOR = {
    "rejection": "rejected",
    "offer": "offer",
    "interview": "interview",
    "recruiter": "submitted",
}
_RANK = {
    "discovered": 0,
    "scored": 1,
    "tailored": 2,
    "ready": 3,
    "dry_run": 4,
    "needs_answers": 4,
    "needs_human": 4,
    "manual": 4,
    "submitted": 5,
    "interview": 6,
    "offer": 7,
    "rejected": 7,
    "withdrawn": 7,
}
_ELIGIBLE = {"ready", "dry_run", "needs_answers", "needs_human", "manual", "submitted", "interview"}
_TERMINAL = {"offer", "rejected", "withdrawn"}


def classify_email(subject: str, body: str) -> str:
    text = f"{subject}\n{body}".casefold()
    if any(phrase in text for phrase in REJECTION):
        return "rejection"
    if any(phrase in text for phrase in OFFER):
        return "offer"
    if any(phrase in text for phrase in INTERVIEW):
        return "interview"
    if any(phrase in text for phrase in RECRUITER):
        return "recruiter"
    return "other"


def next_status(current: str | None, category: str) -> str | None:
    """Move an application forward from a reply. Terminal states stay put."""
    mapped = _STATUS_FOR.get(category)
    if mapped is None:
        return None
    if current in _TERMINAL:
        return None
    if current not in _ELIGIBLE:
        return None
    if category == "rejection":
        return "rejected"
    if _RANK[mapped] > _RANK.get(current or "", 0):
        return mapped
    return None


@dataclass(frozen=True)
class MailMessage:
    message_id: str
    subject: str
    body: str
    received_at: str


def _decode(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode()).decode("utf-8", errors="replace")


def _body_from_payload(payload: dict[str, object]) -> str:
    body = payload.get("body")
    if isinstance(body, dict) and isinstance(body.get("data"), str):
        return _decode(body["data"])
    parts = payload.get("parts")
    chunks: list[str] = []
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict):
                chunks.append(_body_from_payload(part))
    return "\n".join(chunk for chunk in chunks if chunk)


def _header(payload: dict[str, object], name: str) -> str:
    headers = payload.get("headers")
    if not isinstance(headers, list):
        return ""
    for header in headers:
        if isinstance(header, dict) and str(header.get("name") or "").casefold() == name.casefold():
            return str(header.get("value") or "")
    return ""


def fetch_recent(token: str, *, query: str, limit: int = 15) -> list[MailMessage]:
    """GET-only Gmail API calls. The token is not written to disk by this function."""
    headers = {"Authorization": f"Bearer {token}"}
    listed = httpx.get(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages",
        headers=headers,
        params={"q": query, "maxResults": limit},
        timeout=30,
    )
    listed.raise_for_status()
    payload = listed.json()
    messages = payload.get("messages") if isinstance(payload, dict) else None
    found: list[MailMessage] = []
    if not isinstance(messages, list):
        return found
    for item in messages:
        if not isinstance(item, dict) or "id" not in item:
            continue
        detail = httpx.get(
            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{item['id']}",
            headers=headers,
            params={"format": "full"},
            timeout=30,
        )
        detail.raise_for_status()
        data = detail.json()
        part = data.get("payload") if isinstance(data, dict) else {}
        if not isinstance(part, dict):
            part = {}
        internal = str(data.get("internalDate") or "") if isinstance(data, dict) else ""
        found.append(
            MailMessage(
                message_id=str(item["id"]),
                subject=_header(part, "Subject"),
                body=_body_from_payload(part),
                received_at=internal,
            )
        )
    return found


def ingest_messages(db: Database, jobs: list[JobPosting], messages: list[MailMessage]) -> int:
    updated = 0
    for message in messages:
        category = classify_email(message.subject, message.body)
        blob = f"{message.subject}\n{message.body}".casefold()
        matched = next((job for job in jobs if job.company and job.company.casefold() in blob), None)
        db.upsert_email(
            message.message_id,
            matched.id if matched else None,
            category,
            message.subject,
            message.received_at,
            message.body[:240],
        )
        if matched is None:
            continue
        row = db.conn.execute(
            "SELECT status FROM applications WHERE job_id = ?",
            (matched.id,),
        ).fetchone()
        current = str(row["status"]) if row else None
        status = next_status(current, category)
        if status:
            db.update_status(matched.id, status, notes=message.subject)
            updated += 1
    return updated
