"""Optional Streamlit view of the same SQLite tracker.

Run: streamlit run src/jobpilot/dashboard.py
Set JOBPILOT_CONFIG if the config file is not config/jobpilot.yaml.
"""

from __future__ import annotations

import os


def main() -> None:
    import streamlit as st

    from jobpilot.config import load_settings
    from jobpilot.db import Database
    from jobpilot.track.report import _loads

    st.set_page_config(page_title="Jobpilot", layout="wide")
    st.title("Jobpilot")
    st.caption("Local application tracker. Submit still requires an explicit confirmation in the CLI.")
    settings = load_settings(os.environ.get("JOBPILOT_CONFIG"))
    db = Database(settings.database)
    try:
        rows = db.dashboard_rows()
        if not rows:
            st.info("No postings yet. Run `jobpilot discover` from the project directory.")
            return
        table = []
        for row in rows:
            table.append(
                {
                    "title": row["title"],
                    "company": row["company"],
                    "location": row["location"],
                    "score": row["final_score"],
                    "label": row["label"],
                    "status": row["status"] or "discovered",
                    "facts": "locked" if row["validation_ok"] else "",
                    "notes": "; ".join(_loads(row["dealbreakers"]) or _loads(row["reasons"])[:2]),
                    "url": row["url"],
                }
            )
        st.dataframe(table, use_container_width=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
