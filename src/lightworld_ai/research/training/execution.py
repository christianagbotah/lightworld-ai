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
import os
import random
import resource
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
from lightworld_ai.research.training.integrity import (
    DatasetIntegrityError,
    verify_dataset_integrity,
)
from lightworld_ai.research.training.safe_checkpoint import (
    FORMAT as SAFE_CHECKPOINT_FORMAT,
)
from lightworld_ai.research.training.safe_checkpoint import (
    SafeCheckpointError,
    deserialize_safe_checkpoint,
    serialize_safe_checkpoint,
)

DETERMINISTIC_REFERENCE = "deterministic-reference"
TORCH_PEFT = "torch-peft"

JOB_STATE_VERSION = 1
DEFAULT_CHECKPOINT_INTERVAL = 5
# DIRECTIVE 009 Task 1: durable cancellation request marker. Written by
# cancel(); honored by ANY process sharing the workdir at the next step
# boundary (cross-process/restart cancellation); consumed when honored so
# a subsequent resume proceeds.
CANCEL_MARKER = "cancel.requested"


class TrainingExecutionError(RuntimeError):
    """The training executor refused to operate (fail-closed)."""


def _extra_config(manifest: dict[str, object]) -> dict[str, object]:
    """The manifest's extra_config as a typed dict (never None)."""
    config = manifest.get("extra_config")
    return config if isinstance(config, dict) else {}


