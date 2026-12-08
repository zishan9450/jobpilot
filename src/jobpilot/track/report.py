"""Self-contained HTML report. No external assets, so it opens offline."""

from __future__ import annotations

import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from jobpilot.db import Database


def _loads(value: object) -> list[str]:
    if not isinstance(value, str) or not value:
        return []
    loaded = json.loads(value)
    if isinstance(loaded, list):
        return [str(item) for item in loaded]
    return []


def render_report(db: Database) -> str:
    rows = db.dashboard_rows()
    statuses = Counter((row["status"] or "discovered") for row in rows)
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    cards = "".join(
        f"<div class='card'><span>{html.escape(name)}</span><strong>{count}</strong></div>"
        for name, count in sorted(statuses.items())
    ) or "<div class='card'><span>jobs</span><strong>0</strong></div>"
    body_rows: list[str] = []
    for row in rows:
        score = row["final_score"]
        score_text = "" if score is None else f"{float(score):.2f}"
        label = row["label"] or ""
        status = row["status"] or "discovered"
        validation = row["validation_ok"]
        if validation is None:
            fact = ""
        elif validation:
            fact = "locked"
        else:
            fact = "rejected"
        reasons = "; ".join(_loads(row["reasons"])[:3])
        dealbreakers = "; ".join(_loads(row["dealbreakers"]))
        title = html.escape(row["title"] or "")
        url = html.escape(row["url"] or "")
        link = f"<a href='{url}'>{title}</a>" if url else title
        body_rows.append(
            "<tr>"
            f"<td>{link}</td>"
            f"<td>{html.escape(row['company'] or '')}</td>"
            f"<td>{html.escape(row['location'] or '')}</td>"
            f"<td>{score_text}</td>"
            f"<td>{html.escape(label)}</td>"
            f"<td><span class='status {html.escape(status)}'>{html.escape(status)}</span></td>"
            f"<td>{html.escape(fact)}</td>"
            f"<td>{html.escape(dealbreakers or reasons)}</td>"
            "</tr>"
        )
    table = "\n".join(body_rows) or "<tr><td colspan='8'>No postings stored yet.</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Jobpilot</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; font: 16px/1.5 "Iowan Old Style", Palatino, Georgia, serif;
         background: #f4f0e6; color: #1c1915; }}
  main {{ max-width: 1100px; margin: 0 auto; padding: 32px 20px 64px; }}
  h1 {{ font-weight: 600; letter-spacing: -0.03em; margin-bottom: 0; }}
  p.meta {{ color: #5c564c; margin-top: 4px; }}
  .cards {{ display: flex; flex-wrap: wrap; gap: 12px; margin: 24px 0; }}
  .card {{ background: #fffdf8; border: 1px solid #e2d8c8; padding: 12px 16px; min-width: 120px; }}
  .card span {{ display: block; color: #6b645a; font-size: 13px; }}
  .card strong {{ font-size: 28px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fffdf8; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #eadfce; vertical-align: top; }}
  th {{ font: 600 12px/1.4 ui-sans-serif, sans-serif; letter-spacing: 0.04em; text-transform: uppercase; }}
  a {{ color: #8a3e12; }}
  .status {{ font: 600 12px/1 ui-sans-serif, sans-serif; padding: 3px 6px; background: #efe6d6; }}
  .status.rejected {{ background: #f0d2d0; }}
  .status.offer, .status.interview {{ background: #d7ead4; }}
  .status.dry_run, .status.needs_answers, .status.manual {{ background: #f3e2c2; }}
</style>
</head>
<body>
<main>
  <h1>Jobpilot</h1>
  <p class="meta">Local tracker · {html.escape(generated)} · dry-run stays off the submit button</p>
  <div class="cards">{cards}</div>
  <table>
    <thead>
      <tr><th>Role</th><th>Company</th><th>Location</th><th>Score</th><th>Fit</th><th>Status</th><th>Facts</th><th>Notes</th></tr>
    </thead>
    <tbody>
      {table}
    </tbody>
  </table>
</main>
</body>
</html>
"""


def write_report(db: Database, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_report(db), encoding="utf-8")
    return path
