"""Submit once against a local mock form. This never contacts an employer."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from jobpilot.apply.browser import run_browser
from jobpilot.apply.confirm import confirmation_text
from jobpilot.profile import profile_from_mapping

FORM = """
<html><body>
<form method="post" action="/apply">
  <label for="first_name">First name</label>
  <input id="first_name" name="first_name" required>
  <label for="email">Email</label>
  <input id="email" name="email" type="email" required>
  <button type="submit" id="send">Submit application</button>
</form>
</body></html>
"""
THANKS = "<html><body><h1>Thank you for applying</h1><p>Application submitted.</p></body></html>"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = FORM.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = THANKS.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/apply"
    profile = profile_from_mapping(
        {
            "person": {"name": "Avery Shah", "email": "avery@example.com"},
            "experience": [
                {"company": "Northwind", "title": "Data Engineer", "bullets": [{"text": "Built a warehouse."}]}
            ],
        }
    )
    settings = SimpleNamespace(storage_state_dir=Path("/tmp/jobpilot-mock-sessions"), apply_timeout_ms=15000)
    try:
        _plan, execution = run_browser(
            html_path=None,
            url=url,
            profile=profile,
            answers=[],
            cover="",
            resume_path="",
            settings=settings,
            mode="submit",
            confirm="SUBMIT",
            headed=False,
            interactive=False,
            # The mock form is on 127.0.0.1. The worker leaves this guard on.
            guard=False,
        )
    finally:
        server.shutdown()
    text = confirmation_text(execution.confirmation_html)
    print(f"submitted={execution.submitted} confirmation={text!r} screenshot={len(execution.screenshot or b'')}")
    if not execution.submitted or not text:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
