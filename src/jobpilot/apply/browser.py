"""Playwright adapter. Sessions store cookies, never passwords.

A login wall or captcha pauses for the operator in a headed window.
Jobpilot does not call a captcha-solving service.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlparse

from jobpilot.answers.bank import AnswerEntry
from jobpilot.apply.detect import detect_challenge
from jobpilot.apply.forms import resolve_form_url
from jobpilot.apply.mapping import FieldPlan, field_needs_answer
from jobpilot.apply.runner import (
    ApplyExecution,
    ApplyPlan,
    build_plan,
    execute_plan,
)
from jobpilot.config import Settings
from jobpilot.profile import Profile
from jobpilot.worker.safehttp import install_public_route


class PlaywrightFiller:
    def __init__(self, page: object) -> None:
        self.page = page
        self.actions: list[tuple[str, str, str | None]] = []
        self.submitted = False
        self.confirmation_html = ""
        self.screenshot: bytes | None = None

    def fill(self, selector: str, value: str) -> None:
        self._refuse_password(selector)
        self.page.fill(selector, value)  # type: ignore[attr-defined]
        self.actions.append(("fill", selector, value))

    def upload(self, selector: str, path: str) -> None:
        self._refuse_password(selector)
        self.page.set_input_files(selector, path)  # type: ignore[attr-defined]
        self.actions.append(("upload", selector, path))

    def select(self, selector: str, value: str) -> None:
        self._refuse_password(selector)
        self.page.select_option(selector, label=value)  # type: ignore[attr-defined]
        self.actions.append(("select", selector, value))

    def check(self, selector: str) -> None:
        self._refuse_password(selector)
        self.page.check(selector)  # type: ignore[attr-defined]
        self.actions.append(("check", selector, None))

    def submit(self, selector: str) -> None:
        self.page.click(selector)  # type: ignore[attr-defined]
        self.submitted = True
        self.actions.append(("submit", selector, None))
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=8000)  # type: ignore[attr-defined]
        except Exception:
            pass
        self.confirmation_html = self.page.content()  # type: ignore[attr-defined]
        try:
            self.screenshot = self.page.screenshot(type="jpeg", quality=40)  # type: ignore[attr-defined]
        except Exception:
            self.screenshot = None

    @staticmethod
    def _refuse_password(selector: str) -> None:
        if "password" in selector.casefold():
            raise RuntimeError("refusing to touch a password field")


def session_path(directory: Path, ats: str, url: str) -> Path:
    host = urlparse(url).netloc or "local"
    tenant = re.sub(r"[^A-Za-z0-9._-]+", "_", host) or "local"
    return directory / f"{ats}-{tenant}.json"


def run_browser(
    *,
    html_path: Path | None,
    url: str,
    profile: Profile,
    answers: list[AnswerEntry],
    cover: str,
    resume_path: str,
    settings: Settings,
    standing: object | None = None,
    company: str | None = None,
    mode: str,
    confirm: str | None,
    headed: bool = False,
    interactive: bool | None = None,
    guard: bool = True,
) -> tuple[ApplyPlan, ApplyExecution]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Use pip install 'jobpilot[apply]' "
            "and then playwright install chromium."
        ) from exc

    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    state = session_path(settings.storage_state_dir, "session", url)
    timeout = settings.apply_timeout_ms
    plan = build_plan(
        html_path.read_text(encoding="utf-8") if html_path else "",
        url=url,
        profile=profile,
        answers=answers,
        cover=cover,
        resume_path=resume_path,
        standing=standing,
        company=company,
    )

    with sync_playwright() as playwright:
        use_headed = headed
        for _attempt in range(2):
            browser = playwright.chromium.launch(headless=not use_headed)
            kwargs: dict[str, object] = {}
            if state.exists():
                kwargs["storage_state"] = str(state)
            context = browser.new_context(**kwargs)
            page = context.new_page()
            page.set_default_timeout(timeout)
            if html_path is not None:
                page.goto(html_path.resolve().as_uri())
            else:
                if guard:
                    install_public_route(page)
                page.goto(url, wait_until="domcontentloaded")
                embedded = resolve_form_url(url, page.content(), "")
                if embedded.rstrip("/") != url.rstrip("/"):
                    page.goto(embedded, wait_until="domcontentloaded")
                try:
                    page.wait_for_selector("input, textarea, select", timeout=12000)
                except Exception:
                    pass
            challenge = detect_challenge(page.content())
            if challenge and not use_headed and interactive:
                context.close()
                browser.close()
                use_headed = True
                print(
                    f"Paused on a {challenge} check. Opening a headed browser. "
                    "Solve it yourself. Jobpilot does not use a captcha service "
                    "and does not store passwords."
                )
                continue
            if challenge and use_headed and interactive:
                print(
                    "Finish the login or captcha in the browser, then press Enter. "
                    "Only the cookie jar (Playwright storage state) is saved."
                )
                input()
                state.parent.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(state))
                challenge = detect_challenge(page.content())
            if challenge:
                context.close()
                browser.close()
                stopped = ApplyPlan(
                    ats=plan.ats,
                    url=url,
                    supported=plan.supported,
                    manual_reason=plan.manual_reason,
                    human_challenge=challenge,
                    fields=[],
                    unknown_questions=[],
                    submit_selector="",
                    blocked_reason=challenge,
                )
                return stopped, ApplyExecution(False, "needs_human", challenge, [])

            live = build_plan(
                page.content(),
                url=url,
                profile=profile,
                answers=answers,
                cover=cover,
                resume_path=resume_path,
                standing=standing,
                company=company,
            )
            if live.human_challenge or not live.supported:
                context.close()
                browser.close()
                status = "needs_human" if live.human_challenge else "manual"
                return live, ApplyExecution(False, status, live.human_challenge or live.manual_reason, [])
            filler = PlaywrightFiller(page)
            seen_selectors = {field.selector for field in live.fields if field.selector}
            seen_labels = {(field.label or "").strip() for field in live.fields if (field.label or "").strip()}

            def reveal() -> list[FieldPlan]:
                # The prior answers are already on the page. Read it again so a
                # follow-up that just became visible can be filled before submit.
                again = build_plan(
                    page.content(),
                    url=url,
                    profile=profile,
                    answers=answers,
                    cover=cover,
                    resume_path=resume_path,
                    standing=standing,
                    company=company,
                )
                fresh: list[FieldPlan] = []
                for field in again.fields:
                    label = (field.label or "").strip()
                    if field.selector and field.selector in seen_selectors:
                        continue
                    if label and label in seen_labels:
                        continue
                    if field.action in {"skip", "blank"} and not field_needs_answer(field):
                        continue
                    if field.selector:
                        seen_selectors.add(field.selector)
                    if label:
                        seen_labels.add(label)
                    fresh.append(field)
                return fresh

            execution = execute_plan(live, filler, mode=mode, confirm=confirm, reveal=reveal)
            execution.confirmation_html = filler.confirmation_html
            execution.screenshot = filler.screenshot
            state.parent.mkdir(parents=True, exist_ok=True)
            context.storage_state(path=str(state))
            context.close()
            browser.close()
            return live, execution

    return plan, ApplyExecution(False, "needs_human", "browser session ended before fill", [])
