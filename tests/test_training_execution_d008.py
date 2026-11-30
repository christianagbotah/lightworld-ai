"""DIRECTIVE 008 Task 4: LoRA/QLoRA execution infrastructure regressions.

Covers the completed execution layer:
  * submission gates on the runtime side (manifest hash equality,
    dataset binding + well-formed hashes, authorization block,
    backend availability);
  * the execution loop (step scheduling, loss records, checkpoint
    cadence, evaluation, adapter export with content hashes);
  * checkpoint integrity (content-addressed verification);
  * interruption via cancellation and RECOVERY from verified
    checkpoints (tampered checkpoints refuse to resume);
  * budget enforcement (step budget; wall-clock/gpu-hour budget);
  * job-state persistence across executor restarts;
  * the genuine torch-peft backend's fail-closed construction gate;
  * the standalone training-runtime service (/jobs endpoints, shared
    secret, honest genuine_training flagging).

No genuine training happens in these tests: the deterministic reference
backend executes the pipeline and every artifact is labelled as NOT
evidence of training.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from lightworld_ai.research.training.checkpoints import (
    CheckpointManifest,
    verify_checkpoint_path,
)
from lightworld_ai.research.training.execution import (
    DETERMINISTIC_REFERENCE,
    TORCH_PEFT,
    TrainingExecutionError,
    TrainingExecutor,
    TrainingJob,
    build_executor,
)


def _manifest(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "job_name": "adapter:m:d",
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


class TestSubmissionGates:
    async def test_valid_submission_accepted(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest()
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        assert job.status == "submitted"
        assert job.backend_kind == DETERMINISTIC_REFERENCE

    async def test_manifest_hash_mismatch_refused(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        with pytest.raises(TrainingExecutionError, match="manifest hash mismatch"):
            executor.submit(
                manifest=_manifest(),
                manifest_sha256="f" * 64,
                requested_by="operator@lightworld.local",
            )

    async def test_missing_dataset_binding_refused(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest(dataset_id="")
        with pytest.raises(TrainingExecutionError, match="dataset binding"):
            executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    async def test_malformed_dataset_hash_refused(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest(dataset_artifact_sha256="not-a-hash")
        with pytest.raises(TrainingExecutionError, match="dataset artifact hash"):
            executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    async def test_missing_authorization_refused(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest(authorization={})
        with pytest.raises(TrainingExecutionError, match="authorization"):
            executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    async def test_unknown_backend_kind_refused(self, tmp_path: Path) -> None:
        with pytest.raises(TrainingExecutionError, match="unknown training backend"):
            build_executor(backend_kind="gpu-9000", workdir=tmp_path)


class TestExecutionLoop:
    async def test_job_runs_to_completion(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest()
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        result = await executor.run(job.job_id)
        assert result.status == "completed"
        assert result.completed_steps == 8
        assert len(result.step_records) == 8
        assert all("loss" in record for record in result.step_records)
        # Checkpoint cadence: interval 5 -> checkpoints at steps 5 (and final).
        assert [c["step"] for c in result.checkpoints] == [5]
        assert result.evaluation["backend"] == DETERMINISTIC_REFERENCE
        assert result.evaluation["genuine_training"] is False
        assert result.adapter_export["combined_sha256"]
        assert result.adapter_export["genuine_adapter"] is False

    async def test_checkpoints_verify_against_their_files(
        self, tmp_path: Path,
    ) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest()
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        await executor.run(job.job_id)
        job_dir = executor._job_dir(job.job_id)
        for checkpoint in job.checkpoints:
            ok, reason = verify_checkpoint_path(
                CheckpointManifest(
                    step=int(checkpoint["step"]),
                    metrics=dict(checkpoint["metrics"]),
                    artifact_sha256=str(checkpoint["artifact_sha256"]),
                    created_at="",
                ),
                job_dir / str(checkpoint["path"]),
            )
            assert ok, reason

    async def test_reproducibility_same_seed_same_records(
        self, tmp_path: Path,
    ) -> None:
        manifest = _manifest()
        sha = _manifest_sha(manifest)
        first = _executor(tmp_path / "a")
        job_a = first.submit(manifest=manifest, manifest_sha256=sha, requested_by="op")
        result_a = await first.run(job_a.job_id)
        second = _executor(tmp_path / "b")
        job_b = second.submit(manifest=manifest, manifest_sha256=sha, requested_by="op")
        result_b = await second.run(job_b.job_id)
        # The reproducible axis is the (loss, tokens) sequence; wall-clock
        # elapsed times are machine noise by construction.
        reproducible_a = [
            {"step": r["step"], "loss": r["loss"], "tokens_seen": r["tokens_seen"]}
            for r in result_a.step_records
        ]
        reproducible_b = [
            {"step": r["step"], "loss": r["loss"], "tokens_seen": r["tokens_seen"]}
            for r in result_b.step_records
        ]
        assert reproducible_a == reproducible_b
        assert result_a.evaluation["eval/loss"] == result_b.evaluation["eval/loss"]


class TestInterruptionRecovery:
    async def test_cancel_mid_run_then_resume_to_completion(
        self, tmp_path: Path,
    ) -> None:
        executor = _executor(tmp_path, step_delay=0.01, checkpoint_interval=2)
        manifest = _manifest(max_steps=6)
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 6,
        }
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )

        async def _run_with_cancel() -> None:
            task = asyncio.create_task(executor.run(job.job_id))
            await asyncio.sleep(0.05)
            executor.cancel(job.job_id)
            await task

        await _run_with_cancel()
        interrupted = executor.job(job.job_id)
        assert interrupted.status == "interrupted"
        assert interrupted.checkpoints
        assert interrupted.completed_steps < 6

        resumed = await executor.resume(job.job_id)
        assert resumed.status == "completed"
        assert resumed.completed_steps == 6
        # Steps after the recovery point were executed.
        steps = [record["step"] for record in resumed.step_records]
        assert max(steps) == 5

    async def test_resume_refused_on_tampered_checkpoint(
        self, tmp_path: Path,
    ) -> None:
        executor = _executor(tmp_path, step_delay=0.01, checkpoint_interval=2)
        manifest = _manifest(max_steps=6)
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 6,
        }
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )

        async def _run_with_cancel() -> None:
            task = asyncio.create_task(executor.run(job.job_id))
            await asyncio.sleep(0.05)
            executor.cancel(job.job_id)
            await task

        await _run_with_cancel()
        record = executor.job(job.job_id)
        # Tamper the checkpoint artifact.
        artifact = executor._job_dir(job.job_id) / str(record.checkpoints[-1]["path"])
        artifact.write_bytes(b"tampered")
        with pytest.raises(TrainingExecutionError, match="recovery refused"):
            await executor.resume(job.job_id)

    async def test_resume_refused_without_checkpoints(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest()
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        job.status = "interrupted"  # simulate an interruption pre-checkpoint
        with pytest.raises(TrainingExecutionError, match="no checkpoints"):
            await executor.resume(job.job_id)


class TestBudgets:
    async def test_step_budget_respected(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path)
        manifest = _manifest(max_steps=3)
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": 3,
        }
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        result = await executor.run(job.job_id)
        assert result.completed_steps == 3
        assert result.status == "completed"

    async def test_gpu_hour_budget_enforced(self, tmp_path: Path) -> None:
        executor = _executor(tmp_path, step_delay=0.05)
        manifest = _manifest(max_steps=100)
        manifest["resource_limits"] = {
            "max_gpu_hours": 0.00001,  # ~0.036 seconds
            "max_memory_gb": 16,
            "max_steps": 100,
        }
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        result = await executor.run(job.job_id)
        assert result.status == "failed"
        assert "gpu-hour budget" in result.failure_reason
        assert result.checkpoints, "budget exhaustion must leave a checkpoint"


class TestPersistence:
    async def test_executor_restart_loads_job_state(self, tmp_path: Path) -> None:
        workdir = tmp_path / "runtime-state"
        executor = build_executor(
            backend_kind=DETERMINISTIC_REFERENCE, workdir=workdir
        )
        manifest = _manifest()
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        await executor.run(job.job_id)
        # A NEW executor over the same workdir sees the completed job.
        restarted = TrainingExecutor(
            backend=type(executor._backend)(),
            workdir=workdir,
        )
        recovered = restarted.job(job.job_id)
        assert recovered.status == "completed"
        assert recovered.completed_steps == 8
        assert recovered.adapter_export["combined_sha256"]


class TestGenuineBackendGate:
    """PR #13's fail-closed correction, evolved by the addendum B fix.

    ChatGPT blocked TorchPeftBackend because it consumed no dataset and
    saved no recoverable state. Both requirements are now implemented
    and independently verified (tests/test_genuine_training_d008.py),
    so the gate transitioned: construction now succeeds where the
    libraries exist, execution still fails closed until the VERIFIED
    dataset artifact is consumed (asserted by the genuine-training
    suite), and construction without the libraries still refuses.
    """

    def test_torch_peft_construction_needs_the_libraries(self, tmp_path: Path) -> None:
        # With torch/peft/transformers importable the genuine backend
        # constructs and reports honest availability (LoRA on CPU).
        try:
            import peft  # noqa: F401
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except ImportError:
            pytest.skip("genuine torch-peft stack not installed here")
        executor = build_executor(backend_kind=TORCH_PEFT, workdir=tmp_path)
        available, reason = executor._backend.available()
        assert available, reason
        assert "LoRA" in reason

    def test_torch_peft_execution_refuses_without_verified_dataset(
        self, tmp_path: Path
    ) -> None:
        # PR #13's PERMANENT contract: no verified dataset artifact ->
        # no execution, even with every library installed.
        try:
            import peft  # noqa: F401
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except ImportError:
            pytest.skip("genuine torch-peft stack not installed here")
        from lightworld_ai.research.training.execution import TorchPeftBackend

        manifest = _manifest()
        manifest["extra_config"] = {"artifact_dir": str(tmp_path)}
        job = TrainingJob(
            job_id="job-unverified-dataset",
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
            backend_kind=TORCH_PEFT,
        )
        backend = TorchPeftBackend(device="cpu")
        with pytest.raises(TrainingExecutionError, match="dataset"):
            backend.begin(job, tmp_path)

    def test_torch_peft_refuses_without_libraries(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import builtins

        real_import = builtins.__import__

        def _fake_import(name: str, *args: object, **kwargs: object):
            if name in ("torch", "peft", "transformers"):
                raise ImportError(f"blocked for test: {name}")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _fake_import)
        with pytest.raises(TrainingExecutionError, match="refuses to construct"):
            build_executor(backend_kind=TORCH_PEFT, workdir="/tmp/never")


class TestTrainingRuntimeService:
    async def _app(self, tmp_path: Path):  # type: ignore[no-untyped-def]
        from httpx import ASGITransport, AsyncClient

        from lightworld_ai.research.training.service import create_training_app

        app = create_training_app(
            backend_kind=DETERMINISTIC_REFERENCE,
            workdir=tmp_path / "service-state",
            checkpoint_interval=2,
        )
        transport = ASGITransport(app=app)
        return app, AsyncClient(transport=transport, base_url="http://testserver")

    async def test_submit_and_poll_job(self, tmp_path: Path) -> None:
        _app, client = await self._app(tmp_path)
        async with client:
            manifest = _manifest()
            response = await client.post(
                "/jobs",
                json={
                    "manifest": manifest,
                    "manifest_sha256": _manifest_sha(manifest),
                    "requested_by": "operator@lightworld.local",
                },
            )
            assert response.status_code == 200
            job_id = response.json()["job_id"]
            # Poll until the background task completes.
            for _ in range(100):
                status = (await client.get(f"/jobs/{job_id}")).json()
                if status["status"] == "completed":
                    break
                await asyncio.sleep(0.02)
            assert status["status"] == "completed"
            assert status["genuine_training"] is False
            assert status["backend"] == DETERMINISTIC_REFERENCE
            assert status["adapter_export"]["combined_sha256"]

    async def test_submit_with_bad_manifest_hash_refused(
        self, tmp_path: Path,
    ) -> None:
        _app, client = await self._app(tmp_path)
        async with client:
            response = await client.post(
                "/jobs",
                json={
                    "manifest": _manifest(),
                    "manifest_sha256": "f" * 64,
                    "requested_by": "operator@lightworld.local",
                },
            )
            assert response.status_code == 422
            assert "manifest hash mismatch" in response.json()["detail"]

    async def test_unknown_job_404(self, tmp_path: Path) -> None:
        _app, client = await self._app(tmp_path)
        async with client:
            assert (await client.get("/jobs/nope")).status_code == 404
            assert (await client.post("/jobs/nope/cancel")).status_code == 404
            assert (await client.post("/jobs/nope/resume")).status_code == 409

    async def test_cancel_when_not_running_conflicts(self, tmp_path: Path) -> None:
        _app, client = await self._app(tmp_path)
        async with client:
            manifest = _manifest()
            submitted = await client.post(
                "/jobs",
                json={
                    "manifest": manifest,
                    "manifest_sha256": _manifest_sha(manifest),
                    "requested_by": "operator@lightworld.local",
                },
            )
            job_id = submitted.json()["job_id"]
            await asyncio.sleep(0.3)  # let the tiny job finish
            cancel = await client.post(f"/jobs/{job_id}/cancel")
            assert cancel.status_code == 409

    async def test_shared_secret_enforced(self, tmp_path: Path) -> None:
        from httpx import ASGITransport, AsyncClient

        from lightworld_ai.research.training.service import create_training_app

        app = create_training_app(
            backend_kind=DETERMINISTIC_REFERENCE,
            workdir=tmp_path / "secret-state",
            shared_secret="runtime-secret",
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://ts") as client:
            manifest = _manifest()
            unauthorized = await client.post(
                "/jobs",
                json={
                    "manifest": manifest,
                    "manifest_sha256": _manifest_sha(manifest),
                    "requested_by": "operator@lightworld.local",
                },
            )
            assert unauthorized.status_code == 401
            authorized = await client.post(
                "/jobs",
                json={
                    "manifest": manifest,
                    "manifest_sha256": _manifest_sha(manifest),
                    "requested_by": "operator@lightworld.local",
                    "runtime_secret": "runtime-secret",
                },
            )
            assert authorized.status_code == 200


    async def test_all_job_operations_require_runtime_authentication(self, tmp_path: Path) -> None:
        from httpx import ASGITransport, AsyncClient

        from lightworld_ai.research.training.service import create_training_app

        app = create_training_app(
            workdir=str(tmp_path), shared_secret="fixture-runtime-secret",
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for method, path in (
                ("GET", "/jobs/not-found"),
                ("POST", "/jobs/not-found/cancel"),
                ("POST", "/jobs/not-found/resume"),
            ):
                assert (await client.request(method, path)).status_code == 401
                result = await client.request(
                    method, path, headers={"X-Training-Runtime-Secret": "fixture-runtime-secret"}
                )
                assert result.status_code in (404, 409)

    async def test_single_backend_rejects_overlapping_jobs(self, tmp_path: Path) -> None:
        from httpx import ASGITransport, AsyncClient

        from lightworld_ai.research.training.service import create_training_app

        app = create_training_app(workdir=str(tmp_path), step_delay=0.03)
        manifest = _manifest()
        body = {
            "manifest": manifest, "manifest_sha256": _manifest_sha(manifest),
            "requested_by": "operator@lightworld.local",
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first, second = await asyncio.gather(
                client.post("/jobs", json=body), client.post("/jobs", json=body)
            )
            assert sorted([first.status_code, second.status_code]) == [200, 409]
            for _ in range(100):
                if not app.state.training_busy:
                    break
                await asyncio.sleep(0.02)
            assert not app.state.training_busy

    def test_genuine_http_runtime_requires_secret(self, tmp_path: Path) -> None:
        from lightworld_ai.research.training.service import create_training_app

        with pytest.raises(TrainingExecutionError, match="strong shared secret"):
            create_training_app(backend_kind=TORCH_PEFT, workdir=str(tmp_path))
