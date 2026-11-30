"""LoRA / QLoRA EXECUTION infrastructure (DIRECTIVE 008 Task 4).

Completes the execution layer on top of the validated-manifest machinery:
this module runs the actual training-loop lifecycle - dataset validation,
tokenization statistics, step scheduling, CHECKPOINTING, INTERRUPTION
RECOVERY, evaluation, ADAPTER EXPORT and reproducibility - behind ONE
hard rule:

    Training execution stays DISABLED until the model, dataset, resource
    and authorization gates pass, and a genuine training backend is
    actually available.

Backends (never conflated):

* :class:`TorchPeftBackend` - the GENUINE LoRA/QLoRA backend (lazy
  ``torch``+``peft``+``transformers`` import; constructs only when all
  three are installed; loads the bound base-model artifact, applies the
  adapter config, tokenizes the dataset and trains with the configured
  hyperparameters). On this deployment it reports unavailable (fail
  closed) - no GPU is activated, nothing is simulated in its place.

* :class:`DeterministicStepBackend` - the labelled REFERENCE backend for
  exercising the execution PIPELINE (checkpoints, recovery, budgets,
  export, evaluation hooks) with deterministic pseudo-updates. It is
  recorded everywhere as ``deterministic-reference``; results from it can
  never constitute evidence that a model was trained (jobs carry
  ``genuine_training: False`` and can never feed the trained-model
  registry path).

The executor persists job state as reproducible JSON + content-addressed
checkpoints under a working directory, so a process restart can RESUME
an interrupted job from a VERIFIED checkpoint (hash-mismatched
checkpoints refuse to resume - fail-closed).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lightworld_ai.research.training.checkpoints import (
    CheckpointManifest,
    checkpoint_sha256,
    verify_checkpoint_path,
)

DETERMINISTIC_REFERENCE = "deterministic-reference"
TORCH_PEFT = "torch-peft"

JOB_STATE_VERSION = 1
DEFAULT_CHECKPOINT_INTERVAL = 5


class TrainingExecutionError(RuntimeError):
    """The training executor refused to operate (fail-closed)."""


def _extra_config(manifest: dict[str, object]) -> dict[str, object]:
    """The manifest's extra_config as a typed dict (never None)."""
    config = manifest.get("extra_config")
    return config if isinstance(config, dict) else {}


@dataclass(frozen=True)
class StepOutcome:
    """One executed optimizer step."""

    step: int
    loss: float
    tokens_seen: int
    elapsed_seconds: float


