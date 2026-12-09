"""Audit rows record what was sent. Salary, work authorisation, and demographics are redacted."""

from __future__ import annotations

import re

_SENSITIVE = re.compile(
    r"(?i)(salary|ctc|\bpay\b|compensation|package|notice|"
    r"authori[sz]|sponsorship|\bvisa\b|work permit|"
    r"gender|race|ethnic|veteran|disability|pronoun|self-identify|demographic)"
)


def redact_audit_fields(fields: list[dict[str, object]]) -> list[dict[str, object]]:
    redacted: list[dict[str, object]] = []
    for field in fields:
        label = str(field.get("label") or "")
        action = str(field.get("action") or "")
        source = str(field.get("source") or "")
        value = field.get("value")
        if action in {"fill", "select", "upload"} and _SENSITIVE.search(label):
            shown: object = "[redacted]"
        elif action == "upload":
            shown = "[file]"
        else:
            shown = value
        redacted.append({"label": label, "action": action, "source": source, "value": shown})
    return redacted
