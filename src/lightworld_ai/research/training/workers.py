"""Controlled multi-worker scheduling (DIRECTIVE 009 Task 1).

Every training job executes in an ISOLATED single-job worker process
(the module ``lightworld_ai.research.training.worker``) with its own
private workdir; this scheduler controls admission and dispatch:

* ``max_workers`` bounds the number of concurrent worker processes -
  submissions beyond the bound QUEUE (controlled scheduling, never an
  unbounded process explosion);
* each worker's state is fully isolated on disk (``workers/<n>/``), so
  two jobs can never share a mutable training backend or state tree -
  the same rule PR #15 enforced for one process is enforced structurally
  across every process;
* cancellation reaches a running worker through the DURABLE marker file
  (cross-process by construction); a queued-not-yet-started submission
  is cancelled by simply dropping it from the queue;
* ``run_to_completion()`` drives the queue deterministically for
  operators and tests.

The scheduler is deliberately synchronous and stdlib-only: it spawns,
tracks and reaps worker subprocesses, and reads each worker's persisted
``state.json`` for ground truth (never in-process claims).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

DETERMINISTIC_REFERENCE = "deterministic-reference"


class WorkerSchedulerError(RuntimeError):
    """The scheduler refused to operate (fail-closed)."""


@dataclass
class QueuedJob:
    """One submission waiting for a worker slot."""

    ticket: int
    manifest: dict[str, object]
    manifest_sha256: str
    requested_by: str
    cancelled: bool = False


@dataclass
class WorkerHandle:
    """One spawned single-job worker process and its private workdir."""

    worker_dir: Path
    process: subprocess.Popen[bytes]  # type: ignore[type-var]
    spec_path: Path
    ticket: int
    job_id: str | None = None
    exit_code: int | None = None
    started_at: float = field(default_factory=time.time)

    def refresh(self) -> WorkerHandle:
        """Read the durable worker pointer + process exit code."""
        pointer = self.worker_dir / "worker.json"
        if self.job_id is None and pointer.is_file():
            try:
                payload = json.loads(pointer.read_text(encoding="utf-8"))
                self.job_id = str(payload.get("job_id", ""))
            except (OSError, ValueError):
                pass
        if self.exit_code is None and self.process.poll() is not None:
            self.exit_code = int(self.process.poll() or 0)
        return self

    def job_state(self) -> dict[str, object] | None:
        """The worker's persisted job state (ground truth on disk)."""
        if self.job_id is None:
            return None
        state_path = self.worker_dir / "jobs" / self.job_id / "state.json"
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        raw = state.get("job", {})
        return dict(raw) if isinstance(raw, dict) else None

    def job_status(self) -> str | None:
        state = self.job_state()
        if state is None:
            return None
        return str(state.get("status", "")) or None


