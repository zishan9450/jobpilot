"""Auto-submit is allowed only when every gate passes. Otherwise the application stays put."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SubmitContext:
    source: str
    policy_on: bool
    pause_all: bool
    global_live: bool
    label: str
    score: float
    min_score: float
    unanswered: int
    challenge: str | None
    prompt_injection: bool
    validation_ok: bool
    submits_today: int
    daily_cap: int
    company_recent: bool
    ats: str
    allowlist: tuple[str, ...]
    job_open: bool
    already_submitted: bool
    strong_only: bool = False
    form_gap: str = ""
    llm_block: str = ""
    min_label: str = "partial"
    company_today: bool = False


def decide(ctx: SubmitContext) -> tuple[bool, str]:
    """Return whether to press submit, and the reason when the answer is no."""
    if ctx.already_submitted:
        return False, "this job was already submitted and will not be sent again"
    if ctx.pause_all:
        return False, "pause all is on"
    if ctx.source == "auto" and not ctx.policy_on:
        return False, "auto-submit is off"
    if not ctx.global_live:
        return False, "live submit is off"
    if ctx.challenge:
        return False, f"{ctx.challenge} detected"
    if ctx.prompt_injection:
        return False, "the page included instructions aimed at a model"
    if ctx.form_gap:
        return False, ctx.form_gap
    if not ctx.validation_ok:
        return False, "the tailored resume or cover note failed fact validation"
    if ctx.unanswered:
        return False, "a required field has no saved answer"
    if ctx.llm_block:
        return False, ctx.llm_block
    if not ctx.job_open:
        return False, "the job is no longer open"
    if ctx.source not in {"auto", "bulk"}:
        if ctx.ats not in {"greenhouse", "ashby", "lever"}:
            return False, "this ATS stays manual"
        return True, ""
    need_strong = ctx.strong_only or ctx.min_label == "strong"
    if need_strong:
        if ctx.label != "strong":
            return False, f"verdict {ctx.label or 'unknown'} is not strong"
    elif ctx.label not in {"strong", "partial"}:
        return False, f"verdict {ctx.label or 'unknown'} is not strong or partial"
    if ctx.score + 1e-9 < ctx.min_score:
        return False, f"score {ctx.score:.2f} is below {ctx.min_score:.2f}"
    if ctx.ats not in ctx.allowlist:
        return False, "this ATS is not on the allowlist"
    if ctx.submits_today >= ctx.daily_cap:
        return False, "daily application cap reached"
    if ctx.company_today:
        return False, "this company already has an application today"
    if ctx.company_recent:
        return False, "this company is inside the cooldown"
    return True, ""