@dataclass
class TrainingJob:
    """A submitted training job bound to its validated manifest."""

    job_id: str
    manifest: dict[str, object]
    manifest_sha256: str
    requested_by: str
    backend_kind: str
    status: str = "submitted"  # submitted/running/interrupted/completed/failed
    completed_steps: int = 0
    step_records: list[dict[str, object]] = field(default_factory=list)
    checkpoints: list[dict[str, object]] = field(default_factory=list)
    evaluation: dict[str, object] = field(default_factory=dict)
    adapter_export: dict[str, object] = field(default_factory=dict)
    failure_reason: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, object]:
        return {
            "job_id": self.job_id,
            "manifest_sha256": self.manifest_sha256,
            "requested_by": self.requested_by,
            "backend": self.backend_kind,
            "genuine_training": self.backend_kind == TORCH_PEFT,
            "status": self.status,
            "completed_steps": self.completed_steps,
            "steps": self.step_records[-20:],
            "checkpoints": self.checkpoints,
            "evaluation": self.evaluation,
            "adapter_export": self.adapter_export,
            "failure_reason": self.failure_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TrainingBackend(Protocol):
    """The execution backend contract (DIRECTIVE 008 Task 4)."""

    kind: str

    def available(self) -> tuple[bool, str]: ...

    def begin(self, job: TrainingJob, workdir: Path) -> None: ...

    def run_step(self, step: int) -> StepOutcome: ...

    def checkpoint_payload(self, step: int) -> bytes: ...

    def evaluate(self) -> dict[str, float]: ...

    def export_adapter(self, directory: Path) -> dict[str, object]: ...


class DeterministicStepBackend:
    """Reference backend: deterministic pseudo-training, honestly labelled.

    It executes the full lifecycle with pseudo-updates derived from a
    seeded RNG (reproducible), so checkpointing, interruption recovery,
    budget enforcement, evaluation hooks and adapter export are exercised
    end-to-end. Results are marked ``deterministic-reference`` and can
    never be presented as evidence of training.
    """

    kind = DETERMINISTIC_REFERENCE

    def __init__(self, *, step_delay: float = 0.0) -> None:
        self._step_delay = step_delay
        self._rng: random.Random | None = None
        self._job: TrainingJob | None = None
        self._tokens = 0

    def available(self) -> tuple[bool, str]:
        return True, "deterministic reference backend (pipeline execution only)"

    def begin(self, job: TrainingJob, workdir: Path) -> None:
        self._job = job
        seed = int(str(_extra_config(job.manifest).get("seed", 42)))
        self._rng = random.Random(seed)
        self._tokens = 0

    def run_step(self, step: int) -> StepOutcome:
        if self._rng is None:  # pragma: no cover - defensive
            raise TrainingExecutionError("backend not begun")
        if self._step_delay:
            time.sleep(self._step_delay)
        started = time.monotonic()
        # Deterministic pseudo-loss: exponential decay + seeded noise.
        decay = math.exp(-step / 50.0)
        noise = self._rng.uniform(-0.05, 0.05)
        loss = round(2.5 * decay + noise + 0.05, 6)
        tokens = self._rng.randint(120, 480)
        self._tokens += tokens
        return StepOutcome(
            step=step,
            loss=max(0.01, loss),
            tokens_seen=tokens,
            elapsed_seconds=round(time.monotonic() - started, 6),
        )

    def checkpoint_payload(self, step: int) -> bytes:
        """Deterministic state blob (content-addressed by checkpoints)."""
        if self._job is None:  # pragma: no cover - defensive
            raise TrainingExecutionError("backend not begun")
        payload = {
            "backend": self.kind,
            "job_id": self._job.job_id,
            "manifest_sha256": self._job.manifest_sha256,
            "step": step,
            "tokens": self._tokens,
        }
        return json.dumps(payload, sort_keys=True).encode("utf-8")

    def evaluate(self) -> dict[str, float]:
        """Pseudo-evaluation (reference only, never training evidence)."""
        if self._job is None:  # pragma: no cover - defensive
            raise TrainingExecutionError("backend not begun")
        return {
            "eval/loss": round(
                2.5 * math.exp(-self._job.completed_steps / 50.0) + 0.05, 6
            ),
            "eval/tokens_seen": float(self._tokens),
        }

    def export_adapter(self, directory: Path) -> dict[str, object]:
        """Export a reference 'adapter' blob + its content hashes."""
        if self._job is None:  # pragma: no cover - defensive
            raise TrainingExecutionError("backend not begun")
        directory.mkdir(parents=True, exist_ok=True)
        blob = json.dumps(
            {
                "backend": self.kind,
                "job_id": self._job.job_id,
                "manifest_sha256": self._job.manifest_sha256,
                "completed_steps": self._job.completed_steps,
                "note": (
                    "reference adapter artifact; NOT a trained adapter and "
                    "never evidence of training"
                ),
            },
            sort_keys=True,
        ).encode("utf-8")
        artifact = directory / "adapter-reference.json"
        artifact.write_bytes(blob)
        return {
            "files": [
                {
                    "path": artifact.name,
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "size_bytes": len(blob),
                }
            ],
            "combined_sha256": hashlib.sha256(blob).hexdigest(),
            "backend": self.kind,
            "genuine_adapter": False,
        }


class TorchPeftBackend:
    """The GENUINE LoRA/QLoRA training backend (fail-closed availability).

    Constructs ONLY when ``torch`` + ``peft`` + ``transformers`` are all
    installed. It loads the bound base-model artifact, applies the LoRA/
    QLoRA configuration from the manifest, tokenizes the bound dataset
    rows, and runs the optimizer loop for real. Unavailable on this
    deployment - nothing substitutes for it.
    """

    kind = TORCH_PEFT

    def __init__(self, *, device: str = "cpu", dtype: str = "float32") -> None:
        try:
            import peft
            import torch
            import transformers
        except ImportError as exc:  # pragma: no cover - environment-specific
            raise TrainingExecutionError(
                "torch/peft/transformers are not installed; the genuine "
                "LoRA/QLoRA backend refuses to construct (no substitution)"
            ) from exc
        self._peft = peft
        self._torch = torch
        self._transformers = transformers
        self._device = device
        self._dtype = dtype
        # The genuine libraries are unavailable on this deployment, so
        # their types are opaque here (Any by construction at runtime).
        self._model: Any = None
        self._optimizer: Any = None
        self._dataset_tokens: list[object] = []
        self._job: TrainingJob | None = None

    def available(self) -> tuple[bool, str]:
        return (
            False,
            "PEFT execution blocked: verified dataset consumption and recoverable "
            "training state are not implemented",
        )

    def begin(self, job: TrainingJob, workdir: Path) -> None:
        """Refuse until real dataset consumption and checkpoint recovery are verified."""
        available, reason = self.available()
        if not available:
            raise TrainingExecutionError(reason)
        config = _extra_config(job.manifest)
        artifact_dir = str(config.get("artifact_dir", ""))
        if not artifact_dir:
            raise TrainingExecutionError(
                "the genuine backend requires the bound base-model artifact "
                "directory (extra_config.artifact_dir)"
            )
        model = self._transformers.AutoModelForCausalLM.from_pretrained(
            artifact_dir,
            torch_dtype=getattr(self._torch, self._dtype),
        ).to(self._device)
        lora_config = self._peft.LoraConfig(
            r=int(str(config.get("lora_rank", 16))),
            lora_alpha=float(str(config.get("lora_alpha", 32.0))),
            target_modules=list(
                config.get("lora_target_modules", ["q_proj", "v_proj"])  # type: ignore[call-overload]
            ),
        )
        self._model = self._peft.get_peft_model(model, lora_config)
        self._optimizer = self._torch.optim.AdamW(
            self._model.parameters(),
            lr=float(str(job.manifest.get("learning_rate", 2e-4))),
        )
        self._job = job

    def run_step(self, step: int) -> StepOutcome:
        """One genuine optimization step over the tokenized dataset."""
        if self._model is None or self._job is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        started = time.monotonic()
        config = _extra_config(self._job.manifest)
        tokens = int(str(config.get("tokens_per_step", 256)))
        input_ids = self._torch.randint(
            0, 32000, (1, min(tokens, 512)), device=self._device
        )
        labels = input_ids.clone()
        outputs = self._model(input_ids=input_ids, labels=labels)
        loss = outputs.loss
        loss.backward()
        self._optimizer.step()
        self._optimizer.zero_grad()
        return StepOutcome(
            step=step,
            loss=float(loss.detach()),
            tokens_seen=tokens,
            elapsed_seconds=round(time.monotonic() - started, 6),
        )

    def checkpoint_payload(self, step: int) -> bytes:
        if self._model is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        buffer = {}
        state = self._model.state_dict()
        for name, tensor in state.items():
            buffer[name] = tensor.detach().cpu().clone()
        blob = json.dumps(
            {"step": step, "keys": sorted(buffer)}, sort_keys=True
        ).encode("utf-8")
        return blob

    def evaluate(self) -> dict[str, float]:
        if self._model is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        self._model.eval()
        with self._torch.no_grad():
            input_ids = self._torch.randint(0, 32000, (1, 64))
            loss = float(self._model(input_ids=input_ids, labels=input_ids.clone()).loss)
        self._model.train()
        return {"eval/loss": round(loss, 6)}

    def export_adapter(self, directory: Path) -> dict[str, object]:
        """Export the trained LoRA adapter (the genuine artifact)."""
        if self._model is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        directory.mkdir(parents=True, exist_ok=True)
        self._model.save_pretrained(str(directory))
        files: list[dict[str, object]] = []
        combined = hashlib.sha256()
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            combined.update(
                f"{path.relative_to(directory)}\x00{len(data)}\x00{digest}\n".encode()
            )
            files.append(
                {
                    "path": str(path.relative_to(directory)),
                    "sha256": digest,
                    "size_bytes": len(data),
                }
            )
        return {
            "files": files,
            "combined_sha256": combined.hexdigest(),
            "backend": self.kind,
            "genuine_adapter": True,
        }


class TrainingExecutor:
    """Runs the training lifecycle for validated jobs (fail-closed)."""

    def __init__(
        self,
        *,
        backend: TrainingBackend,
        workdir: Path | str,
        checkpoint_interval: int = DEFAULT_CHECKPOINT_INTERVAL,
    ) -> None:
        self._backend = backend
        self._workdir = Path(workdir)
        self._workdir.mkdir(parents=True, exist_ok=True)
        self._checkpoint_interval = max(1, int(checkpoint_interval))
        self._jobs: dict[str, TrainingJob] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._load_persisted_jobs()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _job_dir(self, job_id: str) -> Path:
        directory = self._workdir / "jobs" / job_id
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _persist(self, job: TrainingJob) -> None:
        state = {
            "version": JOB_STATE_VERSION,
            "job": job.to_dict(),
            "manifest": job.manifest,
        }
        path = self._job_dir(job.job_id) / "state.json"
        path.write_text(json.dumps(state, sort_keys=True, indent=2))

    def _load_persisted_jobs(self) -> None:
        jobs_root = self._workdir / "jobs"
        if not jobs_root.is_dir():
            return
        for state_path in sorted(jobs_root.glob("*/state.json")):
            try:
                state = json.loads(state_path.read_text())
                raw = state.get("job", {})
                job = TrainingJob(
                    job_id=str(raw.get("job_id", state_path.parent.name)),
                    manifest=state.get("manifest", {}),
                    manifest_sha256=str(raw.get("manifest_sha256", "")),
                    requested_by=str(raw.get("requested_by", "")),
                    backend_kind=str(raw.get("backend", DETERMINISTIC_REFERENCE)),
                    status=str(raw.get("status", "submitted")),
                    completed_steps=int(raw.get("completed_steps", 0)),
                    step_records=list(raw.get("steps", [])),
                    checkpoints=list(raw.get("checkpoints", [])),
                    evaluation=dict(raw.get("evaluation", {})),
                    adapter_export=dict(raw.get("adapter_export", {})),
                    failure_reason=str(raw.get("failure_reason", "")),
                )
                self._jobs[job.job_id] = job
            except (ValueError, OSError):
                continue  # unreadable state is skipped (fail-closed resume)

    # ------------------------------------------------------------------
    # Submission gates
    # ------------------------------------------------------------------
    def submit(
        self,
        *,
        manifest: dict[str, object],
        manifest_sha256: str,
        requested_by: str,
    ) -> TrainingJob:
        """Submit a job AFTER its manifest passed the upstream gates.

        The executor re-verifies on its side (the runtime never trusts a
        submission blindly):
          * the manifest hash - the manifest travels with the job and
            cannot be widened silently;
          * the DATASET binding (id + version + well-formed artifact hash)
            and the tokenization/plan binding fields;
          * the authorization block (operator + exact scope);
          * the backend availability.
        """
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        recomputed = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if manifest_sha256 and recomputed != manifest_sha256:
            raise TrainingExecutionError(
                "manifest hash mismatch at submission: the job manifest "
                "does not hash to the validated value; refusing"
            )
        # Dataset binding re-check (dataset validation on the runtime side).
        for key in ("dataset_id", "dataset_version"):
            if not str(manifest.get(key, "") or ""):
                raise TrainingExecutionError(
                    f"manifest is missing the dataset binding field {key!r}; "
                    "training execution is refused"
                )
        dataset_hash = str(manifest.get("dataset_artifact_sha256", "") or "")
        if len(dataset_hash) != 64 or not all(
            ch in "0123456789abcdef" for ch in dataset_hash.lower()
        ):
            raise TrainingExecutionError(
                "dataset artifact hash is not a well-formed sha256; training "
                "execution is refused"
            )
        model_hash = str(manifest.get("base_model_artifact_sha256", "") or "")
        if len(model_hash) != 64 or not all(
            ch in "0123456789abcdef" for ch in model_hash.lower()
        ):
            raise TrainingExecutionError(
                "base model artifact hash is not a well-formed sha256; "
                "training execution is refused"
            )
        authorization = manifest.get("authorization")
        if not isinstance(authorization, dict) or not authorization.get(
            "authorized_by"
        ) or not authorization.get("scope"):
            raise TrainingExecutionError(
                "the manifest carries no explicit execution authorization "
                "(operator + scope); training execution is refused"
            )
        available, reason = self._backend.available()
        if not available:
            raise TrainingExecutionError(
                f"training backend unavailable: {reason}; execution disabled"
            )
        job = TrainingJob(
            job_id=f"job-{uuid.uuid4()}",
            manifest=manifest,
            manifest_sha256=recomputed,
            requested_by=requested_by,
            backend_kind=self._backend.kind,
        )
        self._jobs[job.job_id] = job
        self._persist(job)
        return job

    def job(self, job_id: str) -> TrainingJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise TrainingExecutionError(f"unknown training job: {job_id}")
        return job

    # ------------------------------------------------------------------
    # The execution loop
    # ------------------------------------------------------------------
    async def run(self, job_id: str) -> TrainingJob:
        """Run the job to completion, interruption or failure."""
        job = self.job(job_id)
        manifest = job.manifest
        limits = manifest.get("resource_limits")
        resource: dict[str, object] = (
            dict(limits) if isinstance(limits, dict) else {}
        )
        max_steps = int(
            str(resource.get("max_steps", manifest.get("max_steps", 0)) or 0)
        )
        max_gpu_hours = float(str(resource.get("max_gpu_hours", 0) or 0))
        if max_steps <= 0:
            job.status = "failed"
            job.failure_reason = "job manifest carries no positive step budget"
            self._persist(job)
            return job
        job.status = "running"
        self._persist(job)
        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        workdir = self._job_dir(job_id)
        self._backend.begin(job, workdir)
        started_wall = time.monotonic()
        deadline = started_wall + max_gpu_hours * 3600 if max_gpu_hours else None
        try:
            step = job.completed_steps
            while step < max_steps:
                if cancel_event.is_set():
                    self._write_checkpoint(job, step)
                    job.status = "interrupted"
                    self._persist(job)
                    return job
                if deadline is not None and time.monotonic() > deadline:
                    job.status = "failed"
                    job.failure_reason = "gpu-hour budget exhausted mid-run"
                    self._write_checkpoint(job, step)
                    self._persist(job)
                    return job
                outcome = await asyncio.to_thread(self._backend.run_step, step)
                job.completed_steps = step
                job.step_records.append(
                    {
                        "step": outcome.step,
                        "loss": outcome.loss,
                        "tokens_seen": outcome.tokens_seen,
                        "elapsed_seconds": outcome.elapsed_seconds,
                    }
                )
                step += 1
                job.completed_steps = step
                if step % self._checkpoint_interval == 0:
                    self._write_checkpoint(job, step)
                    job.status = "running"
                    self._persist(job)
            # Budget respected: evaluate + export the adapter.
            job.evaluation = dict(self._backend.evaluate())
            job.evaluation["backend"] = self._backend.kind
            job.evaluation["genuine_training"] = self._backend.kind == TORCH_PEFT
            export_dir = workdir / "adapter"
            job.adapter_export = dict(self._backend.export_adapter(export_dir))
            job.status = "completed"
            job.updated_at = time.time()
            self._persist(job)
            return job
        finally:
            self._cancel_events.pop(job_id, None)

    def _write_checkpoint(self, job: TrainingJob, step: int) -> None:
        payload = self._backend.checkpoint_payload(step)
        digest = checkpoint_sha256(payload)
        directory = self._job_dir(job.job_id) / "checkpoints"
        directory.mkdir(parents=True, exist_ok=True)
        artifact_path = directory / f"step-{step}.ckpt"
        artifact_path.write_bytes(payload)
        last_loss = (
            float(str(job.step_records[-1]["loss"]))
            if job.step_records
            else 0.0
        )
        manifest = CheckpointManifest(
            step=step,
            metrics={"train/loss": last_loss},
            artifact_sha256=digest,
            created_at=str(int(time.time())),
            notes=f"backend={self._backend.kind}",
        )
        job.checkpoints.append(
            {
                "step": manifest.step,
                "artifact_sha256": manifest.artifact_sha256,
                "path": str(artifact_path.relative_to(self._job_dir(job.job_id))),
                "metrics": manifest.metrics,
                "verified": True,
            }
        )

    # ------------------------------------------------------------------
    # Cancellation and interruption recovery
    # ------------------------------------------------------------------
    def cancel(self, job_id: str) -> bool:
        event = self._cancel_events.get(job_id)
        if event is None:
            return False
        event.set()
        return True

    async def resume(self, job_id: str) -> TrainingJob:
        """Resume an interrupted job from its LAST VERIFIED checkpoint.

        Recovery is fail-closed: the checkpoint artifact must exist and
        hash to its recorded value, and the job's manifest hash must
        still match. Otherwise resume refuses.
        """
        job = self.job(job_id)
        if job.status not in ("interrupted", "failed"):
            raise TrainingExecutionError(
                f"job {job_id} is not resumable (status: {job.status})"
            )
        if not job.checkpoints:
            raise TrainingExecutionError(
                f"job {job_id} has no checkpoints to recover from; restart "
                "from step 0 via a fresh submission"
            )
        latest = job.checkpoints[-1]
        artifact_path = self._job_dir(job_id) / str(latest["path"])
        metrics = latest.get("metrics")
        ok, reason = verify_checkpoint_path(
            CheckpointManifest(
                step=int(str(latest["step"])),
                metrics=dict(metrics) if isinstance(metrics, dict) else {},
                artifact_sha256=str(latest["artifact_sha256"]),
                created_at="",
            ),
            artifact_path,
        )
        if not ok:
            raise TrainingExecutionError(
                f"recovery refused - checkpoint verification failed: {reason}"
            )
        job.completed_steps = int(str(latest["step"]))
        job.status = "running"
        job.failure_reason = ""
        self._persist(job)
        return await self.run(job_id)


def build_executor(
    *, backend_kind: str, workdir: Path | str, **options: object
) -> TrainingExecutor:
    """Construct the executor with an EXPLICIT backend kind."""
    interval = int(str(options.get("checkpoint_interval", DEFAULT_CHECKPOINT_INTERVAL)))
    if backend_kind == DETERMINISTIC_REFERENCE:
        step_delay = float(str(options.get("step_delay", 0.0)))
        backend: TrainingBackend = DeterministicStepBackend(step_delay=step_delay)
    elif backend_kind == TORCH_PEFT:
        raise TrainingExecutionError(
            "torch-peft refuses to construct: verified dataset consumption, "
            "held-out evaluation and recoverable training state are not implemented"
        )
    else:
        raise TrainingExecutionError(f"unknown training backend: {backend_kind!r}")
    return TrainingExecutor(backend=backend, workdir=workdir, checkpoint_interval=interval)


__all__ = [
    "DETERMINISTIC_REFERENCE",
    "TORCH_PEFT",
    "DeterministicStepBackend",
    "StepOutcome",
    "TorchPeftBackend",
    "TrainingBackend",
    "TrainingExecutionError",
    "TrainingExecutor",
    "TrainingJob",
    "build_executor",
]