class WorkerScheduler:
    """Spawn isolated single-job workers under a concurrency bound."""

    def __init__(
        self,
        *,
        workdir: Path | str,
        backend_kind: str = DETERMINISTIC_REFERENCE,
        max_workers: int = 1,
        step_delay: float = 0.0,
        poll_interval: float = 0.02,
    ) -> None:
        if max_workers < 1:
            raise WorkerSchedulerError("max_workers must be >= 1")
        self._workdir = Path(workdir)
        self._workdir.mkdir(parents=True, exist_ok=True)
        self._backend_kind = str(backend_kind)
        self._max_workers = int(max_workers)
        self._step_delay = float(step_delay)
        self._poll_interval = max(0.001, float(poll_interval))
        self._queue: deque[QueuedJob] = deque()
        self._active: list[WorkerHandle] = []
        self._finished: list[WorkerHandle] = []
        self._ticket_seq = 0
        self._worker_seq = 0

    # ------------------------------------------------------------------
    # Submission + admission control.
    # ------------------------------------------------------------------
    def submit(
        self,
        *,
        manifest: dict[str, object],
        manifest_sha256: str,
        requested_by: str,
    ) -> int:
        """Queue a job for the next free isolated worker slot."""
        self._ticket_seq += 1
        self._queue.append(
            QueuedJob(
                ticket=self._ticket_seq,
                manifest=manifest,
                manifest_sha256=manifest_sha256,
                requested_by=requested_by,
            )
        )
        return self._ticket_seq

    def queued(self) -> list[int]:
        return [item.ticket for item in self._queue if not item.cancelled]

    def active_count(self) -> int:
        return len(self._active)

    def finished(self) -> list[WorkerHandle]:
        return list(self._finished)

    def cancel(self, ticket: int) -> bool:
        """Cancel a queued OR running job (durable across processes).

        Queued jobs are dropped before ever spawning; a RUNNING worker
        receives the durable marker file in its private workdir, which
        its executor loop honors at the next step boundary.
        """
        for item in self._queue:
            if item.ticket == ticket and not item.cancelled:
                item.cancelled = True
                return True
        for handle in self._active:
            if handle.ticket == ticket:
                if handle.job_id is None:
                    handle.refresh()
                if handle.job_id:
                    marker = (
                        handle.worker_dir
                        / "jobs"
                        / handle.job_id
                        / "cancel.requested"
                    )
                    try:
                        marker.write_text(
                            str(int(time.time())), encoding="utf-8"
                        )
                        return True
                    except OSError:  # pragma: no cover - defensive
                        return False
        return False

    # ------------------------------------------------------------------
    # Spawning + reaping.
    # ------------------------------------------------------------------
    def _spawn_next(self) -> bool:
        """Spawn the next queued job if a worker slot is free."""
        while self._queue and self._queue[0].cancelled:
            self._queue.popleft()  # cancelled-before-start: never spawns
        if not self._queue or self.active_count() >= self._max_workers:
            return False
        queued = self._queue.popleft()
        self._worker_seq += 1
        worker_dir = self._workdir / "workers" / f"w{self._worker_seq}"
        worker_dir.mkdir(parents=True, exist_ok=True)
        spec_path = worker_dir / "spec.json"
        spec_path.write_text(
            json.dumps(
                {
                    "manifest": queued.manifest,
                    "manifest_sha256": queued.manifest_sha256,
                    "requested_by": queued.requested_by,
                }
            ),
            encoding="utf-8",
        )
        command = [
            sys.executable,
            "-m",
            "lightworld_ai.research.training.worker",
            "--spec",
            str(spec_path),
            "--workdir",
            str(worker_dir),
            "--backend-kind",
            self._backend_kind,
            "--step-delay",
            str(self._step_delay),
        ]
        # The worker subprocess must import lightworld_ai even when the
        # scheduler itself was loaded via PYTHONPATH=<repo>/src instead
        # of an installed package.
        env = os.environ.copy()
        src_dir = Path(__file__).resolve().parents[3]
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{src_dir}{os.pathsep}{existing}" if existing else str(src_dir)
        )
        process = subprocess.Popen(  # noqa: S603 - explicit argv
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        handle = WorkerHandle(
            worker_dir=worker_dir,
            process=process,
            spec_path=spec_path,
            ticket=queued.ticket,
        )
        self._active.append(handle)
        return True

    def _reap_once(self) -> None:
        """Move exited workers from active to finished."""
        still_active: list[WorkerHandle] = []
        for handle in self._active:
            handle.refresh()
            if handle.exit_code is None:
                still_active.append(handle)
            else:
                self._finished.append(handle)
        self._active = still_active

    def step(self) -> None:
        """One scheduling beat: reap finished workers, spawn new ones."""
        self._reap_once()
        while self._spawn_next():
            pass

    def run_to_completion(self, *, timeout: float = 60.0) -> None:
        """Drive the queue until every job has a finished worker."""
        deadline = time.monotonic() + timeout
        while self._queue or self._active:
            if time.monotonic() > deadline:
                raise WorkerSchedulerError(
                    f"scheduler did not drain within {timeout}s "
                    f"({len(self._queue)} queued, {len(self._active)} active)"
                )
            self.step()
            time.sleep(self._poll_interval)

    def shutdown(self, *, force: bool = False) -> None:
        """Terminate any still-running workers (operator-initiated)."""
        for handle in self._active:
            if handle.process.poll() is None:
                if force:
                    handle.process.kill()
                else:
                    handle.process.terminate()
        for handle in self._active:
            try:
                handle.process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover
                handle.process.kill()


__all__ = [
    "DETERMINISTIC_REFERENCE",
    "QueuedJob",
    "WorkerHandle",
    "WorkerScheduler",
    "WorkerSchedulerError",
]
