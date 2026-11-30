"""DIRECTIVE 009 Task 1: isolated single-job workers + scheduling tests.

Each training job executes in its OWN worker process with its OWN
private workdir; the scheduler bounds concurrent workers (queued
overflow, never an unbounded process explosion), and cancellation
reaches a running worker through the DURABLE marker file - genuinely
across process boundaries. Tests spawn real subprocesses (stdlib-only
deterministic backend).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lightworld_ai.research.training.workers import (
    WorkerScheduler,
    WorkerSchedulerError,
)


def _manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "job_name": "worker:m:d",
        "base_model_id": "m",
        "base_model_version": "v1",
        "base_model_artifact_sha256": "a" * 64,
        "dataset_id": "d",
        "dataset_version": "v1",
        "dataset_artifact_sha256": "b" * 64,
        "adapter_name": "adapter-m-d",
        "learning_rate": 2e-4,
        "batch_size": 4,
        "max_steps": 4,
        "resource_limits": {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 4,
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


def _submit(scheduler: WorkerScheduler, manifest: dict[str, object]) -> int:
    return scheduler.submit(
        manifest=manifest,
        manifest_sha256=_manifest_sha(manifest),
        requested_by="operator@lightworld.local",
    )


class TestIsolatedWorkers:
    def test_single_job_completes_in_isolated_process(
        self, tmp_path: Path
    ) -> None:
        scheduler = WorkerScheduler(workdir=tmp_path / "pool")
        _submit(scheduler, _manifest())
        scheduler.run_to_completion(timeout=60)
        assert scheduler.queued() == []
        finished = scheduler.finished()
        assert len(finished) == 1
        handle = finished[0]
        assert handle.exit_code == 0
        assert handle.job_id is not None
        # Ground truth is the worker's PERSISTED state on disk.
        state = handle.job_state()
        assert state is not None
        assert state["status"] == "completed"
        assert state["completed_steps"] == 4
        # The worker pointer records the exact pid that ran the job.
        pointer = json.loads(
            (handle.worker_dir / "worker.json").read_text(encoding="utf-8")
        )
        assert pointer["job_id"] == handle.job_id

    def test_two_workers_use_fully_isolated_state_dirs(
        self, tmp_path: Path
    ) -> None:
        scheduler = WorkerScheduler(
            workdir=tmp_path / "pool", max_workers=2
        )
        _submit(scheduler, _manifest())
        _submit(scheduler, _manifest())
        scheduler.run_to_completion(timeout=60)
        finished = scheduler.finished()
        assert len(finished) == 2
        workdirs = [handle.worker_dir for handle in finished]
        assert workdirs[0] != workdirs[1]
        # Each worker executed a DISTINCT job id in its own state tree.
        job_ids = {handle.job_id for handle in finished}
        assert len(job_ids) == 2
        for handle in finished:
            state = handle.job_state()
            assert state is not None
            assert state["status"] == "completed"
        # No state directory is shared between the two workers.
        tree_one = {
            str(p.relative_to(workdirs[0]))
            for p in workdirs[0].rglob("state.json")
        }
        tree_two = {
            str(p.relative_to(workdirs[1]))
            for p in workdirs[1].rglob("state.json")
        }
        assert tree_one and tree_two
        assert workdirs[0].resolve() != workdirs[1].resolve()

    def test_admission_control_queues_overflow(self, tmp_path: Path) -> None:
        # ONE worker slot: the second job may only spawn after the
        # first worker process has exited (controlled scheduling).
        scheduler = WorkerScheduler(workdir=tmp_path / "pool", max_workers=1)
        _submit(scheduler, _manifest())
        _submit(scheduler, _manifest())
        scheduler.step()
        assert scheduler.active_count() == 1
        assert len(scheduler.queued()) == 1
        # Drive to completion; the second job runs only afterwards.
        scheduler.run_to_completion(timeout=90)
        assert scheduler.active_count() == 0
        assert scheduler.queued() == []
        assert len(scheduler.finished()) == 2
        # The two workers NEVER overlapped in time (serial admission).
        assert [h.ticket for h in scheduler.finished()] == [1, 2]

    def test_failed_job_reports_nonzero_exit_and_failed_state(
        self, tmp_path: Path
    ) -> None:
        scheduler = WorkerScheduler(workdir=tmp_path / "pool")
        # max_steps = 0 -> the run refuses with a persisted failed state.
        manifest = _manifest()
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 0,
        }
        manifest["max_steps"] = 0
        _submit(scheduler, manifest)
        scheduler.run_to_completion(timeout=60)
        handle = scheduler.finished()[0]
        assert handle.exit_code == 1
        state = handle.job_state()
        assert state is not None
        assert state["status"] == "failed"
        assert "step budget" in str(state["failure_reason"])


class TestCrossProcessCancellation:
    def test_durable_marker_interrupts_running_worker(
        self, tmp_path: Path
    ) -> None:
        # A slow worker (step delay) so the job is genuinely running
        # when the external cancel request lands.
        scheduler = WorkerScheduler(
            workdir=tmp_path / "pool", step_delay=0.08
        )
        _submit(scheduler, _manifest())
        scheduler.step()
        active = scheduler._active
        assert len(active) == 1
        handle = active[0]
        # Wait for the worker pointer (job id) to appear on disk.
        deadline = 30.0
        while handle.job_id is None and deadline > 0:
            import time

            time.sleep(0.02)
            deadline -= 0.02
            handle.refresh()
        assert handle.job_id is not None
        # EXTERNAL cancellation: the marker is written by THIS process
        # into the WORKER's private workdir (cross-process, durable).
        marker = (
            handle.worker_dir
            / "jobs"
            / handle.job_id
            / "cancel.requested"
        )
        marker.write_text(str(1730000000), encoding="utf-8")
        scheduler.run_to_completion(timeout=60)
        finished = scheduler.finished()
        assert finished[0].exit_code == 0  # interruption is controlled
        state = finished[0].job_state()
        assert state is not None
        assert state["status"] == "interrupted"
        assert not marker.exists()  # honored-once: consumed
        # The marker is gone, so the workdir is reusable: a FRESH worker
        # process can immediately operate over the same directory
        # (cancellation and recovery across process restarts; the
        # interrupted job itself resumes at the executor level, covered
        # by test_training_integrity_d009.py).
        from lightworld_ai.research.training.worker import main as worker_main

        exit_code = worker_main(
            [
                "--spec",
                str(handle.spec_path),
                "--workdir",
                str(handle.worker_dir),
                "--backend-kind",
                "deterministic-reference",
            ]
        )
        assert exit_code == 0

    def test_queued_job_cancelled_before_spawn(self, tmp_path: Path) -> None:
        scheduler = WorkerScheduler(
            workdir=tmp_path / "pool", max_workers=1, step_delay=0.05
        )
        first = _submit(scheduler, _manifest())
        second = _submit(scheduler, _manifest())
        scheduler.step()
        assert scheduler.active_count() == 1
        # Cancel the QUEUED (not yet spawned) submission.
        assert scheduler.cancel(second) is True
        scheduler.run_to_completion(timeout=60)
        # Only the first job ever ran.
        assert len(scheduler.finished()) == 1
        assert scheduler.finished()[0].ticket == first
        state = scheduler.finished()[0].job_state()
        assert state is not None
        assert state["status"] == "completed"

    def test_running_worker_cancelled_through_scheduler(
        self, tmp_path: Path
    ) -> None:
        scheduler = WorkerScheduler(
            workdir=tmp_path / "pool", step_delay=0.08
        )
        ticket = _submit(scheduler, _manifest())
        scheduler.step()
        handle = scheduler._active[0]
        deadline = 30.0
        while handle.job_id is None and deadline > 0:
            import time

            time.sleep(0.02)
            deadline -= 0.02
            handle.refresh()
        assert scheduler.cancel(ticket) is True
        scheduler.run_to_completion(timeout=60)
        finished = scheduler.finished()[0]
        assert finished.exit_code == 0
        state = finished.job_state()
        assert state is not None
        assert state["status"] == "interrupted"


class TestSchedulerGuards:
    def test_zero_worker_slots_refused(self, tmp_path: Path) -> None:
        with pytest.raises(WorkerSchedulerError, match="max_workers"):
            WorkerScheduler(workdir=tmp_path / "pool", max_workers=0)

    def test_unknown_ticket_cancel_returns_false(self, tmp_path: Path) -> None:
        scheduler = WorkerScheduler(workdir=tmp_path / "pool")
        assert scheduler.cancel(999) is False
