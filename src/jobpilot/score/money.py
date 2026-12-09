"""Rough salary parsing. Unknown currency is not a rejection.

Rates are units of each currency per 1 USD. They are coarse and only used to
compare a posted range with a user's floor. They are not a payroll conversion.
Amounts count only when they come from a structured compensation field or a
clearly labelled pay range. Donation matches and other benefit figures do not.
"""

from __future__ import annotations

import html
import re
from typing import Any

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

# A pay label has to sit in the same sentence as the amount. "each year" in a
# benefits list is not one of these.
_PAY_LABEL = re.compile(
    r"(?i)\b("
    r"base(?:\s+(?:salary|pay|compensation))?|"
    r"salary(?!\s+sacrifice)|compensation|\bctc\b|lpa|"
    r"per\s+annum|per\s+year|annually|a\s+year|p\.a\.|"
    r"per\s+month|monthly|a\s+month|"
    r"per\s+hour|hourly|an\s+hour"
    r")\b"
)
_MONTHLY = re.compile(r"(?i)(/month|\bper\s+month\b|\bmonthly\b|\ba\s+month\b|\bp\.m\.)")
_HOURLY = re.compile(r"(?i)\b(per\s+hour|hourly|an\s+hour|/hour)\b")
_BENEFIT = re.compile(
    r"(?i)(\bhra\b|fertility|stipend|wellness|401\s*\(?k\)?|donation|relocation|\bbonus\b|"
    r"volunteer|pension|salary sacrifice|reimburs|match up to|snack|gym membership)"
)
_EXPLICIT_PAY = re.compile(
    r"(?i)\b(base\s+(?:salary|pay|compensation)|(?:salary|compensation)\s+range|\bctc\b|lpa)\b"
)
_OFFER = re.compile(
    r"(?ix)"
    r"(?P<cur1>₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£|cad|sgd|aed|aud)?"
    r"\s*"
    r"(?P<a>\d{1,3}(?:(?:,\d{2,3})+|\d*)(?:\.\d+)?)"
    r"(?:\s*(?P<u1>k|m|mn|million|b|bn|billion|lpa|lakhs?|crores?|cr)\b)?"
    r"(?:"
    r"\s*(?:-|–|to)\s*"
    r"(?P<cur2>₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£|cad|sgd|aed|aud)?"
    r"\s*"
    r"(?P<b>\d{1,3}(?:(?:,\d{2,3})+|\d*)(?:\.\d+)?)"
    r"(?:\s*(?P<u2>k|m|mn|million|b|bn|billion|lpa|lakhs?|crores?|cr)\b)?"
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
    if folded in {"m", "mn", "million"}:
        return number * 1_000_000
    if folded in {"b", "bn", "billion"}:
        return number * 1_000_000_000
    if folded in {"lpa", "lakh", "lakhs"}:
        return number * 100_000
    if folded in {"cr", "crore", "crores"}:
        return number * 10_000_000
    return number


def _number(raw: str) -> float:
    return float(raw.replace(",", ""))


def _plain(text: str) -> str:
    cleaned = re.sub(r"(?i)<\s*br\s*/?>", "\n", text or "")
    cleaned = re.sub(r"(?i)</\s*(p|li|div|h[1-6]|tr|ul|ol)\s*>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return html.unescape(cleaned)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"[\n;]+|(?<=[.!?])\s+", _plain(text))
    return [re.sub(r"\s+", " ", part).strip() for part in parts if part.strip()]


def _annualize(amount: float, sentence: str) -> float:
    if _MONTHLY.search(sentence):
        return amount * 12
    if _HOURLY.search(sentence):
        return amount * 40 * 52
    return amount


def _plausible(amount: float, currency: str) -> bool:
    """Drop benefit-sized annual figures. Monthly amounts are converted first."""
    if currency == "INR":
        return amount >= 150_000
    usd = to_currency(amount, currency, "USD")
    return usd is not None and usd >= 10_000


def _benefit_amount(sentence: str, match: re.Match[str]) -> bool:
    """Benefit figures are not pay, unless this amount sits in a base or range label."""
    window = sentence[max(0, match.start() - 80) : match.end() + 40]
    if not _BENEFIT.search(window):
        return False
    return _EXPLICIT_PAY.search(window) is None


def _offer_top(match: re.Match[str], sentence: str) -> tuple[float, str] | None:
    if not match.group("cur1") and not match.group("cur2") and not match.group("u1") and not match.group("u2"):
        return None
    if _benefit_amount(sentence, match):
        return None
    raw_a = match.group("a")
    if not raw_a or raw_a in {".", ""}:
        return None
    try:
        amount_a = _number(raw_a)
    except ValueError:
        return None
    if amount_a <= 0:
        return None
    unit_a = match.group("u1")
    unit_b = match.group("u2")
    currency = _currency(match.group("cur1") or match.group("cur2"), unit_a or unit_b)
    if currency is None:
        return None
    shared_unit = unit_a or unit_b
    top = _scale(amount_a, shared_unit if unit_a is None else unit_a)
    if match.group("b"):
        try:
            amount_b = _number(match.group("b"))
        except ValueError:
            amount_b = 0
        if amount_b > 0:
            top = max(top, _scale(amount_b, unit_b or shared_unit))
    top = _annualize(top, sentence)
    if not _plausible(top, currency):
        return None
    return top, currency


def salary_tops(text: str) -> list[tuple[float, str]]:
    """Top of each labelled pay range, as (yearly amount, currency).

    A dollar amount with no pay label, including a donation match, is skipped.
    So is an annual figure under about $10k or ₹1.5L, unless it was monthly.
    """
    found: list[tuple[float, str]] = []
    for sentence in _sentences(text):
        if not _PAY_LABEL.search(sentence) and not _MONTHLY.search(sentence):
            continue
        for match in _OFFER.finditer(sentence):
            parsed = _offer_top(match, sentence)
            if parsed is not None:
                found.append(parsed)
    return found


def structured_salary_tops(raw: dict[str, Any] | None) -> list[tuple[float, str]]:
    """Pay ranges published as fields, not as prose in the posting."""
    if not isinstance(raw, dict):
        return []
    found: list[tuple[float, str]] = []
    range_value = raw.get("salaryRange") or raw.get("salary_range")
    if isinstance(range_value, dict):
        currency = str(range_value.get("currency") or "").upper()
        interval = str(range_value.get("interval") or "")
        numbers = [
            float(range_value[key])
            for key in ("max", "min")
            if isinstance(range_value.get(key), (int, float)) and float(range_value[key]) > 0
        ]
        if numbers and currency in PER_USD:
            top = max(numbers)
            if "month" in interval:
                top *= 12
            elif "hour" in interval:
                top *= 40 * 52
            if _plausible(top, currency):
                found.append((top, currency))
    metadata = raw.get("metadata")
    if isinstance(metadata, list):
        for item in metadata:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            value = item.get("value")
            if isinstance(value, str) and _PAY_LABEL.search(name):
                found.extend(salary_tops(f"{name}: {value}"))
    compensation = raw.get("compensation")
    if isinstance(compensation, dict):
        summary = compensation.get("scrapeableCompensationSalarySummary") or compensation.get(
            "compensationTierSummary"
        )
        if isinstance(summary, str):
            found.extend(salary_tops(f"compensation {summary}"))
    return found


def salary_below_floor(
    text: str,
    floor: int | None,
    currency: str | None,
    raw: dict[str, Any] | None = None,
) -> str | None:
    """Return a reason when every known posted top is below the floor.

    Missing salary, a benefit amount, or an unrecognized currency does not
    reject the job. A structured range wins over prose when one is present.
    """
    if floor is None or floor <= 0:
        return None
    target = (currency or "USD").upper()
    if target not in PER_USD:
        return None
    tops = structured_salary_tops(raw) or salary_tops(text)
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
