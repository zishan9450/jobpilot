"""Decide which ATS a page is, and whether a person has to take over."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

_SCRIPT = re.compile(r"(?is)<script\b[^>]*>.*?</script>")
_CAPTCHA_WIDGET = re.compile(
    r"(?i)("
    r"""class\s*=\s*["'][^"']*\b(?:g-recaptcha|h-captcha|cf-turnstile)\b"""
    r"|data-sitekey\s*="
    r"""|<iframe\b[^>]*\bsrc\s*=\s*["'][^"']*(?:google\.com/recaptcha|hcaptcha\.com|challenges\.cloudflare\.com)"""
    r")"
)
_UNSUPPORTED_HOSTS = (
    "myworkdayjobs.com",
    "workday.com",
    "smartrecruiters.com",
    "icims.com",
    "taleo.net",
    "successfactors.com",
    "oraclecloud.com",
)


@dataclass(frozen=True)
class Detection:
    ats: str
    supported: bool
    reason: str | None = None
    challenge: str | None = None


def detect_challenge(html: str) -> str | None:
    folded = html.casefold()
    # A careers page often loads recaptcha/api.js and never shows a challenge.
    # Only a widget, site key, or captcha iframe stops the submit.
    visible = _SCRIPT.sub(" ", html or "")
    if _CAPTCHA_WIDGET.search(visible):
        return "captcha"
    if re.search(r"type=[\"']password[\"']", folded):
        return "login"
    if "sign in to continue" in folded or "log in to apply" in folded:
        return "login"
    return None


def detect_ats(url: str, html: str) -> Detection:
    host = urlparse(url).netloc.casefold()
    folded = html.casefold()
    challenge = detect_challenge(html)
    if any(piece in host for piece in _UNSUPPORTED_HOSTS) or "myworkdayjobs" in folded:
        reason = "Workday and other unsupported ATSs stay manual. Jobpilot will not automate them."
        if "workday" not in host and "myworkdayjobs" not in folded:
            reason = "This ATS is not one of the Greenhouse, Lever, or Ashby adapters. Marked manual."
        return Detection("unsupported", False, reason, challenge)
    if "greenhouse.io" in host or "gh_jid=" in url or 'id="first_name"' in folded:
        return Detection("greenhouse", True, None, challenge)
    if "lever.co" in host or "application-question" in folded or "lever-application" in folded:
        return Detection("lever", True, None, challenge)
    if "ashbyhq.com" in host or "data-ashby" in folded:
        return Detection("ashby", True, None, challenge)
    if challenge:
        return Detection("unknown", False, "Login or captcha on an unrecognized page.", challenge)
    return Detection(
        "unknown",
        False,
        "Unrecognized application page. Marked manual.",
        None,
    )
