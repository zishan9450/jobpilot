from __future__ import annotations

import json
from pathlib import Path

from jobpilot.config import CompanySource, FeedSource, load_settings
from jobpilot.db import Database
from jobpilot.discover.ashby import parse_ashby
from jobpilot.discover.feeds import parse_json_feed, parse_rss
from jobpilot.discover.greenhouse import parse_greenhouse
from jobpilot.discover.lever import parse_lever
from jobpilot.discover.pipeline import discover

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def test_parsers_read_public_board_shapes() -> None:
    greenhouse = parse_greenhouse(
        json.loads((FIXTURES / "greenhouse_board.json").read_text(encoding="utf-8")),
        CompanySource("Example Co", "greenhouse", "example"),
    )
    assert [job.title for job in greenhouse] == ["Data Engineer", "Support Associate"]
    assert "PySpark" in greenhouse[0].description
    assert greenhouse[0].id == "greenhouse:example:101"

    lever = parse_lever(
        json.loads((FIXTURES / "lever_postings.json").read_text(encoding="utf-8")),
        CompanySource("Example Lever", "lever", "example"),
    )
    assert lever[0].title == "Analytics Engineer"
    assert lever[0].remote is True
    assert lever[0].posted_at is not None

    ashby = parse_ashby(
        json.loads((FIXTURES / "ashby_board.json").read_text(encoding="utf-8")),
        CompanySource("Example Ashby", "ashby", "example"),
    )
    assert [job.external_id for job in ashby] == ["ash-1"]
    assert ashby[0].remote is True

    feed = FeedSource("Example feed", "rss", "https://example.com/feed", True, {"title_company_split": True})
    posts = parse_rss((FIXTURES / "feed.xml").read_text(encoding="utf-8"), feed)
    assert posts[0].company == "Example Labs"
    assert posts[0].title == "Data Engineer"
    assert "Python" in posts[0].description

    remotive = FeedSource(
        "Remotive",
        "json",
        "https://example.com/remotive",
        True,
        {
            "items_path": "jobs",
            "id_field": "id",
            "title_field": "title",
            "company_field": "company_name",
            "url_field": "url",
            "description_field": "description",
            "location_field": "candidate_required_location",
            "date_field": "publication_date",
        },
    )
    rows = parse_json_feed(json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8")), remotive)
    assert rows[0].company == "Remotive Example"
    assert "Python" in rows[0].description


class _MapClient:
    def __init__(self, mapping: dict[str, object]) -> None:
        self.mapping = mapping

    def get_text(self, url: str) -> str:
        value = self.mapping[url]
        return value if isinstance(value, str) else json.dumps(value)

    def get_json(self, url: str) -> object:
        return self.mapping[url]

    def close(self) -> None:
        return None


def test_limit_keeps_the_closer_role(profile) -> None:
    from jobpilot.discover.pipeline import _prefer

    board = json.loads((FIXTURES / "greenhouse_board.json").read_text(encoding="utf-8"))
    postings = parse_greenhouse(board, CompanySource("Example Co", "greenhouse", "example"))
    # The support role is a dealbreaker for the sample profile and is listed second.
    chosen = _prefer(list(reversed(postings)), 1, profile)
    assert [job.title for job in chosen] == ["Data Engineer"]


def test_discover_dedupes_across_sources(tmp_path: Path) -> None:
    config = tmp_path / "jobpilot.yaml"
    config.write_text(
        """
profile: profile.yaml
answers: answers.yaml
database: jobs.db
discover:
  delay_seconds: 0
  companies:
    - name: Example Co
      ats: greenhouse
      board: example
    - name: Example Co
      ats: lever
      board: copy
score:
  provider: none
apply:
  mode: dry-run
track:
  report: report.html
tailor:
  output_dir: tailored
""",
        encoding="utf-8",
    )
    settings = load_settings(str(config))
    # Paths in the temp config are relative to the process, so point the database
    # at the temp directory explicitly.
    from dataclasses import replace

    settings = replace(settings, database=tmp_path / "jobs.db")
    board = json.loads((FIXTURES / "greenhouse_board.json").read_text(encoding="utf-8"))
    copy = [
        {
            "id": "other-id",
            "text": "Data Engineer",
            "hostedUrl": "https://jobs.lever.co/copy/1",
            "categories": {"location": "Bengaluru, India", "team": "Data"},
            "workplaceType": "hybrid",
            "descriptionPlain": "Same role posted twice.",
            "createdAt": 1760000000000,
        }
    ]
    client = _MapClient(
        {
            "https://boards-api.greenhouse.io/v1/boards/example/jobs?content=true": board,
            "https://api.lever.co/v0/postings/copy?mode=json": copy,
        }
    )
    db = Database(settings.database)
    stats = discover(settings, db, limit=0, client=client)
    assert stats.sources[0].inserted == 2
    assert stats.sources[1].duplicates == 1
    assert db.count_jobs() == 2
    db.close()
