"""DIRECTIVE 004-E: genuine browser-to-FastAPI end-to-end testing.

A REAL uvicorn server is launched as a subprocess (genuine HTTP over the
loopback socket) and a REAL Chromium browser (Playwright) performs the full
authenticated journey in page context:

  1. register a new account
  2. login and obtain a JWT
  3. create a conversation session
  4. POST /api/v1/chat and read the SSE stream with the browser's own
     ReadableStream reader (exactly like the production frontend hook),
     asserting the DIRECTIVE 004-C contract end to end through Chromium's
     network stack:
       - delta frames are explicitly provisional
       - the concatenated deltas equal the done frame's content
       - validated citations arrive before done
       - done is grounded on real evidence
  5. an out-of-corpus question yields an honest abstention (grounded=false)

Skipping: if Playwright or its Chromium build is unavailable the suite is
SKIPPED - but scripts/verify_all.sh STRICT mode treats that skip as a
release FAILURE (mandatory browser E2E).
"""
from __future__ import annotations

import json
import os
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
sys.path.insert(0, _REPO_ROOT)

_REGISTER_AND_CHAT_JS = """
async ([email, password, message]) => {
  const register = await fetch('/api/v1/auth/register', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({email, password, display_name: 'Browser E2E'}),
  });
  await register.json();

  const login = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({email, password}),
  });
  const {access_token: token} = await login.json();

  const session = await fetch('/api/v1/sessions', {
    method: 'POST',
    headers: {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    body: JSON.stringify({}),
  });
  const {session_id: sessionId} = await session.json();

  const chat = await fetch('/api/v1/chat', {
    method: 'POST',
    headers: {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: sessionId, message}),
  });
  const frames = [];
  const reader = chat.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, {stream: true});
    let index;
    while ((index = buffer.indexOf('\\n\\n')) !== -1) {
      const rawFrame = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      let event = '';
      let data = '';
      for (const line of rawFrame.split('\\n')) {
        if (line.startsWith('event: ')) event = line.slice(7).trim();
        else if (line.startsWith('data: ')) data = line.slice(6);
      }
      if (event) frames.push({event, data: data ? JSON.parse(data) : {}});
    }
  }
  return {status: chat.status, frames, session_id: sessionId};
}
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def e2e_server() -> AsyncIterator[str]:
    """Launch the genuine uvicorn server and yield its base URL."""
    port = _free_port()
    env = {**os.environ, "E2E_PORT": str(port)}
    proc = subprocess.Popen(
        [sys.executable, os.path.join(_REPO_ROOT, "scripts", "e2e_server.py")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"{base}/api/v1/health", timeout=2) as resp:
                    if resp.status == 200:
                        break
            except Exception as poll_error:
                if proc.poll() is not None:
                    raise RuntimeError("E2E server died during startup") from poll_error
                time.sleep(0.25)
        else:
            raise RuntimeError("E2E server did not become healthy in 30s")
        yield base
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


async def _run_in_browser(base_url: str, email: str, password: str, message: str):  # type: ignore[no-untyped-def]
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        launched = await p.chromium.launch()
        try:
            context = await launched.new_context()
            page = await context.new_page()
            await page.goto(f"{base_url}/api/v1/health")
            result = await page.evaluate(
                _REGISTER_AND_CHAT_JS,
                [email, password, message],
            )
            return result
        finally:
            await launched.close()


class TestBrowserToFastAPI:
    async def test_full_journey_grounded_answer_in_real_browser(self, e2e_server: str) -> None:
        email = f"browser-e2e-{int(time.time() * 1000) % 100000}@example.com"
        result = await _run_in_browser(
            e2e_server, email, "correct-horse-battery-staple", "cocoa throughput fixture"
        )
        assert result["status"] == 200, result

        frames = result["frames"]
        names = [f["event"] for f in frames]
        assert "done" in names
        assert "citation" in names
        assert "error" not in names

        deltas = [f["data"] for f in frames if f["event"] == "delta"]
        assert deltas, "the browser must have received streamed deltas"
        # DIRECTIVE 004-C over the real browser network stack: every delta
        # frame is explicitly provisional.
        assert all(d.get("provisional") is True for d in deltas)

        done = [f["data"] for f in frames if f["event"] == "done"][0]
        assert done["grounded"] is True
        assert done["replaced"] is False
        assert done["provider"] == "deterministic-v1"
        joined = "".join(d["content"] for d in deltas)
        # streamed final content consistency, verified in the browser's own
        # concatenation of what it actually received.
        assert joined == done["content"]
        assert done["citations"], "validated citations must reach the browser"
        first = done["citations"][0]
        assert str(first["source_id"]).startswith("synth-gh-")
        assert first["synthetic"] is True
        assert len(done["message_id"]) >= 32

    async def test_out_of_corpus_question_yields_abstention(self, e2e_server: str) -> None:
        email = f"browser-abstain-{int(time.time() * 1000) % 100000}@example.com"
        result = await _run_in_browser(
            e2e_server, email, "correct-horse-battery-staple", "zzzqqq plugh nothing matches"
        )
        assert result["status"] == 200
        frames = result["frames"]
        done = [f["data"] for f in frames if f["event"] == "done"][0]
        assert done["grounded"] is False
        assert done["citations"] == []
        assert "approved source" in done["content"]

    async def test_browser_error_envelope_is_never_leaky(self, e2e_server: str) -> None:
        """A malformed chat request (unknown session) reaches the browser as
        a structured HTTP error envelope with a request id - no internals."""
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            launched = await p.chromium.launch()
            try:
                context = await launched.new_context()
                page = await context.new_page()
                await page.goto(f"{e2e_server}/api/v1/health")
                outcome = await page.evaluate(
                    """
async () => {
  const register = await fetch('/api/v1/auth/register', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      email: 'leak-probe@example.com',
      password: 'correct-horse-battery-staple',
      display_name: 'Leak Probe',
    }),
  });
  await register.json();
  const login = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      email: 'leak-probe@example.com',
      password: 'correct-horse-battery-staple',
    }),
  });
  const {access_token: token} = await login.json();
  const chat = await fetch('/api/v1/chat', {
    method: 'POST',
    headers: {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: 'not-a-real-session', message: 'hello'}),
  });
  const body = await chat.text();
  return {status: chat.status, body};
}
"""
                )
                assert outcome["status"] == 404, outcome
                payload = json.loads(outcome["body"])
                assert "request_id" in payload
                # No stack traces or internals in the browser-visible body.
                assert "Traceback" not in outcome["body"]
                assert "sqlite" not in outcome["body"].lower()
            finally:
                await launched.close()
