"""Optional check against a real public board. Not part of CI."""

from __future__ import annotations

import os

import pytest

from jobpilot.config import CompanySource
from jobpilot.discover.greenhouse import greenhouse_url, parse_greenhouse
from jobpilot.discover.http import HttpxClient


@pytest.mark.skipif(os.getenv("JOBPILOT_LIVE") != "1", reason="set JOBPILOT_LIVE=1 to hit public boards")
def test_live_greenhouse_board() -> None:
    client = HttpxClient("jobpilot-test/0.1")
    try:
        payload = client.get_json(greenhouse_url("cloudflare"))
    finally:
        client.close()
    jobs = parse_greenhouse(payload, CompanySource("Cloudflare", "greenhouse", "cloudflare"))
    assert jobs
    assert jobs[0].title
    assert jobs[0].url.startswith("http")