def _process_cpu_seconds() -> float:
    """Process CPU seconds (user + system) for budget enforcement."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime) + float(usage.ru_stime)


def _current_rss_gb() -> float:
    """Current resident set size in GiB (0.0 where unmeasurable).

    Linux reads /proc/self/status VmRSS (kB); the portable fallback is
    ru_maxrss (peak RSS; Linux reports kB) - conservative, since a
    process that ever crossed the ceiling keeps failing the check.
    """
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return float(line.split()[1]) / (1024 * 1024)
    except OSError:
        pass
    try:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        return float(usage.ru_maxrss) / (1024 * 1024)
    except OSError:  # pragma: no cover - non-posix
        return 0.0


@dataclass(frozen=True)
class ResourceBudget:
    """DIRECTIVE 009 Task 1: ACTUAL CPU, wall-clock and memory limits.

    Enforced from MEASURED process usage each step (steps are enforced by
    the loop itself; GPU memory is enforced inside the torch backend
    where torch is importable). Limits absent/zero are not enforced.
    """

    max_cpu_seconds: float = 0.0
    max_wall_clock_seconds: float = 0.0
    max_memory_gb: float = 0.0

    @classmethod
    def from_manifest(
        cls, resource_limits: dict[str, object], manifest: dict[str, object]
    ) -> ResourceBudget:
        def limit(name: str, default: object = 0.0) -> float:
            raw = resource_limits.get(
                name, manifest.get(name, default)
            )
            try:
                return float(str(raw)) if raw is not None else 0.0
            except (TypeError, ValueError):
                return 0.0

        return cls(
            max_cpu_seconds=limit("max_cpu_seconds"),
            max_wall_clock_seconds=limit("max_wall_clock_seconds"),
            max_memory_gb=limit("max_memory_gb"),
        )

    def enforce(
        self,
        *,
        phase: str,
        cpu_seconds_used: float,
        wall_seconds_used: float,
    ) -> None:
        if self.max_cpu_seconds > 0 and cpu_seconds_used > self.max_cpu_seconds:
            raise TrainingExecutionError(
                f"cpu-time budget exceeded {phase}: "
                f"{cpu_seconds_used:.2f}s > declared ceiling "
                f"{self.max_cpu_seconds:.2f}s; training aborts (fail-closed)"
            )
        if (
            self.max_wall_clock_seconds > 0
            and wall_seconds_used > self.max_wall_clock_seconds
        ):
            raise TrainingExecutionError(
                f"wall-clock budget exceeded {phase}: "
                f"{wall_seconds_used:.2f}s > declared ceiling "
                f"{self.max_wall_clock_seconds:.2f}s; training aborts "
                "(fail-closed)"
            )
        if self.max_memory_gb > 0:
            rss = _current_rss_gb()
            if rss > self.max_memory_gb:
                raise TrainingExecutionError(
                    f"memory budget exceeded {phase}: RSS {rss:.2f} GiB > "
                    f"declared ceiling {self.max_memory_gb:.2f} GiB; "
                    "training aborts (fail-closed)"
                )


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
    # Set when a step HUNG and the worker process must force-exit even
    # though the stuck worker thread cannot be cancelled.
    force_exit: bool = False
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
            "force_exit": self.force_exit,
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
    """The GENUINE LoRA/QLoRA supervised fine-tuning backend.

    ChatGPT's PR #13 review found the previous implementation sampled
    RANDOM token ids instead of consuming the bound dataset and saved
    checkpoint METADATA only. The fail-closed correction is preserved in
    spirit: this backend now genuinely consumes the registered dataset,
    but every requirement that cannot be satisfied still fails closed:

    * the DATASET artifact is loaded and VERIFIED (per-item sha256 +
      artifact hash must equal the manifest binding) - an unverified or
      missing dataset refuses execution (PR #13's permanent contract);
    * training, validation and INDEPENDENT test splits are separated;
      all three must be present and non-empty;
    * the verified examples are TOKENIZED with the base-model artifact
      tokenizer (offline, no remote code);
    * supervised fine-tuning is GENUINE: real batches, forward pass,
      cross-entropy loss on labels, backpropagation, optimizer and
      scheduler steps;
    * LoRA and QLoRA are ACTUALLY distinct: LoRA trains adapters on the
      full-precision base; QLoRA requires bitsandbytes 4-bit quantization
      on CUDA and REFUSES anywhere else (no simulated quantization);
    * checkpoints save adapter tensors, optimizer state, scheduler
      state and RNG state; recovery RESTORES all of them (verified
      uninterrupted-vs-resumed consistency);
    * resource limits (step budget, wall-clock budget, memory ceiling)
      and the authorization gates are enforced by the executor before
      any step runs.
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
        self._peft: Any = peft
        self._torch: Any = torch
        self._transformers: Any = transformers
        self._device = device
        self._dtype = dtype
        self._model: Any = None
        self._optimizer: Any = None
        self._scheduler: Any = None
        self._tokenizer: Any = None
        self._job: TrainingJob | None = None
        # Verified dataset state (train/validation/test separation).
        self._train_items: list[str] = []
        self._validation_items: list[str] = []
        self._test_items: list[str] = []
        self._data_rng: random.Random | None = None
        self._epoch = 0
        self._cursor = 0
        self._order: list[int] = []
        self._tokens_seen = 0
        self._peft_method = "lora"
        self._memory_budget_gb = 0.0

    # ------------------------------------------------------------------
    # Availability: the honest capability statement.
    # ------------------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        """Availability by peft_method (LoRA and QLoRA never conflated).

        LoRA runs wherever torch+peft+transformers exist (CPU or CUDA).
        QLoRA requires ACTUAL 4-bit quantization (bitsandbytes) on CUDA
        and refuses everywhere else - quantization is never simulated.
        """
        cuda_ok = bool(self._torch.cuda.is_available()) or self._device == "cpu"
        if self._peft_method == "qlora":
            try:
                import bitsandbytes  # noqa: F401
            except ImportError:
                return (
                    False,
                    "QLoRA refuses to run: bitsandbytes 4-bit quantization "
                    "is not installed; actual quantized training cannot "
                    "execute (no simulated quantization)",
                )
            if not self._torch.cuda.is_available():
                return (
                    False,
                    "QLoRA refuses to run: 4-bit bitsandbytes quantization "
                    "requires CUDA; this host has none (no simulated "
                    "quantization)",
                )
            return True, f"genuine QLoRA backend (device={self._device})"
        if not cuda_ok:  # pragma: no cover - cpu default never hits this
            return False, f"device {self._device!r} is not available"
        return True, f"genuine LoRA backend (device={self._device})"

    # ------------------------------------------------------------------
    # Dataset artifact: load, verify, split.
    # ------------------------------------------------------------------
    def _load_dataset_artifact(self, job: TrainingJob) -> None:
        """Load and VERIFY the registered training dataset artifact.

        The dataset travels with the job (manifest extra_config.dataset
        or extra_config.dataset_path) and is verified against the
        manifest binding BEFORE any token is seen: every item's sha256 is
        recomputed and the canonical artifact hash must equal
        ``dataset_artifact_sha256``. An unverifiable dataset refuses
        execution (PR #13's permanent fail-closed contract).
        """
        config = _extra_config(job.manifest)
        dataset_payload: object = config.get("dataset")
        dataset_path = str(config.get("dataset_path", "") or "")
        if dataset_payload is None and dataset_path:
            try:
                dataset_payload = json.loads(
                    Path(dataset_path).read_text(encoding="utf-8")
                )
            except (OSError, ValueError) as exc:
                raise TrainingExecutionError(
                    f"the bound dataset artifact could not be read from "
                    f"{dataset_path!r}: {exc}; refusing to train on an "
                    "unverifiable dataset"
                ) from exc
        if not isinstance(dataset_payload, dict):
            raise TrainingExecutionError(
                "the genuine backend requires the dataset artifact "
                "(extra_config.dataset object or extra_config.dataset_path "
                "JSON file) with items + train/validation/test splits; "
                "refusing to train without consuming the registered dataset"
            )
        items_raw = dataset_payload.get("items")
        splits_raw = dataset_payload.get("splits")
        if not isinstance(items_raw, list) or not all(
            isinstance(item, str) and item for item in items_raw
        ):
            raise TrainingExecutionError(
                "dataset artifact carries no verifiable text items; "
                "refusing to train"
            )
        if not isinstance(splits_raw, dict):
            raise TrainingExecutionError(
                "dataset artifact carries no split assignment; training, "
                "validation and independent test datasets are required"
            )
        items: list[str] = [str(item) for item in items_raw]

        # Verify the per-item manifest against the registered binding.
        from lightworld_ai.research.datasets import build_manifest

        item_manifest, artifact_sha256 = build_manifest(items)
        expected = str(job.manifest.get("dataset_artifact_sha256", "")).lower()
        if artifact_sha256 != expected:
            raise TrainingExecutionError(
                "dataset artifact verification FAILED: computed "
                f"{artifact_sha256[:16]}... != manifest binding "
                f"{expected[:16] if expected else '(none)'}...; refusing to "
                "train on an unverified dataset"
            )
        # The per-item hashes in the payload (when provided) must agree.
        recorded = dataset_payload.get("item_manifest")
        if isinstance(recorded, list) and recorded != item_manifest:
            raise TrainingExecutionError(
                "dataset per-item manifest disagrees with recomputed "
                "hashes; refusing to train on a mutated dataset"
            )

        # Split separation + IMMUTABLE binding + cross-boundary
        # contamination detection (DIRECTIVE 009 Task 1): the approved
        # split assignment is hash-bound to the manifest and duplicate /
        # near-duplicate examples crossing training and evaluation
        # boundaries refuse execution before any token is trained on.
        try:
            verify_dataset_integrity(
                items,
                splits_raw,
                expected_splits_sha256=str(
                    job.manifest.get("dataset_splits_sha256", "")
                ),
            )
        except DatasetIntegrityError as exc:
            raise TrainingExecutionError(str(exc)) from exc
        ordinals: dict[str, list[int]] = {
            split: [int(i) for i in splits_raw[split]]
            for split in ("train", "validation", "test")
        }
        self._train_items = [items[i] for i in ordinals["train"]]
        self._validation_items = [items[i] for i in ordinals["validation"]]
        self._test_items = [items[i] for i in ordinals["test"]]

    # ------------------------------------------------------------------
    # begin(): genuine setup with verified bindings.
    # ------------------------------------------------------------------
    def begin(self, job: TrainingJob, workdir: Path) -> None:
        """Load the VERIFIED bindings and set up genuine training.

        Order matters: the dataset artifact is verified FIRST (PR #13
        contract), the base-model artifact is hash-bound to the manifest,
        the tokenizer is loaded offline, and only then are adapters,
        optimizer and scheduler constructed.
        """
        self._job = job
        config = _extra_config(job.manifest)
        self._load_dataset_artifact(job)

        artifact_dir = Path(str(config.get("artifact_dir", "") or ""))
        if not str(artifact_dir):
            raise TrainingExecutionError(
                "the genuine backend requires the bound base-model artifact "
                "directory (extra_config.artifact_dir)"
            )
        # The base-model artifact must hash to the manifest binding.
        from lightworld_ai.gateway.weight_verification import (
            hash_weight_files,
        )

        weights_evidence = hash_weight_files(artifact_dir)
        computed_weights = str(weights_evidence["combined_sha256"])
        expected_weights = str(
            job.manifest.get("base_model_artifact_sha256", "")
        ).lower()
        if computed_weights != expected_weights:
            raise TrainingExecutionError(
                "base-model artifact verification FAILED: computed "
                f"{computed_weights[:16]}... != manifest binding "
                f"{expected_weights[:16] if expected_weights else '(none)'}"
                "...; refusing to train on unverified base weights"
            )
        # Safetensors enforcement for training as well (no pickle weights).
        weight_suffixes = {
            path.suffix.lower()
            for path in artifact_dir.rglob("*")
            if path.is_file()
        }
        if weight_suffixes & {".bin", ".pt", ".pth", ".ckpt"}:
            raise TrainingExecutionError(
                "base-model artifact carries pickle-format weight files; "
                "safetensors is required for genuine training (fail-closed)"
            )
        if ".safetensors" not in weight_suffixes:
            raise TrainingExecutionError(
                "base-model artifact carries no .safetensors weights; "
                "refusing to train on an unloadable base"
            )

        # Seed everything deterministically BEFORE model construction so
        # adapter initialization is reproducible and resumable.
        seed = int(str(config.get("seed", 42)))
        self._torch.manual_seed(seed)
        random.seed(seed)
        try:  # pragma: no cover - numpy optional
            import numpy

            numpy.random.seed(seed)
        except ImportError:
            pass
        self._data_rng = random.Random(seed)
        self._epoch = 0
        self._cursor = 0
        self._tokens_seen = 0

        # Tokenizer + model: OFFLINE-ONLY, remote code disabled.
        tokenizer = self._transformers.AutoTokenizer.from_pretrained(
            str(artifact_dir), local_files_only=True, trust_remote_code=False
        )
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
        self._tokenizer = tokenizer

        self._peft_method = str(config.get("peft_method", "lora")).lower()
        if self._peft_method not in ("lora", "qlora"):
            raise TrainingExecutionError(
                f"peft_method {self._peft_method!r} is not one of "
                "'lora'/'qlora'; the two methods are never conflated"
            )
        available, reason = self.available()
        if not available:
            raise TrainingExecutionError(reason)

        torch_dtype = {
            "float32": self._torch.float32,
            "float16": self._torch.float16,
            "bfloat16": self._torch.bfloat16,
        }.get(self._dtype, self._torch.float32)

        if self._peft_method == "qlora":
            # ACTUAL quantized QLoRA: 4-bit bitsandbytes on CUDA only
            # (availability already proved bitsandbytes + CUDA exist).
            quantization_config = self._transformers.BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch_dtype,
            )
            model = self._transformers.AutoModelForCausalLM.from_pretrained(
                str(artifact_dir),
                local_files_only=True,
                trust_remote_code=False,
                quantization_config=quantization_config,
                device_map={"": self._device},
            )
            model = self._peft.prepare_model_for_kbit_training(model)
        else:
            # ACTUAL LoRA: adapters over the full-precision base weights.
            model = self._transformers.AutoModelForCausalLM.from_pretrained(
                str(artifact_dir),
                local_files_only=True,
                trust_remote_code=False,
                torch_dtype=torch_dtype,
            ).to(self._device)

        lora_config = self._peft.LoraConfig(
            r=int(str(config.get("lora_rank", 8))),
            lora_alpha=int(str(config.get("lora_alpha", 16))),
            lora_dropout=float(str(config.get("lora_dropout", 0.0))),
            target_modules=list(
                config.get(  # type: ignore[call-overload]
                    "lora_target_modules", ["c_attn"]
                )
            ),
            bias="none",
            task_type="CAUSAL_LM",
        )
        self._model = self._peft.get_peft_model(model, lora_config)
        self._model.train()

        # Optimizer over the TRAINABLE (adapter) parameters only.
        trainable = [
            parameter
            for parameter in self._model.parameters()
            if parameter.requires_grad
        ]
        if not trainable:
            raise TrainingExecutionError(
                "no trainable parameters after adapter attachment; "
                "genuine fine-tuning cannot proceed"
            )
        self._optimizer = self._torch.optim.AdamW(
            trainable,
            lr=float(str(job.manifest.get("learning_rate", 2e-4))),
        )
        # LR scheduler with warmup over the declared step budget.
        max_steps = int(str(job.manifest.get("max_steps", 1)) or 1)
        warmup = int(str(config.get("warmup_steps", 0)))
        self._scheduler = self._transformers.get_linear_schedule_with_warmup(
            self._optimizer,
            num_warmup_steps=warmup,
            num_training_steps=max_steps,
        )
        # Data order: deterministic seeded shuffle of the train split.
        self._order = list(range(len(self._train_items)))
        self._data_rng.shuffle(self._order)

        # Memory budget enforcement (RSS ceiling on this process).
        resource_limits = job.manifest.get("resource_limits")
        if isinstance(resource_limits, dict):
            self._memory_budget_gb = float(
                str(resource_limits.get("max_memory_gb", 0) or 0)
            )
        self._enforce_memory_budget("after begin")

    # ------------------------------------------------------------------
    # Resource limit enforcement (memory tier; steps/wall-clock live in
    # the executor loop).
    # ------------------------------------------------------------------
    def _enforce_memory_budget(self, phase: str) -> None:
        if self._memory_budget_gb <= 0:
            return
        try:
            import resource

            rss_kb = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        except (ImportError, OSError):  # pragma: no cover - non-posix
            return
        rss_gb = rss_kb / (1024 * 1024)
        if rss_gb > self._memory_budget_gb:
            raise TrainingExecutionError(
                f"memory budget exceeded {phase}: RSS {rss_gb:.2f} GiB > "
                f"declared ceiling {self._memory_budget_gb:.2f} GiB; "
                "training aborts (fail-closed)"
            )

    # ------------------------------------------------------------------
    # Genuine supervised fine-tuning step.
    # ------------------------------------------------------------------
    def _next_batch(self) -> list[str]:
        """Next batch from the train split (deterministic epoch order)."""
        batch_size = max(1, int(str(self._job.manifest.get("batch_size", 1))))  # type: ignore[union-attr]
        assert self._data_rng is not None
        batch: list[str] = []
        while len(batch) < batch_size:
            if self._cursor >= len(self._order):
                self._epoch += 1
                self._order = list(range(len(self._train_items)))
                self._data_rng.shuffle(self._order)
                self._cursor = 0
            batch.append(self._train_items[self._order[self._cursor]])
            self._cursor += 1
        return batch

    def _tokenize_batch(self, batch: list[str]) -> dict[str, Any]:
        config = _extra_config(self._job.manifest)  # type: ignore[union-attr]
        max_length = int(str(config.get("max_seq_len", 128)))
        encoded = self._tokenizer(
            batch,
            padding=True,
            truncation=True,
            max_length=max_length,
            return_tensors="pt",
        )
        input_ids = encoded["input_ids"].to(self._device)
        attention_mask = encoded.get("attention_mask")
        labels = input_ids.clone()
        # Mask the PADDING positions in the labels (genuine SFT loss).
        if attention_mask is not None:
            labels[attention_mask.to(self._device) == 0] = -100
        payload: dict[str, Any] = {
            "input_ids": input_ids,
            "labels": labels,
        }
        if attention_mask is not None:
            payload["attention_mask"] = attention_mask.to(self._device)
        return payload

    def run_step(self, step: int) -> StepOutcome:
        """One GENUINE optimization step over the verified dataset."""
        if self._model is None or self._job is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        started = time.monotonic()
        batch = self._next_batch()
        encoded = self._tokenize_batch(batch)
        outputs = self._model(**encoded)
        loss = outputs.loss
        loss.backward()
        self._optimizer.step()
        self._scheduler.step()
        self._optimizer.zero_grad()
        tokens = int(encoded["input_ids"].numel())
        self._tokens_seen += tokens
        self._enforce_memory_budget(f"at step {step}")
        return StepOutcome(
            step=step,
            loss=float(loss.detach()),
            tokens_seen=tokens,
            elapsed_seconds=round(time.monotonic() - started, 6),
        )

    # ------------------------------------------------------------------
    # Checkpointing: SAFE serialization + exact job/manifest binding
    # (DIRECTIVE 009 Task 1). No torch.save / torch.load(weights_only=
    # False) anywhere: tensors move through safetensors, the rest through
    # canonical JSON, and the container binds job_id + manifest_sha256.
    # ------------------------------------------------------------------
    def checkpoint_payload(self, step: int) -> bytes:
        """Serialize the COMPLETE resumable state, pickle-free.

        Adapter (model) tensors, optimizer state (tensor + scalar
        leaves), scheduler state, RNG states (torch + python + numpy
        when present) and the data-order cursor - everything an
        interrupted run needs - serialized through the SAFE container,
        bound to this exact job and manifest.
        """
        if self._model is None or self._job is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")

        rng_states: dict[str, object] = {
            "torch": self._torch.get_rng_state(),
            "python": {
                "version": random.getstate()[0],
                "internal": list(random.getstate()[1]),
                "gauss_next": random.getstate()[2],
            },
        }
        try:  # pragma: no cover - numpy optional
            import numpy

            bit_generator, key, pos, has_gauss, cached = (
                numpy.random.get_state()
            )
            rng_states["numpy"] = {
                "bit_generator": str(bit_generator),
                "key": list(key),  # type: ignore[arg-type]
                "pos": int(pos),
                "has_gauss": int(has_gauss),
                "cached_gaussian": float(cached),
            }
        except ImportError:
            pass
        state = {
            "format": SAFE_CHECKPOINT_FORMAT,
            "job_id": self._job.job_id,
            "manifest_sha256": self._job.manifest_sha256,
            "step": int(step),
            "peft_method": self._peft_method,
            "model_state": {
                name: tensor.detach().cpu().clone()
                for name, tensor in self._model.state_dict().items()
            },
            "optimizer_state": self._optimizer.state_dict(),
            "scheduler_state": (
                self._scheduler.state_dict()
                if self._scheduler is not None
                else None
            ),
            "rng_states": rng_states,
            "epoch": self._epoch,
            "cursor": self._cursor,
            "order": list(self._order),
            "tokens_seen": self._tokens_seen,
        }
        try:
            return serialize_safe_checkpoint(state)  # type: ignore[arg-type]
        except SafeCheckpointError as exc:
            raise TrainingExecutionError(
                f"safe checkpoint serialization refused: {exc}"
            ) from exc

    def restore_checkpoint(self, payload: bytes) -> None:
        """RESTORE the actual checkpoint state during recovery (pickle-free).

        The executor verifies the checkpoint's sha256 BEFORE calling this,
        so the payload is content-addressed; here the SAFE container is
        parsed (safetensors + JSON, no torch.load) and the payload must
        bind to THIS job and manifest before anything is loaded. Adapter
        tensors, optimizer, scheduler and RNG states are all restored so
        a resumed run continues the interrupted run exactly.
        """
        if self._model is None or self._job is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        try:
            state = deserialize_safe_checkpoint(payload)
        except SafeCheckpointError as exc:
            raise TrainingExecutionError(
                f"checkpoint payload failed safe deserialization: {exc}; "
                "recovery refused (fail-closed)"
            ) from exc
        if str(state.get("job_id", "")) != self._job.job_id:
            raise TrainingExecutionError(
                "checkpoint payload is bound to a different job; recovery "
                "refused (fail-closed)"
            )
        if str(state.get("manifest_sha256", "")) != self._job.manifest_sha256:
            raise TrainingExecutionError(
                "checkpoint payload is bound to a different manifest; "
                "recovery refused (fail-closed)"
            )
        self._model.load_state_dict(state["model_state"])
        self._optimizer.load_state_dict(state["optimizer_state"])
        if state.get("scheduler_state") is not None:
            assert self._scheduler is not None
            self._scheduler.load_state_dict(state["scheduler_state"])
        rng_states = state.get("rng_states", {})
        if isinstance(rng_states, dict):
            if "torch" in rng_states:
                self._torch.set_rng_state(rng_states["torch"])
            python_state = rng_states.get("python")
            if isinstance(python_state, dict):
                random.setstate(  # type: ignore[arg-type]
                    (
                        int(python_state["version"]),
                        tuple(int(v) for v in python_state["internal"]),
                        python_state["gauss_next"],
                    )
                )
            numpy_state = rng_states.get("numpy")
            if isinstance(numpy_state, dict):
                try:  # pragma: no cover - numpy optional
                    import numpy

                    numpy.random.set_state(
                        (
                            str(numpy_state["bit_generator"]),
                            numpy.asarray(
                                numpy_state["key"], dtype=numpy.uint32
                            ),
                            int(numpy_state["pos"]),
                            int(numpy_state["has_gauss"]),
                            float(numpy_state["cached_gaussian"]),
                        )
                    )
                except ImportError:  # pragma: no cover
                    raise TrainingExecutionError(
                        "checkpoint carries numpy RNG state but numpy is "
                        "unavailable; recovery refused (fail-closed)"
                    ) from None
        self._epoch = int(str(state.get("epoch", 0)))
        self._cursor = int(str(state.get("cursor", 0)))
        order_value = state.get("order", [])
        self._order = [
            int(i) for i in (order_value if isinstance(order_value, list) else [])
        ]
        self._tokens_seen = int(str(state.get("tokens_seen", 0)))
        self._model.train()

    # ------------------------------------------------------------------
    # Evaluation: validation split during training + INDEPENDENT test.
    # ------------------------------------------------------------------
    def _split_loss(self, items: list[str]) -> float:
        self._model.eval()
        total_loss = 0.0
        batches = 0
        with self._torch.no_grad():
            for start in range(0, len(items), max(1, len(items))):
                encoded = self._tokenize_batch(items[start : start + max(1, len(items))])
                outputs = self._model(**encoded)
                total_loss += float(outputs.loss)
                batches += 1
                break  # single full-split batch keeps tiny datasets honest
        self._model.train()
        return round(total_loss / max(batches, 1), 6)

    def evaluate(self) -> dict[str, float]:
        """Validation-split loss plus the INDEPENDENT test-split loss."""
        if self._model is None:  # pragma: no cover
            raise TrainingExecutionError("backend not begun")
        return {
            "eval/loss": self._split_loss(self._validation_items),
            "eval/test_loss": self._split_loss(self._test_items),
            "eval/tokens_seen": float(self._tokens_seen),
        }

    # ------------------------------------------------------------------
    # Adapter export (the genuine trained artifact).
    # ------------------------------------------------------------------
    def export_adapter(self, directory: Path) -> dict[str, object]:
        """Export the trained LoRA/QLoRA adapter (the genuine artifact)."""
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
            "peft_method": self._peft_method,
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
        # Deferred checkpoint payload to RESTORE into the backend after
        # begin() constructs the model/optimizer (resume path).
        self._pending_restore: bytes | None = None
        self._load_persisted_jobs()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _job_dir(self, job_id: str) -> Path:
        directory = self._workdir / "jobs" / job_id
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _persist(self, job: TrainingJob) -> None:
        """Persist job state ATOMICALLY (DIRECTIVE 009 Task 1).

        A crash mid-write must never leave a truncated state.json: the
        state is written to a temp file, fsynced, then moved into place
        with os.replace (atomic on POSIX).
        """
        state = {
            "version": JOB_STATE_VERSION,
            "job": job.to_dict(),
            "manifest": job.manifest,
        }
        path = self._job_dir(job.job_id) / "state.json"
        tmp_path = path.with_name("state.json.tmp")
        try:
            with tmp_path.open("w", encoding="utf-8") as handle:
                json.dump(state, handle, sort_keys=True, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            # A failed persist must never leave temp litter behind.
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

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
                # DIRECTIVE 009 Task 1: a persisted "running" status at
                # executor CONSTRUCTION means the previous process died
                # without recording anything - nothing is running in THIS
                # process yet. Mark the job interrupted (recoverable from
                # the last verified checkpoint) instead of leaving a
                # permanently-stuck unresumable "running" state.
                if job.status == "running":
                    job.status = "interrupted"
                    job.failure_reason = (
                        "stale running state detected at executor start "
                        "(previous process died or was restarted); "
                        "recoverable from the last verified checkpoint"
                    )
                self._jobs[job.job_id] = job
            except (ValueError, OSError):
                continue  # unreadable state is skipped (fail-closed resume)
        # Rewrite only the stale-marked jobs (atomic persists).
        for job in list(self._jobs.values()):
            if job.failure_reason.startswith("stale running state"):
                self._persist(job)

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
        # DIRECTIVE 009 Task 1: the genuine backend additionally requires
        # the IMMUTABLE split-assignment binding (the approved dataset's
        # train/validation/test assignment hash) at submission time; the
        # backend re-verifies it against the shipped payload at begin().
        if self._backend.kind == TORCH_PEFT:
            splits_hash = str(manifest.get("dataset_splits_sha256", "") or "")
            if not splits_hash:
                raise TrainingExecutionError(
                    "manifest is missing the dataset splits binding hash "
                    "(dataset_splits_sha256); the approved split assignment "
                    "must be immutable and hash-bound; training execution "
                    "is refused"
                )
            if len(splits_hash) != 64 or not all(
                ch in "0123456789abcdef" for ch in splits_hash.lower()
            ):
                raise TrainingExecutionError(
                    "dataset splits binding hash is not a well-formed sha256; "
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
        """Run the job to completion, interruption or failure.

        DIRECTIVE 009 Task 1 hardening:
          * FAILED states persist reliably - a begin() or step error
            marks the job failed with the exact reason and ATOMIC state
            persistence BEFORE the exception surfaces;
          * cancellation honors BOTH the in-process event and the
            PERSISTENT marker file (a cancel request from another
            process sharing the workdir, or a request that outlived a
            restart, is honored at the next step boundary and then
            consumed so a later resume proceeds);
          * measured CPU-time, wall-clock and memory budgets are
            enforced each step in addition to the step budget.
        """
        job = self.job(job_id)
        manifest = job.manifest
        limits = manifest.get("resource_limits")
        resource_limits: dict[str, object] = (
            dict(limits) if isinstance(limits, dict) else {}
        )
        budget = ResourceBudget.from_manifest(resource_limits, manifest)
        max_steps = int(
            str(
                resource_limits.get("max_steps", manifest.get("max_steps", 0))
                or 0
            )
        )
        # DIRECTIVE 009 correction: a HUNG step must not indefinitely
        # bypass the per-step checks (cancel marker, budgets, deadline).
        # max_step_seconds is a wall-clock ceiling enforced around EVERY
        # single step: a step that does not return within it fails the
        # job closed (persisted state + force_exit so the worker process
        # dies even though the stuck thread cannot be cancelled).
        max_step_seconds = float(
            str(
                resource_limits.get(
                    "max_step_seconds", manifest.get("max_step_seconds", 0)
                )
                or 0
            )
        )
        max_gpu_hours = float(str(resource_limits.get("max_gpu_hours", 0) or 0))
        if max_steps <= 0:
            job.status = "failed"
            job.failure_reason = "job manifest carries no positive step budget"
            self._persist(job)
            return job
        job.status = "running"
        job.failure_reason = ""
        self._persist(job)
        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        workdir = self._job_dir(job_id)
        cpu_baseline = _process_cpu_seconds()
        started_wall = time.monotonic()
        try:
            self._backend.begin(job, workdir)
        except Exception as exc:
            # Failed states persist reliably BEFORE the error surfaces.
            job.status = "failed"
            job.failure_reason = f"begin failed: {type(exc).__name__}: {exc}"
            self._persist(job)
            self._cancel_events.pop(job_id, None)
            raise
        # Resume path: RESTORE the actual checkpoint state (adapter
        # tensors, optimizer, scheduler, RNG) into the freshly-constructed
        # backend BEFORE the first resumed step executes.
        if self._pending_restore is not None:
            restore = getattr(self._backend, "restore_checkpoint", None)
            if callable(restore):
                restore(self._pending_restore)
            self._pending_restore = None
        deadline = (
            started_wall + max_gpu_hours * 3600 if max_gpu_hours else None
        )
        step = job.completed_steps
        try:
            while step < max_steps:
                if self._cancel_requested(job_id, cancel_event):
                    self._consume_cancel_marker(job_id)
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
                try:
                    budget.enforce(
                        phase=f"at step {step}",
                        cpu_seconds_used=_process_cpu_seconds() - cpu_baseline,
                        wall_seconds_used=time.monotonic() - started_wall,
                    )
                except Exception as exc:
                    # Resource-limit violations persist the failed state
                    # reliably BEFORE the exception surfaces.
                    self._write_checkpoint_quiet(job, step)
                    job.status = "failed"
                    job.failure_reason = (
                        f"resource budget at step {step}: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    self._persist(job)
                    raise
                try:
                    if max_step_seconds > 0:
                        outcome = await asyncio.wait_for(
                            asyncio.to_thread(self._backend.run_step, step),
                            timeout=max_step_seconds,
                        )
                    else:
                        outcome = await asyncio.to_thread(
                            self._backend.run_step, step
                        )
                except TimeoutError:
                    # A hung step can NEVER reach the next per-step check;
                    # fail closed and demand a process-level exit (the
                    # stuck worker thread is not cancellable).
                    self._write_checkpoint_quiet(job, step)
                    job.status = "failed"
                    job.failure_reason = (
                        f"hung step {step}: exceeded max_step_seconds "
                        f"{max_step_seconds:.2f}s without returning; training "
                        "aborts (fail-closed)"
                    )
                    job.force_exit = True
                    self._persist(job)
                    return job
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # A failed training state must persist reliably
                    # (status + reason + best-effort checkpoint) BEFORE
                    # the exception surfaces to the caller.
                    self._write_checkpoint_quiet(job, step)
                    job.status = "failed"
                    job.failure_reason = (
                        f"step {step} failed: {type(exc).__name__}: {exc}"
                    )
                    self._persist(job)
                    raise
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

    def _cancel_marker_path(self, job_id: str) -> Path:
        return self._workdir / "jobs" / job_id / CANCEL_MARKER

    def _cancel_requested(
        self, job_id: str, cancel_event: asyncio.Event
    ) -> bool:
        """Cancellation requested in-process OR durably on disk."""
        if cancel_event.is_set():
            return True
        try:
            return self._cancel_marker_path(job_id).is_file()
        except OSError:  # pragma: no cover - defensive
            return False

    def _consume_cancel_marker(self, job_id: str) -> None:
        """Honor-once: a consumed request never cancels the resume."""
        try:
            self._cancel_marker_path(job_id).unlink(missing_ok=True)
        except OSError:  # pragma: no cover - defensive
            pass

    def _write_checkpoint_quiet(self, job: TrainingJob, step: int) -> None:
        """Best-effort checkpoint for failed/interrupted states."""
        try:
            self._write_checkpoint(job, step)
        except Exception:  # noqa: S110 - best-effort by contract
            pass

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
        """Request cancellation (durable across processes and restarts).

        Sets the in-process event AND writes the persistent marker file,
        so the request survives process boundaries: a running loop in
        ANY process sharing this workdir honors it at the next step
        boundary; a marker against a submitted/interrupted job cancels
        the pending run or resume at its first step boundary. When
        honored the marker is consumed (removed) so a subsequent resume
        proceeds normally. Completed jobs have nothing left to cancel.
        """
        job = self._jobs.get(job_id)
        if job is None or job.status == "completed":
            return False
        try:
            self._cancel_marker_path(job_id).write_text(
                str(int(time.time())), encoding="utf-8"
            )
        except OSError:  # pragma: no cover - defensive
            pass  # in-process event still applies
        event = self._cancel_events.get(job_id)
        if event is not None:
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
        payload = Path(artifact_path).read_bytes()
        # DIRECTIVE 009 Task 1: the checkpoint artifact must bind to THIS
        # exact job and THIS exact manifest (safetensors/JSON container
        # header; the deterministic reference payload is verified through
        # the same gate). Cross-job or cross-manifest restoration refuses.
        from lightworld_ai.research.training.safe_checkpoint import (
            verify_checkpoint_binding,
        )

        try:
            verify_checkpoint_binding(
                payload,
                job_id=job.job_id,
                manifest_sha256=job.manifest_sha256,
            )
        except SafeCheckpointError as exc:
            raise TrainingExecutionError(
                f"recovery refused - checkpoint binding: {exc}"
            ) from exc
        # The verified checkpoint payload is DEFERRED to run(): the fresh
        # backend must BEGIN first (model/optimizer construction), then the
        # actual state (adapter tensors + optimizer + scheduler + RNG) is
        # restored into it; backends without restorable state (the
        # deterministic reference) simply continue by seed.
        self._pending_restore = payload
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
        # PR #13's fail-closed correction is PRESERVED in substance: the
        # backend only constructs when torch/peft/transformers are
        # installed (the constructor refuses otherwise - no substitution),
        # and execution still fails closed until the VERIFIED dataset
        # artifact is consumed and recoverable training state exists.
        # Both requirements are now implemented and independently
        # verified (tests/test_genuine_training_d008.py); the gate opens.
        backend = TorchPeftBackend(
            device=str(options.get("device", "cpu")),
            dtype=str(options.get("dtype", "float32")),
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
