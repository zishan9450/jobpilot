"""Rough salary parsing. Unknown currency is not a rejection.

Rates are units of each currency per 1 USD. They are coarse and only used to
compare a posted range with a user's floor. They are not a payroll conversion.
"""

from __future__ import annotations

import re

# Units of currency per 1 USD.
PER_USD: dict[str, float] = {
    "USD": 1.0,
    "INR": 83.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "CAD": 1.36,
    "AUD": 1.52,
    "SGD": 1.34,
    "AED": 3.67,
}

_CONTEXT = re.compile(r"(?i)\b(salary|compensation|ctc|pay|package|lpa|stipend)\b")
_OFFER = re.compile(
    r"(?ix)"
    r"(?P<cur1>₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£|cad|sgd|aed|aud)?"
    r"\s*"
    r"(?P<a>\d{1,3}(?:(?:,\d{2,3})+|\d*)(?:\.\d+)?)"
    r"\s*(?P<u1>k|lpa|lakhs?|crores?|cr)?"
    r"(?:"
    r"\s*(?:-|–|to)\s*"
    r"(?P<cur2>₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£|cad|sgd|aed|aud)?"
    r"\s*"
    r"(?P<b>\d{1,3}(?:(?:,\d{2,3})+|\d*)(?:\.\d+)?)"
    r"\s*(?P<u2>k|lpa|lakhs?|crores?|cr)?"
    r")?"
)


def to_currency(amount: float, source: str, target: str) -> float | None:
    src = PER_USD.get(source.upper())
    dst = PER_USD.get(target.upper())
    if not src or not dst or src == 0:
        return None
    return amount / src * dst


def _currency(token: str | None, unit: str | None) -> str | None:
    if unit and unit.lower() in {"lpa", "lakh", "lakhs", "cr", "crore", "crores"}:
        return "INR"
    if not token:
        return None
    folded = token.casefold().replace(" ", "")
    if folded in {"$", "usd", "us$"}:
        return "USD"
    if folded in {"₹", "rs", "rs.", "inr"}:
        return "INR"
    if folded in {"€", "eur"}:
        return "EUR"
    if folded in {"£", "gbp"}:
        return "GBP"
    if folded == "cad":
        return "CAD"
    if folded == "aud":
        return "AUD"
    if folded == "sgd":
        return "SGD"
    if folded == "aed":
        return "AED"
    return None


def _scale(number: float, unit: str | None) -> float:
    if not unit:
        return number
    folded = unit.casefold()
    if folded == "k":
        return number * 1000
    if folded in {"lpa", "lakh", "lakhs"}:
        return number * 100_000
    if folded in {"cr", "crore", "crores"}:
        return number * 10_000_000
    return number


def _number(raw: str) -> float:
    return float(raw.replace(",", ""))


def salary_tops(text: str) -> list[tuple[float, str]]:
    """Top of each labeled salary range, as (yearly amount, currency).

    A mention without a recognizable currency is skipped.
    """
    found: list[tuple[float, str]] = []
    for match in _OFFER.finditer(text):
        window = text[max(0, match.start() - 48) : match.end() + 24]
        if not _CONTEXT.search(window) and not match.group("cur1") and not match.group("u1"):
            continue
        raw_a = match.group("a")
        if not raw_a or raw_a in {".", ""}:
            continue
        try:
            amount_a = _number(raw_a)
        except ValueError:
            continue
        if amount_a <= 0:
            continue
        unit_a = match.group("u1")
        currency = _currency(match.group("cur1") or match.group("cur2"), unit_a or match.group("u2"))
        if currency is None:
            continue
        top = _scale(amount_a, unit_a)
        if match.group("b"):
            try:
                amount_b = _number(match.group("b"))
            except ValueError:
                amount_b = 0
            if amount_b > 0:
                top = max(top, _scale(amount_b, match.group("u2") or unit_a))
        # A bare 80 next to "salary" with no unit is not a yearly amount.
        if top < 1000 and not unit_a:
            continue
        found.append((top, currency))
    return found


def salary_below_floor(text: str, floor: int | None, currency: str | None) -> str | None:
    """Return a reason when every known posted top is below the floor.

    Missing salary or an unrecognized currency does not reject the job.
    """
    if floor is None or floor <= 0:
        return None
    target = (currency or "USD").upper()
    if target not in PER_USD:
        return None
    tops = salary_tops(text)
    if not tops:
        return None
    converted = [to_currency(amount, src, target) for amount, src in tops]
    known = [value for value in converted if value is not None]
    if not known:
        return None
    best = max(known)
    if best + 1e-6 < float(floor):
        return f"stated salary top {best:.0f} {target} is below the floor of {floor} {target}"
    return None
