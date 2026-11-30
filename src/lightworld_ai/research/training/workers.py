"""Controlled multi-worker scheduling (DIRECTIVE 009 Task 1).

Every training job executes in an ISOLATED single-job worker process
(the module ``lightworld_ai.research.training.worker``) with its own
private workdir; this scheduler controls admission and dispatch:

* ``max_workers`` bounds the number of concurrent worker processes -
  submissions beyond the bound QUEUE (controlled scheduling, never an
  unbounded process explosion);
* each worker's state is fully isolated on disk, and the worker
  directory NAME is unique per spawn (sequence + scheduler PID +
  millisecond timestamp, plus an init-time scan that bumps the sequence
  past every existing directory) - a RESTARTED scheduler can never
  reuse or overwrite another incarnation's worker directory
  (worker-directory isolation across scheduler restarts);
* worker subprocess stdout/stderr drain into a per-worker LOG FILE
  (``worker.log``) instead of OS pipes - a chatty worker can never
  fill a pipe buffer and wedge itself (subprocess log drainage);
* cancellation reaches a running worker through the DURABLE marker file
  (cross-process by construction); a queued-not-yet-started submission
  is cancelled by simply dropping it from the queue;
* WALL-CLOCK budgets are enforced at the SCHEDULER level as well as
  inside the worker: a workload whose authorized budget
  (``resource_limits.max_wall_clock_seconds`` or the scheduler's
  ``default_wall_budget``) is exceeded gets FORCIBLY TERMINATED
  (SIGKILL) with a durable ``budget_exceeded.json`` marker - a hung
  training step can never indefinitely bypass the per-step checks;
* ``run_to_completion()`` drives the queue deterministically for
  operators and tests.

The scheduler is deliberately synchronous and stdlib-only: it spawns,
tracks and reaps worker subprocesses, and reads each worker's persisted
``state.json`` for ground truth (never in-process claims).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

DETERMINISTIC_REFERENCE = "deterministic-reference"

BUDGET_EXCEEDED_MARKER = "budget_exceeded.json"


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
    wall_budget_seconds: float = 0.0


@dataclass
class WorkerHandle:
    """One spawned single-job worker process and its private workdir."""

    worker_dir: Path
    process: subprocess.Popen[bytes]  # type: ignore[type-var]
    spec_path: Path
    ticket: int
    job_id: str | None = None
    exit_code: int | None = None
    log_path: Path | None = None
    budget_seconds: float = 0.0
    forced_termination: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    # The open worker.log file object (kept open for the process
    # lifetime; closed exactly once when the worker is reaped).
    log_file: object = field(default=None, repr=False, compare=False)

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

    def close_log(self) -> None:
        """Close the drain file handle exactly once."""
        handle, self.log_file = self.log_file, None
        if handle is not None:
            try:
                handle.close()  # type: ignore[attr-defined]
            except OSError:  # pragma: no cover - defensive
                pass


def _wall_budget(manifest: dict[str, object]) -> float:
    """The job's authorized wall-clock budget (0 = unbounded)."""
    limits = manifest.get("resource_limits")
    for source in (
        limits if isinstance(limits, dict) else {},
        manifest,
    ):
        raw = source.get("max_wall_clock_seconds", 0) if isinstance(source, dict) else 0
        try:
            value = float(str(raw)) if raw is not None else 0.0
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            return value
    return 0.0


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
        default_wall_budget: float = 0.0,
    ) -> None:
        if max_workers < 1:
            raise WorkerSchedulerError("max_workers must be >= 1")
        self._workdir = Path(workdir)
        self._workdir.mkdir(parents=True, exist_ok=True)
        self._backend_kind = str(backend_kind)
        self._max_workers = int(max_workers)
        self._step_delay = float(step_delay)
        self._poll_interval = max(0.001, float(poll_interval))
        # A default wall budget applies ONLY to jobs that declare no
        # explicit wall-clock authorization of their own.
        self._default_wall_budget = max(0.0, float(default_wall_budget))
        self._queue: deque[QueuedJob] = deque()
        self._active: list[WorkerHandle] = []
        self._finished: list[WorkerHandle] = []
        self._ticket_seq = 0
        self._worker_seq = self._initial_worker_seq()

    # ------------------------------------------------------------------
    # Worker-directory isolation across scheduler restarts.
    # ------------------------------------------------------------------
    def _initial_worker_seq(self) -> int:
        """Bump the sequence past EVERY existing worker directory.

        A restarted scheduler over the same workdir must never reuse a
        directory belonging to another incarnation's worker (living or
        dead): the sequence starts beyond the highest existing number,
        and each spawn further uniquifies with scheduler PID + spawn
        millisecond timestamp (concurrent schedulers cannot collide).
        """
        workers_root = self._workdir / "workers"
        highest = 0
        if workers_root.is_dir():
            for entry in workers_root.iterdir():
                match = re.match(r"w(\d+)", entry.name)
                if match:
                    highest = max(highest, int(match.group(1)))
        return highest

    def _next_worker_dir(self) -> Path:
        self._worker_seq += 1
        unique = f"w{self._worker_seq}-{os.getpid()}-{int(time.time() * 1000)}"
        worker_dir = self._workdir / "workers" / unique
        worker_dir.mkdir(parents=True, exist_ok=True)
        return worker_dir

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
        budget = _wall_budget(manifest) or self._default_wall_budget
        self._queue.append(
            QueuedJob(
                ticket=self._ticket_seq,
                manifest=manifest,
                manifest_sha256=manifest_sha256,
                requested_by=requested_by,
                wall_budget_seconds=budget,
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
        worker_dir = self._next_worker_dir()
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
        # LOG DRAINAGE: worker stdout/stderr stream into a durable
        # per-worker log FILE (never an OS pipe). A worker that writes
        # more than the pipe-buffer capacity can never wedge itself
        # waiting on a write to an unread pipe; the log file is also
        # the durable audit artifact for this worker's run.
        log_path = worker_dir / "worker.log"
        log_file = open(log_path, "ab", buffering=0)
        try:
            process = subprocess.Popen(  # noqa: S603 - explicit argv
                command,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
            )
        except BaseException:
            log_file.close()
            raise
        handle = WorkerHandle(
            worker_dir=worker_dir,
            process=process,
            spec_path=spec_path,
            ticket=queued.ticket,
            log_path=log_path,
            budget_seconds=queued.wall_budget_seconds,
            log_file=log_file,
        )
        self._active.append(handle)
        return True

    def _enforce_budgets(self) -> None:
        """Force-terminate workloads exceeding their authorized budget.

        This is the SCHEDULER-level guarantee that a hung training step
        (which can no longer execute its own per-step checks) is still
        bounded: the wall-clock budget of the JOB is enforced here with
        SIGKILL plus a durable, self-describing marker on disk, so the
        termination is auditable and honest even though the worker never
        got to persist its own failure.
        """
        for handle in self._active:
            if handle.exit_code is not None or handle.budget_seconds <= 0:
                continue
            handle.refresh()  # pick up the worker pointer for the marker
            elapsed = time.monotonic() - handle.started_at
            if elapsed > handle.budget_seconds:
                reason = (
                    f"wall-clock budget exceeded: {elapsed:.1f}s > "
                    f"{handle.budget_seconds:.1f}s authorized"
                )
                handle.forced_termination = reason
                try:
                    handle.process.kill()  # SIGKILL - force termination
                except ProcessLookupError:  # pragma: no cover - already dead
                    pass
                marker = handle.worker_dir / BUDGET_EXCEEDED_MARKER
                try:
                    marker.write_text(
                        json.dumps(
                            {
                                "ticket": handle.ticket,
                                "job_id": handle.job_id,
                                "pid": handle.process.pid,
                                "budget_seconds": handle.budget_seconds,
                                "elapsed_seconds": round(elapsed, 3),
                                "reason": reason,
                                "forced_at": int(time.time()),
                            },
                            sort_keys=True,
                        ),
                        encoding="utf-8",
                    )
                except OSError:  # pragma: no cover - defensive
                    pass

    def _reap_once(self) -> None:
        """Move exited workers from active to finished."""
        still_active: list[WorkerHandle] = []
        for handle in self._active:
            handle.refresh()
            if handle.exit_code is None:
                still_active.append(handle)
            else:
                handle.close_log()
                self._finished.append(handle)
        self._active = still_active

    def step(self) -> None:
        """One scheduling beat: enforce budgets, reap, spawn."""
        self._enforce_budgets()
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
            handle.close_log()


__all__ = [
    "BUDGET_EXCEEDED_MARKER",
    "DETERMINISTIC_REFERENCE",
    "QueuedJob",
    "WorkerHandle",
    "WorkerScheduler",
    "WorkerSchedulerError",
]
