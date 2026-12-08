from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.profile import Profile, load_profile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture
def profile() -> Profile:
    return load_profile(ROOT / "config" / "profile.example.yaml")


@pytest.fixture
def answers_path() -> Path:
    return ROOT / "config" / "answers.example.yaml"
