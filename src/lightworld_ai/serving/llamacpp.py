"""Genuine llama.cpp serving engine (DIRECTIVE 011 recovery integration).

The engine binds ONE immutable GGUF artifact to ONE real llama-server
process and satisfies the SAME serving-engine contract the existing
engines honour (DIRECTIVE 008/010/011):

* **Immutable GGUF artifact verification** - the artifact is evidenced by
  STREAMING sha256 reads (1 MiB chunks through ``hash_single_file``; no
  whole-file buffer is ever retained) over the canonical record scheme
  (``path\\0size\\0digest\\n``). ``.gguf`` IS a gateway weight suffix, so
  the gateway's independent ``hash_weight_files`` recomputation and the
  engine's loaded-bytes evidence cover the IDENTICAL record set and the
  runtime identity comparison holds. The launcher refuses to start unless
  the operator's expected manifest hash matches the on-disk bytes
  (fail-closed; a model NAME is never proof of loaded weights).
* **Genuine llama.cpp runtime** - model output is produced ONLY by the
  llama-server process this engine launches with an explicit argv (no
  shell); the engine itself never fabricates a single token. The spawned
  server is authenticated with an ephemeral random API key and every
  engine->server request carries it (authenticated streaming).
* **Model-native chat-template rendering** - llama-server runs with
  ``--jinja`` so the GGUF's EMBEDDED chat template renders the prompt
  server-side; the engine records whether a template exists (honest
  label, never fabricated). Qwen3 thinking mode is disabled through the
  template kwargs (``enable_thinking=false``), matching the operational
  non-thinking policy of the frozen baselines; ``reasoning_content`` is
  never yielded into the answer stream (counted honestly instead).
* **Genuine streaming** - completion deltas are yielded AS llama-server
  emits them (SSE chunks); nothing is post-chunked after a blocking call.
* **Special-token removal** - control tokens (``<|im_start|>`` etc.) are
  stripped from served text, including tokens split across chunk
  boundaries; honest counters record what was removed.
* **Cancellation** - the runtime's stop hook is consulted between chunks
  and cancelling closes the HTTP stream, which aborts the SERVER-SIDE
  generation compute (llama-server cancels its slot task on client
  disconnect) - not merely the consumed stream.
* **Context management** - the engine's token counter uses the GGUF's
  own tokenizer through llama-server's ``/tokenize`` endpoint, so the
  runtime's context budgeting measures with the REAL artifact tokenizer.

A ``base_url`` construction (attach mode) exists ONLY for tests and
verification harnesses that already run a llama-server; it is labelled
``attach-external`` in the evidence and never claims a spawned process.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any

import httpx

from lightworld_ai.gateway.weight_verification import hash_single_file
from lightworld_ai.serving.engines import (
    LLAMACPP_ENGINE,
    READ_MODE_STREAMING,
    LoadedArtifactEvidence,
    ServingEngineError,
)

# Control tokens that must never leak into served text (defensive strip;
# llama-server normally detokenizes them separately).
_SPECIAL_TOKEN_RE = re.compile(r"<\|(?:im_start|im_end|endoftext|im_sep)\|>")
# A chunk may END in the middle of a special token ("<|im_", "<|im_end")
# - the partial suffix is carried to the next chunk and the final
# remainder is flushed unchanged (it was never a COMPLETE control token).
_PARTIAL_SPECIAL_RE = re.compile(r"<\|[A-Za-z_]{0,24}$")
_MAX_SPECIAL_TOKEN_LENGTH = 32


def strip_special_tokens(text: str) -> tuple[str, str, int]:
    """Strip complete control tokens; return (text, carry, stripped_count)."""
    stripped = len(_SPECIAL_TOKEN_RE.findall(text))
    text = _SPECIAL_TOKEN_RE.sub("", text)
    carry = ""
    tail = text[-_MAX_SPECIAL_TOKEN_LENGTH:]
    match = _PARTIAL_SPECIAL_RE.search(tail)
    if match is not None:
        candidate = match.group(0)
        carry = candidate
        text = text[: len(text) - len(candidate)]
    return text, carry, stripped


class LlamaCppEngine:
    """Serve a genuine GGUF model through a real llama-server process."""

    kind = LLAMACPP_ENGINE
    token_counter_kind = "gguf-embedded-tokenizer"  # noqa: S105 - label

    def __init__(
        self,
        *,
        server_bin: str | Path | None = None,
        host: str = "127.0.0.1",
        port: int = 8022,
        threads: int = 2,
        context_window_tokens: int = 4096,
        api_key: str = "",
        extra_server_args: Sequence[str] = (),
        disable_thinking: bool = True,
        temperature: float = 0.0,
        startup_timeout_seconds: float = 900.0,
        request_timeout_seconds: float = 300.0,
        base_url: str = "",
    ) -> None:
        self._server_bin = Path(server_bin) if server_bin else None
        self._base_url = base_url.rstrip("/") if base_url else ""
        if not self._base_url and self._server_bin is None:
            raise ServingEngineError(
                "llama.cpp engine needs server_bin (spawn the real runtime) "
                "or base_url (attach to a running one); refusing to "
                "construct an engine that cannot reach any llama-server"
            )
        if self._base_url and self._server_bin is not None:
            raise ServingEngineError(
                "pass either server_bin or base_url, not both"
            )
        self._host = host
        self._port = int(port)
        self._threads = max(1, int(threads))
        self._context_window_tokens = max(1, int(context_window_tokens))
        self._api_key = api_key.strip() or secrets.token_urlsafe(32)
        self._extra_server_args = [str(arg) for arg in extra_server_args]
        self._chat_template_kwargs: dict[str, Any] | None = (
            {"enable_thinking": False} if disable_thinking else None
        )
        self._temperature = float(temperature)
        self._startup_timeout_seconds = max(5.0, float(startup_timeout_seconds))
        self._request_timeout_seconds = max(5.0, float(request_timeout_seconds))
        # Load state.
        self._process: subprocess.Popen[bytes] | None = None
        self._stderr_file: Any = None
        self._gguf_path: Path | None = None
        self._loaded_evidence: LoadedArtifactEvidence | None = None
        self._last_template_mode = ""
        self._special_tokens_stripped = 0
        self._reasoning_chunks_dropped = 0
        self._server_version = ""
        self._server_mode = ""
        self._props: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Introspection (honest evidence surfaces).
    # ------------------------------------------------------------------
    @property
    def context_window_tokens(self) -> int:
        return self._context_window_tokens

    @property
    def last_template_mode(self) -> str:
        """Prompt-rendering mode of the loaded GGUF's embedded template."""
        return self._last_template_mode

    @property
    def special_tokens_stripped(self) -> int:
        """Complete control tokens removed from served text so far."""
        return self._special_tokens_stripped

    @property
    def reasoning_chunks_dropped(self) -> int:
        """Reasoning deltas seen and NOT yielded (non-thinking policy)."""
        return self._reasoning_chunks_dropped

    @property
    def process_alive(self) -> bool:
        """Whether the spawned llama-server process is still running."""
        if self._base_url:
            return True
        return self._process is not None and self._process.poll() is None

    # ------------------------------------------------------------------
    # Genuine subprocess memory evidence (read from /proc, never estimated).
    # ------------------------------------------------------------------
    def _proc_status_kib(self, field: bytes) -> int | None:
        if self._base_url or self._process is None:
            return None
        try:
            with open(  # /proc: the kernel's own status file
                f"/proc/{self._process.pid}/status", "rb"
            ) as handle:
                for line in handle:
                    if line.startswith(field):
                        return int(line.split()[1])
        except OSError:  # pragma: no cover - process reaped mid-read
            return None
        return None

    def process_rss_kib(self) -> int | None:
        """Spawned llama-server RSS in KiB (None when attaching, not spawning)."""
        return self._proc_status_kib(b"VmRSS:")

    def process_peak_rss_kib(self) -> int | None:
        """Spawned llama-server peak RSS (VmHWM) in KiB."""
        return self._proc_status_kib(b"VmHWM:")

    @property
    def server_identity(self) -> dict[str, object]:
        """Runtime identity evidence for journey records (key redacted)."""
        return {
            "engine_kind": LLAMACPP_ENGINE,
            "server_mode": self._server_mode or "(not loaded)",
            "server_version": self._server_version,
            "server_bin": str(self._server_bin) if self._server_bin else None,
            "base_url": self._base_url or None,
            "host": self._host,
            "port": self._port,
            "threads": self._threads,
            "context_window_tokens": self._context_window_tokens,
            "template_mode": self._last_template_mode or "(not loaded)",
            "temperature": self._temperature,
            "extra_server_args": list(self._extra_server_args),
            "chat_template_kwargs": (
                dict(self._chat_template_kwargs)
                if self._chat_template_kwargs is not None
                else None
            ),
            "api_key": "(ephemeral; redacted from evidence)",
        }

    # ------------------------------------------------------------------
    # HTTP plumbing (authenticated engine->server requests).
    # ------------------------------------------------------------------
    @property
    def _url_base(self) -> str:
        if self._base_url:
            return self._base_url
        return f"http://{self._host}:{self._port}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _sync_request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        with httpx.Client(timeout=timeout or self._request_timeout_seconds) as client:
            return client.request(
                method,
                self._url_base + path,
                json=json_body,
                headers=self._headers(),
            )

    def _require_loaded(self) -> None:
        if self._loaded_evidence is None:
            raise ServingEngineError("engine has not loaded the artifact yet")
        if (
            not self._base_url
            and self._process is not None
            and self._process.poll() is not None
        ):
            raise ServingEngineError(
                "llama-server process is no longer running (exit "
                f"{self._process.returncode}); refusing to serve"
            )

    def _stderr_tail(self, limit: int = 2048) -> str:
        if self._stderr_file is None:
            return "(no captured stderr)"
        try:
            self._stderr_file.seek(0, os.SEEK_END)
            size = self._stderr_file.tell()
            self._stderr_file.seek(max(0, size - limit))
            return self._stderr_file.read(limit).decode(errors="replace")
        except OSError:  # pragma: no cover - defensive
            return "(stderr unavailable)"

    @staticmethod
    def _probe_server_version(server_bin: Path) -> str:
        try:
            probe = subprocess.run(  # noqa: S603 - explicit argv, no shell
                [str(server_bin), "--version"],
                capture_output=True,
                text=True,
                timeout=15.0,
            )
            lines = (probe.stdout or probe.stderr or "").strip().splitlines()
            return lines[0].strip() if lines else "unknown"
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"

    # ------------------------------------------------------------------
    # Loading: streaming GGUF hash + genuine llama-server start.
    # ------------------------------------------------------------------
    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence:
        """Streaming-hash the GGUF, then start (or attach to) llama-server."""
        if self._loaded_evidence is not None:
            raise ServingEngineError("engine is already loaded")
        resolved = artifact_dir.resolve()
        if not resolved.is_dir():
            raise ServingEngineError(
                f"artifact directory not found: {artifact_dir}"
            )
        ggufs = self._find_gguf_files(resolved)
        if not ggufs:
            raise ServingEngineError(
                f"no .gguf artifact file found under {artifact_dir}; the "
                "llama.cpp engine refuses to serve an artifact it did not load"
            )
        if len(ggufs) > 1:
            names = ", ".join(path.name for path in ggufs)
            raise ServingEngineError(
                f"ambiguous artifact: {len(ggufs)} .gguf files ({names}); "
                "llama-server binds exactly one model file"
            )
        gguf = ggufs[0]
        # IMMUTABLE GGUF VERIFICATION - streaming reads, canonical record
        # scheme, byte-for-byte identical to hash_weight_files over the
        # same directory (the runtime's independent pre-load check).
        digest, size = hash_single_file(gguf)
        relative = str(gguf.relative_to(resolved))
        combined = hashlib.sha256(
            f"{relative}\x00{size}\x00{digest}\n".encode()
        ).hexdigest()
        files = [{"path": relative, "size_bytes": size, "sha256": digest}]
        self._gguf_path = gguf
        if self._base_url:
            self._server_mode = "attach-external"
            self._await_health_bounded()
        else:
            self._spawn_server(gguf)
        self._record_props()
        evidence = LoadedArtifactEvidence(
            engine_kind=LLAMACPP_ENGINE,
            combined_sha256=combined,
            file_count=len(files),
            total_bytes=size,
            files=tuple(files),
            # The tokenizer is EMBEDDED in the GGUF artifact; there is no
            # separate tokenizer file set to hash (honest empty leg - the
            # separate-verification gate stays closed rather than faked).
            tokenizer_sha256="",
            artifact_read_mode=READ_MODE_STREAMING,
        )
        self._loaded_evidence = evidence
        return evidence

    @staticmethod
    def _find_gguf_files(root: Path) -> list[Path]:
        found: list[Path] = []
        for path in sorted(root.rglob("*.gguf")):
            if path.is_symlink():
                raise ServingEngineError(
                    "artifact symlinks are not permitted (immutable binding)"
                )
            if path.is_file():
                found.append(path)
        return found

    def _spawn_server(self, gguf: Path) -> None:
        assert self._server_bin is not None
        if not self._server_bin.is_file():
            raise ServingEngineError(
                f"llama-server binary not found: {self._server_bin}"
            )
        self._server_version = self._probe_server_version(self._server_bin)
        argv = [
            str(self._server_bin),
            "-m",
            str(gguf),
            "--host",
            self._host,
            "--port",
            str(self._port),
            "--ctx-size",
            str(self._context_window_tokens),
            "-t",
            str(self._threads),
            "--api-key",
            self._api_key,
            "--jinja",
            *self._extra_server_args,
        ]
        # stderr -> tempfile (bounded by server usage; read as a tail on
        # demand). Never a PIPE: an undrained pipe would wedge the server.
        self._stderr_file = tempfile.TemporaryFile()
        self._process = subprocess.Popen(  # noqa: S603 - explicit argv, no shell
            argv,
            stdout=subprocess.DEVNULL,
            stderr=self._stderr_file,
            stdin=subprocess.DEVNULL,
        )
        self._server_mode = "spawned-llama-server"
        self._await_health_bounded()
        self._drop_gguf_page_cache()

    def _drop_gguf_page_cache(self) -> None:
        """Drop the GGUF file's page-cache copy (cgroup memory hygiene).

        The engine verified the artifact bytes from disk and the runtime
        loaded them into the llama-server process itself; the kernel's
        page-cache copy of the same bytes is a redundant multi-GiB charge
        under the process tree's cgroup limit and can trigger avoidable
        OOM kills on small hosts. posix_fadvise(DONTNEED) drops the CLEAN
        cached pages of exactly this file - it never touches the loaded
        weights or any other file, and is honest hygiene, not evidence
        manipulation.
        """
        gguf = self._gguf_path
        if gguf is None:  # pragma: no cover - defensive
            return
        try:
            fd = os.open(str(gguf), os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)
        except OSError as exc:  # pragma: no cover - best-effort hygiene
            print(
                f"note: could not drop GGUF page cache ({exc}); continuing",
                file=sys.stderr,
            )

    def _await_health_bounded(self) -> None:
        deadline = time.monotonic() + self._startup_timeout_seconds
        last_error = "no probe performed"
        while time.monotonic() < deadline:
            if (
                not self._base_url
                and self._process is not None
                and self._process.poll() is not None
            ):
                raise ServingEngineError(
                    "llama-server exited before becoming healthy (exit "
                    f"{self._process.returncode}); stderr tail: "
                    f"{self._stderr_tail()}"
                )
            try:
                with httpx.Client(timeout=2.0) as client:
                    response = client.get(f"{self._url_base}/health")
                if response.status_code == 200:
                    return
                last_error = f"health status {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.5)
        raise ServingEngineError(
            "llama-server did not become healthy within "
            f"{self._startup_timeout_seconds}s ({last_error}); stderr tail: "
            f"{self._stderr_tail()}"
        )

    def _record_props(self) -> None:
        try:
            response = self._sync_request("GET", "/props", timeout=10.0)
            response.raise_for_status()
            props = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ServingEngineError(
                f"llama-server /props not readable: {exc}"
            ) from exc
        if not isinstance(props, dict):
            raise ServingEngineError(
                "llama-server /props returned a non-object payload"
            )
        self._props = props
        template = props.get("chat_template")
        self._last_template_mode = (
            "gguf-embedded-chat-template"
            if template
            else "raw-prompt-no-template"
        )

    # ------------------------------------------------------------------
    # Genuine streaming generation with effective cancellation.
    # ------------------------------------------------------------------
    def token_count(self, text: str) -> int:
        """Count tokens with the GGUF's own tokenizer (server /tokenize)."""
        self._require_loaded()
        try:
            response = self._sync_request(
                "POST", "/tokenize", json_body={"content": text}
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ServingEngineError(
                f"tokenizer count through llama-server failed: {exc}"
            ) from exc
        tokens = payload.get("tokens") if isinstance(payload, dict) else None
        if not isinstance(tokens, list):
            raise ServingEngineError(
                "llama-server /tokenize returned no token list; refusing to "
                "guess a token count (honest counting only)"
            )
        return len(tokens)

    async def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]:
        """Stream REAL llama.cpp completions as the server emits them.

        The prompt goes to llama-server as the user message and is
        rendered by the GGUF's OWN embedded chat template (--jinja);
        deltas are yielded the moment they arrive. Cancellation closes
        the HTTP stream which aborts the server-side generation compute.
        """
        self._require_loaded()
        body: dict[str, Any] = {
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": int(max_tokens),
            "stream": True,
            "temperature": self._temperature,
        }
        if self._chat_template_kwargs is not None:
            body["chat_template_kwargs"] = dict(self._chat_template_kwargs)
        carry = ""
        try:
            timeout = httpx.Timeout(self._request_timeout_seconds, connect=10.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self._url_base}/v1/chat/completions",
                    json=body,
                    headers=self._headers(),
                ) as response:
                    if response.status_code != 200:
                        error_body = (
                            (await response.aread()).decode(errors="replace")
                        )[:500]
                        raise ServingEngineError(
                            "llama-server refused the completion (HTTP "
                            f"{response.status_code}): {error_body}"
                        )
                    async for line in response.aiter_lines():
                        if should_stop is not None and should_stop():
                            # CANCELLED: exit the stream context, which
                            # closes the connection and aborts the
                            # server-side generation compute.
                            return
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[len("data:"):].strip()
                        if not data:
                            continue
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except ValueError:
                            continue
                        choices = chunk.get("choices") or []
                        if not isinstance(choices, list) or not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        if delta.get("reasoning_content"):
                            # Non-thinking operational policy: reasoning is
                            # never yielded into the answer stream; it is
                            # counted honestly instead (never fabricated).
                            self._reasoning_chunks_dropped += 1
                        content = delta.get("content")
                        if not content:
                            continue
                        text, carry, stripped = strip_special_tokens(
                            carry + content
                        )
                        self._special_tokens_stripped += stripped
                        if text:
                            yield text
                    # Stream finished: flush any carried partial suffix -
                    # it was never a COMPLETE control token.
                    if carry:
                        yield carry
        except httpx.HTTPError as exc:
            raise ServingEngineError(
                f"llama-server completion stream failed: {exc}"
            ) from exc

    def unload(self) -> None:
        """Terminate the spawned llama-server and clear all loaded state."""
        process = self._process
        self._process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10.0)
            except subprocess.TimeoutExpired:  # pragma: no cover - defensive
                process.kill()
                process.wait(timeout=10.0)
        if self._stderr_file is not None:
            try:
                self._stderr_file.close()
            except OSError:  # pragma: no cover - defensive
                pass
        self._stderr_file = None
        self._loaded_evidence = None
        self._gguf_path = None
        self._last_template_mode = ""
        self._props = {}

    def __del__(self) -> None:  # pragma: no cover - last-resort hygiene
        """Never leak a spawned llama-server past the engine's lifetime."""
        try:
            self.unload()
        except Exception:  # noqa: S110 - destructor must never raise
            pass


__all__ = [
    "LlamaCppEngine",
    "strip_special_tokens",
]
