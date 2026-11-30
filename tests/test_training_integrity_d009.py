"""DIRECTIVE 009 Task 1: executor reliability + resource-limit tests.

Covers the training-integrity hardening of the executor loop:

* ATOMIC state persistence (a crash mid-write never truncates state.json);
* FAILED training states persist reliably (begin/step/resource-budget
  failures all leave a persisted, inspectable failed status + reason);
* stale ``running`` state at process start marks the job interrupted
  (recoverable) instead of permanently unresumable;
* DURABLE cancellation across processes/restarts via the marker file
  (honored at the next step boundary, consumed when honored so the
  subsequent resume proceeds);
* measured CPU-time, wall-clock and memory budgets enforced per step.

The deterministic-reference backend exercises the pipeline; genuine-
backend resource enforcement is covered in the genuine-training suite.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from lightworld_ai.research.training.execution import (
    CANCEL_MARKER,
    DETERMINISTIC_REFERENCE,
    TrainingExecutionError,
    TrainingExecutor,
    build_executor,
)


def _manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "job_name": "integrity:m:d",
        "base_model_id": "m",
        "base_model_version": "v1",
        "base_model_artifact_sha256": "a" * 64,
        "dataset_id": "d",
        "dataset_version": "v1",
        "dataset_artifact_sha256": "b" * 64,
        "adapter_name": "adapter-m-d",
        "learning_rate": 2e-4,
        "batch_size": 4,
        "max_steps": 8,
        "resource_limits": {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 8,
        },
        "authorization": {
            "authorized_by": "operator@lightworld.local",
            "scope": "adapter-training:m:d",
        },
        "extra_config": {"seed": 7, "lora_rank": 16},
    }
    base.update(overrides)
    return base


def _manifest_sha(manifest: dict[str, object]) -> str:
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _executor(tmp_path: Path, **options: object) -> TrainingExecutor:
    return build_executor(
        backend_kind=DETERMINISTIC_REFERENCE,
        workdir=tmp_path / "runtime-state",
        **options,
    )


def _submit(executor: TrainingExecutor, manifest: dict[str, object]) -> str:
    job = executor.submit(
        manifest=manifest,
        manifest_sha256=_manifest_sha(manifest),
        requested_by="operator@lightworld.local",
    )
    return job.job_id


# ----------------------------------------------------------------------
# Atomic, reliable state persistence.
# ----------------------------------------------------------------------
class TestReliablePersistence:
    async def test_state_write_is_atomic(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        executor = _executor(tmp_path)
        job_id = _submit(executor, _manifest())
        state_path = (
            tmp_path / "runtime-state" / "jobs" / job_id / "state.json"
        )
        original = state_path.read_text()

        # A crash in the middle of a persist must not truncate the
        # on-disk state: json.dump fails partway, os.replace never runs.
        real_dump = json.dump

        def exploding_dump(*args: object, **kwargs: object) -> None:
            real_dump(*args, **kwargs)  # type: ignore[arg-type]
            raise OSError("disk vanished mid-write")

        monkeypatch.setattr(
            "lightworld_ai.research.training.execution.json.dump",
            exploding_dump,
        )
        job = executor.job(job_id)
        with pytest.raises(OSError):
            executor._persist(job)
        assert json.loads(state_path.read_text()) == json.loads(original)
        assert not state_path.with_name("state.json.tmp").exists()

    async def test_begin_failure_persists_failed_state(
        self, tmp_path: Path
    ) -> None:
        executor = _executor(tmp_path)
        job_id = _submit(executor, _manifest())

        def broken_begin(job: object, workdir: object) -> None:
            raise RuntimeError("backend exploded during begin")

        executor._backend.begin = broken_begin  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="backend exploded"):
            await executor.run(job_id)
        state_path = (
            tmp_path / "runtime-state" / "jobs" / job_id / "state.json"
        )
        state = json.loads(state_path.read_text())
        assert state["job"]["status"] == "failed"
        assert "backend exploded during begin" in state["job"]["failure_reason"]
        # A FRESH executor (process restart) observes the failed state.
        fresh = _executor(tmp_path)
        assert fresh.job(job_id).status == "failed"
        assert "backend exploded" in fresh.job(job_id).failure_reason

    async def test_step_failure_persists_failed_state(
        self, tmp_path: Path
    ) -> None:
        executor = _executor(tmp_path)
        job_id = _submit(executor, _manifest())

        def broken_step(step: int) -> object:
            raise ValueError("tensors exploded")

        executor._backend.run_step = broken_step  # type: ignore[method-assign]
        with pytest.raises(ValueError, match="tensors exploded"):
            await executor.run(job_id)
        state_path = (
            tmp_path / "runtime-state" / "jobs" / job_id / "state.json"
        )
        state = json.loads(state_path.read_text())
        assert state["job"]["status"] == "failed"
        assert "tensors exploded" in state["job"]["failure_reason"]
        # The best-effort checkpoint was still written.
        assert state["job"]["checkpoints"]


# ----------------------------------------------------------------------
# Stale running state (process restart) recovery.
# ----------------------------------------------------------------------
class TestStaleRunningRecovery:
    async def test_stale_running_marked_interrupted(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        job_id = _submit(executor, _manifest())
        # A full run leaves verified checkpoints behind; then simulate a
        # crashed process: the last persisted state claims the job is
        # still running mid-training (status running, mid-run steps).
        job = await executor.run(job_id)
        assert job.status == "completed"
        state_path = (
            tmp_path / "runtime-state" / "jobs" / job_id / "state.json"
        )
        state = json.loads(state_path.read_text())
        assert state["job"]["checkpoints"], "no checkpoint before crash"
        state["job"]["status"] = "running"
        state["job"]["completed_steps"] = 5
        state["job"]["failure_reason"] = ""
        state_path.write_text(json.dumps(state))
        # FRESH executor over the same workdir = process restart.
        fresh = _executor(tmp_path)
        recovered = fresh.job(job_id)
        assert recovered.status == "interrupted"
        assert "stale running state" in recovered.failure_reason
        # And the interrupted job is RESUMABLE (not stuck as running).
        resumed = await fresh.resume(job_id)
        assert resumed.status == "completed"

    async def test_completed_jobs_are_not_touched(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        job_id = _submit(executor, _manifest())
        job = await executor.run(job_id)
        assert job.status == "completed"
        fresh = _executor(tmp_path)
        assert fresh.job(job_id).status == "completed"


# ----------------------------------------------------------------------
# Durable cancellation across processes and restarts.
# ----------------------------------------------------------------------
class TestDurableCancellation:
    async def test_external_marker_cancels_running_job(
        self, tmp_path: Path
    ) -> None:
        manifest = _manifest()
        executor = _executor(tmp_path, step_delay=0.02)
        job_id = _submit(executor, manifest)
        run_task = asyncio.create_task(executor.run(job_id))
        await asyncio.sleep(0.05)

        # A cancel request written by ANOTHER process sharing the
        # workdir (no in-process event, no executor knowledge).
        marker = (
            tmp_path / "runtime-state" / "jobs" / job_id / CANCEL_MARKER
        )
        marker.write_text(str(1730000000), encoding="utf-8")

        job = await run_task
        assert job.status == "interrupted"
        # Honored-once: the marker is consumed so the resume proceeds.
        assert not marker.exists()
        resumed = await executor.resume(job_id)
        assert resumed.status == "completed"

    async def test_pending_marker_cancels_pending_run_at_start(
        self, tmp_path: Path
    ) -> None:
        manifest = _manifest()
        executor = _executor(tmp_path)
        job_id = _submit(executor, manifest)
        # A durable cancel request lands while the job is still only
        # SUBMITTED (e.g. written by a previous process before it died).
        assert executor.cancel(job_id) is True
        marker = (
            tmp_path / "runtime-state" / "jobs" / job_id / CANCEL_MARKER
        )
        assert marker.exists()
        job = await executor.run(job_id)
        # Honored at the first step boundary: interrupted, marker consumed.
        assert job.status == "interrupted"
        assert not marker.exists()
        # The subsequent resume proceeds normally (honor-once).
        resumed = await executor.resume(job_id)
        assert resumed.status == "completed"

    async def test_in_process_cancel_writes_durable_marker(
        self, tmp_path: Path
    ) -> None:
        manifest = _manifest()
        executor = _executor(tmp_path, step_delay=0.02)
        job_id = _submit(executor, manifest)
        run_task = asyncio.create_task(executor.run(job_id))
        await asyncio.sleep(0.03)

        assert executor.cancel(job_id) is True
        marker = (
            tmp_path / "runtime-state" / "jobs" / job_id / CANCEL_MARKER
        )
        assert marker.exists()
        job = await run_task
        assert job.status == "interrupted"
        assert not marker.exists()  # consumed when honored

    async def test_unknown_job_cancel_returns_false(
        self, tmp_path: Path
    ) -> None:
        executor = _executor(tmp_path)
        assert executor.cancel("job-unknown") is False


# ----------------------------------------------------------------------
# Measured resource budgets.
# ----------------------------------------------------------------------
class TestResourceBudgets:
    async def test_cpu_time_budget_enforced(self, tmp_path: Path) -> None:
        manifest = _manifest()
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 8,
            "max_cpu_seconds": 0.000001,
        }
        executor = _executor(tmp_path)
        job_id = _submit(executor, manifest)
        with pytest.raises(
            TrainingExecutionError, match="cpu-time budget"
        ):
            await executor.run(job_id)
        assert executor.job(job_id).status == "failed"

    async def test_wall_clock_budget_enforced(self, tmp_path: Path) -> None:
        manifest = _manifest()
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 8,
            "max_wall_clock_seconds": 0.000001,
        }
        executor = _executor(tmp_path)
        job_id = _submit(executor, manifest)
        with pytest.raises(
            TrainingExecutionError, match="wall-clock budget"
        ):
            await executor.run(job_id)
        assert executor.job(job_id).status == "failed"

    async def test_memory_budget_enforced(self, tmp_path: Path) -> None:
        manifest = _manifest()
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 0.0001,
            "max_steps": 8,
        }
        executor = _executor(tmp_path)
        job_id = _submit(executor, manifest)
        with pytest.raises(
            TrainingExecutionError, match="memory budget"
        ):
            await executor.run(job_id)
        assert executor.job(job_id).status == "failed"
        assert executor.job(job_id).failure_reason.startswith(
            "resource budget"
        )

    async def test_resource_budget_failure_persists_reason(
        self, tmp_path: Path
    ) -> None:
        manifest = _manifest()
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 0.0001,
            "max_steps": 8,
        }
        executor = _executor(tmp_path)
        job_id = _submit(executor, manifest)
        with pytest.raises(TrainingExecutionError):
            await executor.run(job_id)
        state_path = (
            tmp_path / "runtime-state" / "jobs" / job_id / "state.json"
        )
        state = json.loads(state_path.read_text())
        assert state["job"]["status"] == "failed"
        assert "memory budget" in state["job"]["failure_reason"]
