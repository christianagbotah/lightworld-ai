"""DIRECTIVE 005 Task 2: genuine RENDERED Next.js browser-to-backend E2E.

Unlike tests/browser/test_browser_e2e.py (which drives the API through the
browser's fetch), this suite drives the ACTUAL RENDERED Next.js production
frontend:

  1. a real uvicorn FastAPI backend is launched (paced streaming so
     interruption is deterministic),
  2. the real Next.js production bundle is built with
     NEXT_PUBLIC_BACKEND_URL pointing at that backend and served with
     `next start`,
  3. a real Chromium (Playwright) exercises the RENDERED UI end to end:
       - registration through the rendered form,
       - the onboarding overlay,
       - login through the rendered form (including wrong-password error
         handling),
       - a conversation through the composer with real SSE streaming,
       - the provisional answer is VISIBLY identified as an unverified draft
         while streaming and becomes "grounded in sources" only after the
         validated done frame,
       - citations render as cards,
       - interrupting the stream (Stop) leaves an explicitly UNVERIFIED
         partial answer that is never presented as validated,
       - the conversation persists and reloads through the sidebar.

Skipping: if Playwright, its Chromium build, bun or the Next.js production
build are unavailable the suite is SKIPPED - scripts/verify_all.sh STRICT
mode treats that skip as a release FAILURE (mandatory rendered-UI E2E).
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import AsyncIterator

import pytest

pytestmark = pytest.mark.browser_e2e

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_FRONTEND_DIR = os.path.join(_REPO_ROOT, "frontend")

# Deterministic provider fixtures: this question is answered from the
# labelled synthetic cocoa fixtures; this one matches nothing real.
_GROUNDED_QUESTION = "cocoa throughput fixture"
_ABSTAIN_QUESTION = "zzzqqq plugh nothing matches"

# Pacing between streamed deltas. Slow enough that the interruption test
# can observe the unverified-draft badge and press Stop deterministically
# well before the stream completes (~3-5s per answer), fast enough that the
# whole suite stays quick.
_STREAM_PACE_MS = 100


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _binary(name: str) -> str:
    resolved = shutil.which(name)
    if resolved is None:
        raise FileNotFoundError(f"required tool not found on PATH: {name}")
    return resolved


def _has_binary(name: str) -> bool:
    return shutil.which(name) is not None


def _backend_ready(base: str, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/api/v1/health", timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _frontend_ready(base: str, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


@pytest.fixture(scope="module")
def rendered_stack() -> AsyncIterator[tuple[str, str]]:
    """(frontend_url, backend_url) with real servers on the loopback socket."""
    if not _has_binary("bun"):
        pytest.skip("bun is not installed; rendered Next.js E2E cannot run")

    backend_port = _free_port()
    frontend_port = _free_port()
    backend_url = f"http://127.0.0.1:{backend_port}"
    frontend_url = f"http://127.0.0.1:{frontend_port}"

    backend_env = {
        **os.environ,
        "E2E_PORT": str(backend_port),
        "E2E_SLOW_STREAM_MS": str(_STREAM_PACE_MS),
        "E2E_CORS_ORIGINS": frontend_url,
    }
    backend = subprocess.Popen(
        [sys.executable, os.path.join(_REPO_ROOT, "scripts", "e2e_server.py")],
        env=backend_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    build_env = {
        **os.environ,
        "NEXT_PUBLIC_BACKEND_URL": backend_url,
        "CI": "1",
    }
    build = subprocess.run(
        [_binary("bun"), "run", "build"],
        cwd=_FRONTEND_DIR,
        env=build_env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if build.returncode != 0:
        backend.send_signal(signal.SIGTERM)
        backend.wait(timeout=10)
        pytest.fail(f"Next.js production build failed:\n{build.stdout}\n{build.stderr}")

    frontend = subprocess.Popen(
        [_binary("bunx"), "next", "start", "-p", str(frontend_port)],
        cwd=_FRONTEND_DIR,
        env=build_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        if not _backend_ready(backend_url):
            raise RuntimeError("E2E backend did not become healthy in 30s")
        if not _frontend_ready(frontend_url):
            raise RuntimeError("rendered Next.js server did not become healthy in 60s")
        yield frontend_url, backend_url
    finally:
        for proc in (frontend, backend):
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


async def _new_page(frontend_url: str):  # type: ignore[no-untyped-def]
    from playwright.async_api import async_playwright

    launcher = await async_playwright().start()
    browser = await launcher.chromium.launch()
    context = await browser.new_context()
    page = await context.new_page()
    await page.goto(frontend_url)
    return launcher, browser, context, page


def _email(prefix: str) -> str:
    return f"ui-e2e-{prefix}-{int(time.time() * 1000) % 1000000}@example.com"


class TestRenderedNextjsUi:
    _new_page = staticmethod(_new_page)
    _email = staticmethod(_email)

    async def test_register_rendered_form_lands_in_workspace(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            await page.goto(f"{frontend_url}/register")
            await page.fill("#register-name", "Rendered UI E2E")
            await page.fill("#register-email", _email("register"))
            await page.fill("#register-password", "correct-horse-battery-staple")
            await page.click("button[type=submit]")

            # Onboarding overlay is part of the real first-run journey.
            await page.wait_for_selector("text=Akwaaba", timeout=15000)
            await page.click("text=Start chatting")

            # The rendered workspace is up: the composer is usable.
            await page.wait_for_selector("#composer-input", timeout=15000)
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_login_error_then_success_rendered(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, backend_url = rendered_stack
        email = _email("login")
        password = "correct-horse-battery-staple"
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            # Create the account through the backend API (registration itself
            # is covered by the rendered registration test).
            payload = json.dumps(
                {
                    "email": email,
                    "password": password,
                    "display_name": "Rendered Login",
                }
            ).encode()
            req = urllib.request.Request(
                f"{backend_url}/api/v1/auth/register",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                assert resp.status in (200, 201)

            # Wrong password: rendered error handling in the login form.
            await page.goto(f"{frontend_url}/login")
            await page.fill("#login-email", email)
            await page.fill("#login-password", "wrong-password")
            await page.click("button[type=submit]")
            await page.wait_for_selector("text=Incorrect email or password.", timeout=15000)

            # Correct login lands in the workspace.
            await page.fill("#login-password", password)
            await page.click("button[type=submit]")
            await page.wait_for_selector("#composer-input", timeout=15000)
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_streaming_conversation_shows_unverified_draft_then_validated(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            # Register through the rendered form.
            email = _email("stream")
            await page.goto(f"{frontend_url}/register")
            await page.fill("#register-name", "Rendered Stream")
            await page.fill("#register-email", email)
            await page.fill("#register-password", "correct-horse-battery-staple")
            await page.click("button[type=submit]")
            await page.wait_for_selector("text=Akwaaba", timeout=15000)
            await page.click("text=Start chatting")

            # Send a grounded question through the rendered composer.
            await page.wait_for_selector("#composer-input", timeout=15000)
            await page.fill("#composer-input", _GROUNDED_QUESTION)
            await page.press("#composer-input", "Enter")

            # DIRECTIVE 005 Task 2: while streaming, the provisional answer is
            # VISIBLY identified as an unverified draft.
            await page.wait_for_selector(
                '[data-testid="unverified-draft-badge"]', timeout=15000
            )

            # After the validated done frame the answer becomes grounded and
            # the unverified badge disappears (streaming bubble unmounts).
            await page.wait_for_selector("text=grounded in sources", timeout=30000)
            await page.wait_for_selector(
                '[data-testid="unverified-draft-badge"]',
                state="detached",
                timeout=15000,
            )

            # Citations render as interactive chips/cards (the only UI
            # elements that present citations) and are labelled synthetic.
            await page.wait_for_selector(
                'button[aria-label^="Open citation"]', timeout=15000
            )
            await page.wait_for_selector("text=Synthetic fixture", timeout=15000)

            # Reload: the conversation persists and re-renders through the
            # sidebar (the workspace starts on a fresh view by design).
            await page.reload()
            await page.wait_for_selector("#composer-input", timeout=15000)
            await page.click('nav[aria-label="Conversation history"] button >> nth=0')
            await page.wait_for_selector("text=grounded in sources", timeout=15000)
            await page.wait_for_selector("text=Synthetic fixture", timeout=15000)
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_abstention_is_rendered_not_grounded(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            email = _email("abstain")
            await page.goto(f"{frontend_url}/register")
            await page.fill("#register-name", "Rendered Abstain")
            await page.fill("#register-email", email)
            await page.fill("#register-password", "correct-horse-battery-staple")
            await page.click("button[type=submit]")
            await page.wait_for_selector("text=Akwaaba", timeout=15000)
            await page.click("text=Start chatting")

            await page.wait_for_selector("#composer-input", timeout=15000)
            await page.fill("#composer-input", _ABSTAIN_QUESTION)
            await page.press("#composer-input", "Enter")

            # The abstention is rendered as NOT grounded, with no citations.
            await page.wait_for_selector("text=not grounded", timeout=30000)
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_interrupted_response_renders_unverified_partial(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            email = _email("interrupt")
            await page.goto(f"{frontend_url}/register")
            await page.fill("#register-name", "Rendered Interrupt")
            await page.fill("#register-email", email)
            await page.fill("#register-password", "correct-horse-battery-staple")
            await page.click("button[type=submit]")
            await page.wait_for_selector("text=Akwaaba", timeout=15000)
            await page.click("text=Start chatting")

            await page.wait_for_selector("#composer-input", timeout=15000)
            await page.fill("#composer-input", _GROUNDED_QUESTION)
            await page.press("#composer-input", "Enter")

            # Wait until the provisional draft is visibly on screen WITH
            # streamed text (the deterministic provider always opens with
            # "Based on approved sources:"), then press Stop while the paced
            # stream is still mid-flight.
            await page.wait_for_selector(
                '[data-testid="unverified-draft-badge"]', timeout=15000
            )
            await page.wait_for_selector("text=Based on approved sources", timeout=15000)
            await page.click('button:has-text("Stop")')

            # DIRECTIVE 005 Task 2: the interrupted partial is explicitly
            # rendered as an UNVERIFIED answer - never as a validated one.
            await page.wait_for_selector(
                '[data-testid="unverified-partial-badge"]', timeout=15000
            )
            badge = await page.text_content('[data-testid="unverified-partial-badge"]')
            assert badge is not None and "Unverified" in badge
            # The partial answer is not presented as grounded.
            partial = page.locator(
                'article[aria-label="Assistant message"]',
            ).filter(has=page.locator('[data-testid="unverified-partial-badge"]'))
            await partial.first.wait_for(state="visible", timeout=15000)
            grounded_in_partial = await partial.first.locator(
                "text=grounded in sources"
            ).count()
            assert grounded_in_partial == 0, (
                "interrupted partial must never be presented as grounded"
            )
            # Unvalidated streamed citations must not render as validated
            # source controls on the interrupted partial (citation chips and
            # cards are the only citation UI elements).
            citations_in_partial = await partial.first.locator(
                'button[aria-label^="Open citation"]'
            ).count()
            assert citations_in_partial == 0, (
                "interrupted partial must not present citation cards"
            )
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()


class TestDirective008ProfessionalUi:
    _new_page = staticmethod(_new_page)
    _email = staticmethod(_email)

    """DIRECTIVE 008 Task 6 browser regressions (rendered production UI).

    Covers the professional-experience increments: markdown/table/code
    rendering in messages, conversation search, in-chat file attachments
    uploaded through the REAL document pipeline, and the honest capability
    + model selector (routing chip shows the live decision).
    """

    async def _register_and_enter(self, page, frontend_url: str, email: str) -> None:  # type: ignore[no-untyped-def]
        await page.goto(f"{frontend_url}/register")
        await page.fill("#register-name", "D008 UI")
        await page.fill("#register-email", email)
        await page.fill("#register-password", "correct-horse-battery-staple")
        await page.click("button[type=submit]")
        await page.wait_for_selector("text=Akwaaba", timeout=15000)
        await page.click("text=Start chatting")
        await page.wait_for_selector("#composer-input", timeout=15000)

    async def test_markdown_renders_in_user_message(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            await self._register_and_enter(page, frontend_url, _email("md"))
            markdown_message = (
                "Table check\n\n"
                "| Region | Yield |\n"
                "| --- | --- |\n"
                "| Ashanti | high |\n\n"
                "**bold** and `inline code`\n\n"
                "```python\nprint('ok')\n```"
            )
            await page.fill("#composer-input", markdown_message)
            await page.press("#composer-input", "Enter")
            # The USER bubble renders the markdown (safe renderer): a real
            # table and a real code block appear in the transcript.
            await page.wait_for_selector('[data-testid="markdown-table"]', timeout=15000)
            await page.wait_for_selector('[data-testid="code-copy-button"]', timeout=15000)
            await page.wait_for_selector("text=bold", timeout=15000)
            # The table carries the region header cell.
            await page.wait_for_selector(
                '[data-testid="markdown-table"] >> text=Region', timeout=15000
            )
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_conversation_search_filters_history(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            email = _email("search")
            await self._register_and_enter(page, frontend_url, email)

            # Two conversations with distinguishable first messages.
            await page.fill("#composer-input", "cocoa throughput fixture")
            await page.press("#composer-input", "Enter")
            await page.wait_for_selector("text=grounded in sources", timeout=30000)
            await page.click('button:has-text("New chat")')
            await page.wait_for_selector("#composer-input", timeout=15000)
            await page.fill("#composer-input", "storage depot question")
            await page.press("#composer-input", "Enter")
            await page.wait_for_selector("text=not grounded", timeout=30000)

            # Search: one of the two titles matches "cocoa".
            await page.fill("#conversation-search", "cocoa")
            await page.wait_for_selector('[data-testid="conversation-search-count"]', timeout=15000)
            count_text = await page.text_content('[data-testid="conversation-search-count"]')
            assert count_text is not None and count_text.startswith("1 of 2"), count_text
            # Clearing the query restores both.
            await page.fill("#conversation-search", "")
            await page.wait_for_timeout(200)
            rows = await page.locator('nav[aria-label="Conversation history"] button').count()
            assert rows >= 2, f"expected both conversations visible, got {rows}"
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_attachment_uploads_through_document_pipeline(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            import tempfile

            email = _email("attach")
            await self._register_and_enter(page, frontend_url, email)

            with tempfile.NamedTemporaryFile(
                suffix=".csv", mode="w", delete=False
            ) as handle:
                handle.write("region,yield\nAshanti,1200\n")
                attachment_path = handle.name

            await page.set_input_files("#composer-attachment-input", attachment_path)
            # The chip confirms the REAL pipeline stored the document.
            await page.wait_for_selector("text=in library", timeout=20000)
            # Send the message with the attachment riding along.
            await page.fill("#composer-input", "what does the attached sheet say")
            await page.press("#composer-input", "Enter")
            await page.wait_for_selector('[data-testid="message-attachment"]', timeout=20000)
            await page.wait_for_selector(
                '[data-testid="message-attachment"] >> text=.csv', timeout=15000
            )
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

    async def test_capability_panel_is_honest_and_routes_are_visible(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        launcher, browser, context, page = await _new_page(frontend_url)
        try:
            email = _email("caps")
            await self._register_and_enter(page, frontend_url, email)

            # The capability selector opens the honest matrix.
            await page.click('[data-testid="capability-selector-button"]')
            await page.wait_for_selector('[data-testid="capability-panel"]', timeout=15000)
            await page.wait_for_selector("text=Platform capabilities", timeout=15000)
            # Unavailable capabilities say so honestly.
            await page.wait_for_selector(
                '[data-testid="capability-panel"] >> text=no code-capable model provider',
                timeout=15000,
            )
            await page.wait_for_selector(
                '[data-testid="capability-panel"] >> text=no translation engine',
                timeout=15000,
            )
            # The serving note never claims a neural model.
            await page.wait_for_selector(
                '[data-testid="capability-panel"] >> text=/deterministic/i',
                timeout=15000,
            )
            await page.keyboard.press("Escape")

            # A pure-arithmetic message routes to the verified calculator
            # and the routing chip in the header shows it.
            await page.fill("#composer-input", "2 + 3 * 4")
            await page.press("#composer-input", "Enter")
            await page.wait_for_selector(
                '[data-testid="capability-selector-button"] >> text=Mathematical reasoning',
                timeout=30000,
            )
            await page.wait_for_selector(
                '[data-testid="capability-selector-button"] >> text=/verified-calculator/i',
                timeout=15000,
            )
            # The verified tool answer itself renders. The locator is
            # SCOPED to assistant messages and matches the literal
            # "expression = result" fragment: an unscoped text=14 also
            # matches the generated user email (ui-e2e-caps-147353@...),
            # which on slower hosted runners resolves first and stalls
            # the wait (observed as a real hosted-CI failure).
            await page.wait_for_selector(
                'article[aria-label="Assistant message"] >> text=/2 \\+ 3 \\* 4 = 14/',
                timeout=30000,
            )
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()


async def _new_page_with_viewport(frontend_url: str, width: int, height: int):  # type: ignore[no-untyped-def]
    """A real Chromium page pinned to an explicit viewport size."""
    from playwright.async_api import async_playwright

    launcher = await async_playwright().start()
    browser = await launcher.chromium.launch()
    context = await browser.new_context(viewport={"width": width, "height": height})
    page = await context.new_page()
    await page.goto(frontend_url)
    return launcher, browser, context, page


class TestDirective011WorkspaceSurfaces:
    _new_page_with_viewport = staticmethod(_new_page_with_viewport)
    _email = staticmethod(_email)

    """DIRECTIVE 011 Task 6: the interactive Lumi workspace surfaces.

    ONE genuine journey driven through the RENDERED production UI at BOTH a
    desktop viewport (1280x800) and a mobile viewport (390x844): login ->
    Lumi Code (create project, add file, static checks) -> Lumi Research
    (create session) -> Lumi Documents (upload a small text file, run the
    deterministic summary, see the honest structured-extraction refusal)
    -> the feedback + incident form is visible. Every assertion uses
    selectors SCOPED to the surface containers (the CI lesson from the
    capability test: unscoped text= matches resolve unpredictably).
    """

    async def _register_and_enter(self, page, frontend_url: str, email: str) -> None:  # type: ignore[no-untyped-def]
        await page.goto(f"{frontend_url}/register")
        await page.fill("#register-name", "Surfaces E2E")
        await page.fill("#register-email", email)
        await page.fill("#register-password", "correct-horse-battery-staple")
        await page.click("button[type=submit]")
        await page.wait_for_selector("text=Akwaaba", timeout=15000)
        await page.click("text=Start chatting")
        await page.wait_for_selector("#composer-input", timeout=15000)

    async def _login_and_enter(self, page, frontend_url: str, email: str) -> None:  # type: ignore[no-untyped-def]
        await page.goto(f"{frontend_url}/login")
        await page.fill("#login-email", email)
        await page.fill("#login-password", "correct-horse-battery-staple")
        await page.click("button[type=submit]")
        await page.wait_for_selector("#composer-input", timeout=15000)

    async def _open_workspace(self, page, card_text: str, open_text: str, surface: str) -> None:  # type: ignore[no-untyped-def]
        """Open a workspace surface through the registry: card -> Open."""
        await page.click('button[aria-label="Open Lumi workspaces"]')
        await page.wait_for_selector('ul[aria-label="Lumi workspaces"]', timeout=15000)
        await page.click(f'ul[aria-label="Lumi workspaces"] button:has-text("{card_text}")')
        await page.wait_for_selector(
            f'section[aria-live="polite"] button:has-text("{open_text}")', timeout=15000
        )
        await page.click(f'section[aria-live="polite"] button:has-text("{open_text}")')
        await page.wait_for_selector(surface, timeout=15000)

    async def _surfaces_journey(self, page, label: str) -> None:  # type: ignore[no-untyped-def]
        # --- Lumi Code: honest availability note, create project, add a
        # file, and run the deterministic static checks on it.
        await self._open_workspace(
            page, "Lumi Code", "Open Lumi Code", '[data-testid="code-workspace"]'
        )
        await page.wait_for_selector(
            '[data-testid="code-model-tools-unavailable"]', timeout=15000
        )
        await page.wait_for_selector(
            '[data-testid="code-model-tools-unavailable"] >> text=not yet available',
            timeout=15000,
        )
        project_name = f"e2e code project {label}"
        await page.fill("#code-project-name", project_name)
        await page.click('[data-testid="create-project"]')
        await page.wait_for_selector(
            f'ul[aria-label="Your code projects"] button:has-text("{project_name}")',
            timeout=15000,
        )
        await page.fill("#code-file-path", "hello.py")
        await page.fill("#code-file-content", "print('hello')\n")
        await page.click('[data-testid="save-file"]')
        await page.wait_for_selector(
            'ul[aria-label="Project file list"] >> text=hello.py', timeout=15000
        )
        await page.wait_for_selector('[data-testid="active-file"]', timeout=15000)
        await page.click('[data-testid="run-static-checks"]')
        await page.wait_for_selector('[data-testid="static-checks-result"]', timeout=15000)
        await page.wait_for_selector(
            '[data-testid="static-checks-result"] >> text=python-syntax', timeout=15000
        )
        await page.wait_for_selector(
            '[data-testid="static-checks-result"] >> text=passed', timeout=15000
        )
        # Exercise the real focus-loss case after static checks.
        await page.evaluate("document.activeElement?.blur()")
        await page.keyboard.press("Escape")
        await page.wait_for_selector('[data-testid="code-workspace"]', state="hidden")

        # --- Lumi Research: honest unavailability note + create a session.
        await self._open_workspace(
            page, "Lumi Research", "Open Lumi Research", '[data-testid="research-workspace"]'
        )
        await page.wait_for_selector(
            '[data-testid="research-model-unavailable"]', timeout=15000
        )
        await page.wait_for_selector(
            '[data-testid="research-model-unavailable"] >> text=web discovery',
            timeout=15000,
        )
        session_title = f"e2e research session {label}"
        await page.fill("#research-session-title", session_title)
        await page.click('[data-testid="create-research-session"]')
        await page.wait_for_selector(
            f'ul[aria-label="Your research sessions"] button:has-text("{session_title}")',
            timeout=15000,
        )
        await page.keyboard.press("Escape")

        # --- Lumi Documents: upload a small text file, run the
        # deterministic extractive summary, and see the honest refusal for
        # structured extraction on a non-tabular document.
        await self._open_workspace(
            page, "Lumi Documents", "Open Lumi Documents", 'section[aria-label="Upload a document"]'
        )
        import tempfile

        document_text = (
            "Ghana cocoa production reached record levels in the recent season.\n"
            "Farmers in Ashanti reported strong harvests.\n"
            "The cocoa board published new pricing guidance.\n"
            "Mobile money interoperability improved rural payments.\n"
            "Textile exports grew steadily across the region.\n"
        )
        with tempfile.NamedTemporaryFile(
            suffix=f"-{label}.txt", mode="w", delete=False
        ) as handle:
            handle.write(document_text)
            document_path = handle.name
        import os

        document_name = os.path.basename(document_path)
        await page.set_input_files("#documents-upload-input", document_path)
        await page.wait_for_selector(
            f'section[aria-label="Your documents"] >> text={document_name}', timeout=20000
        )
        # Scope every per-document selector to THIS document's row: the
        # tenant library grows across the desktop and mobile journeys.
        document_row = f'li:has-text("{document_name}")'
        await page.click(f'{document_row} >> [data-testid="doc-summary"]')
        await page.wait_for_selector('[data-testid="doc-analysis-result"]', timeout=20000)
        await page.wait_for_selector(
            '[data-testid="doc-analysis-result"] >> text=deterministic-extractive-v1',
            timeout=15000,
        )
        # The honest unavailable state for a non-tabular document: the
        # backend refuses structured extraction with the concrete reason.
        await page.click(f'{document_row} >> button:has-text("Structured")')
        await page.wait_for_selector(
            '[data-testid="doc-analysis-panel"] '
            '>> text=structured extraction is implemented for csv/xlsx',
            timeout=20000,
        )
        await page.keyboard.press("Escape")

        # --- Feedback: the form surface is reachable and rendered.
        await page.click('[data-testid="open-feedback"]')
        await page.wait_for_selector('[data-testid="feedback-panel"]', timeout=15000)
        await page.wait_for_selector("#feedback-message", timeout=15000)
        await page.wait_for_selector(
            '[data-testid="feedback-panel"] >> text=Your submissions', timeout=15000
        )

    async def test_workspace_surfaces_journey_desktop_and_mobile(
        self, rendered_stack: tuple[str, str]
    ) -> None:
        frontend_url, _backend = rendered_stack
        email = _email("surfaces")

        # Desktop viewport (1280x800): register through the rendered form,
        # then drive the full journey.
        launcher, browser, context, page = await _new_page_with_viewport(
            frontend_url, 1280, 800
        )
        try:
            await self._register_and_enter(page, frontend_url, email)
            await self._surfaces_journey(page, "desktop")
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()

        # Mobile viewport (390x844): log in through the rendered form on a
        # fresh context, open the conversations drawer, then drive the same
        # journey.
        launcher, browser, context, page = await _new_page_with_viewport(
            frontend_url, 390, 844
        )
        try:
            await self._login_and_enter(page, frontend_url, email)
            await page.click('button[aria-label="Open conversations menu"]')
            await self._surfaces_journey(page, "mobile")
        finally:
            await context.close()
            await browser.close()
            await launcher.stop()
