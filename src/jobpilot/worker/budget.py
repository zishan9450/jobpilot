"""How many packets one refresh may tailor without outrunning the daily cap."""

from __future__ import annotations


def prepare_run_limit(*, per_run: int, daily_cap: int, prepared_today: int) -> int:
    """Per-run cap, stopped once today's packets can feed the daily cap plus a few holds.

    A hold (captcha, empty form) still consumed a prepare, so the daily budget is
    the cap plus 8. Later hourly refreshes fill whatever that budget has left.
    """
    run = max(0, int(per_run))
    budget = max(run, max(0, int(daily_cap)) + 8)
    remaining = max(0, budget - max(0, int(prepared_today)))
    return min(run, remaining)
