"""Sandboxed code-execution interfaces for Lumi Code (DIRECTIVE 007 Task 3).

HARD RULE: tenant code NEVER runs inside the platform's own process. There
is no subprocess, no eval, no shell on any path here. Execution exists ONLY
as an interface to an external, operator-operated sandbox service:

  * default: no sandbox configured -> every execution request refuses with
    :class:`ExecutionUnavailable` and a concrete reason;
  * opt-in: the operator configures ``LIGHTWORLD_CODE_SANDBOX_URL`` AND sets
    ``LIGHTWORLD_CODE_SANDBOX_VERIFIED=true`` after independently verifying
    the sandbox's isolation contract. Only then is HTTP execution active,
    and every job still carries hard caps (bounded source, bounded
    timeout) and the sandbox identity in the result provenance.

The platform itself remains unprivileged: even the verified path forwards
the source to the EXTERNAL sandbox and stores only the sandbox-reported
result, clearly labelled as produced by that sandbox.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

MAX_SANDBOX_SOURCE_CHARS = 100_000
MAX_SANDBOX_TIMEOUT_SECONDS = 30.0
SUPPORTED_SANDBOX_LANGUAGES = frozenset(
    {"python", "javascript", "typescript", "bash", "go", "rust"}
)


class ExecutionUnavailable(Exception):
    """No verified sandbox runtime is available (honest, fail-closed)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class SandboxedExecutionRequest:
    language: str
    source: str
    timeout_seconds: float = 10.0

    def validated(self) -> tuple[bool, str]:
        if self.language not in SUPPORTED_SANDBOX_LANGUAGES:
            return False, (
                f"language {self.language!r} is not supported by the sandbox "
                "interface (supported: "
                f"{sorted(SUPPORTED_SANDBOX_LANGUAGES)})"
            )
        if not self.source.strip():
            return False, "empty source is refused"
        if len(self.source) > MAX_SANDBOX_SOURCE_CHARS:
            return False, (
                f"source exceeds the sandbox limit "
                f"({MAX_SANDBOX_SOURCE_CHARS} characters)"
            )
        if not (0 < self.timeout_seconds <= MAX_SANDBOX_TIMEOUT_SECONDS):
            return False, (
                f"timeout_seconds must be within (0, {MAX_SANDBOX_TIMEOUT_SECONDS}]"
            )
        return True, ""


class SandboxedExecutionProvider(Protocol):
    """Protocol for operator-operated sandbox runtimes."""

    name: str

    async def execute(self, request: SandboxedExecutionRequest) -> dict[str, object]:
        ...


class UnavailableExecutor:
    """The honest default: refuses every request with a concrete reason."""

    name = "unavailable"

    async def execute(self, request: SandboxedExecutionRequest) -> dict[str, object]:
        raise ExecutionUnavailable(
            "sandboxed code execution is not available: no sandbox runtime "
            "is configured on this deployment. The platform never executes "
            "tenant code in its own process."
        )


class HttpSandboxExecutor:
    """Forwards source to the operator-verified external sandbox over HTTP.

    Requires BOTH the endpoint and the operator verification flag - the
    same fail-closed gate used by every external integration on this
    platform.
    """

    name = "http-sandbox-v1"

    def __init__(self, *, endpoint: str, api_key: str = "", timeout: float = 45.0) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout

    async def execute(self, request: SandboxedExecutionRequest) -> dict[str, object]:
        import httpx

        ok, reason = request.validated()
        if not ok:
            raise ExecutionUnavailable(reason)
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        job_id = str(uuid.uuid4())
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._endpoint}/v1/execute",
                    json={
                        "job_id": job_id,
                        "language": request.language,
                        "source": request.source,
                        "timeout_seconds": request.timeout_seconds,
                    },
                    headers=headers,
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ExecutionUnavailable(
                f"sandbox runtime unreachable or unreadable: {exc}"
            ) from exc
        return {
            "job_id": job_id,
            "sandbox": self.name,
            "sandbox_endpoint": self._endpoint,
            "status": payload.get("status", "unknown"),
            "stdout": str(payload.get("stdout", ""))[:20_000],
            "stderr": str(payload.get("stderr", ""))[:20_000],
            "exit_code": payload.get("exit_code"),
            "note": (
                "Result reported by the external sandbox; the platform "
                "itself did not execute the source."
            ),
        }


def build_code_executor(
    *, sandbox_url: str | None, sandbox_verified: bool, sandbox_api_key: str = ""
) -> SandboxedExecutionProvider:
    """Build the executor from settings (unavailable unless fully
    configured AND operator-verified - fail-closed)."""
    if sandbox_url and sandbox_verified:
        return HttpSandboxExecutor(endpoint=sandbox_url, api_key=sandbox_api_key)
    return UnavailableExecutor()
