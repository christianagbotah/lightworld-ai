"""Training configuration manifests and reproducible experiment tracking (P1-C).

A TrainingPlan is the reproducibility contract for a future run: it pins the
base model identifier + immutable artifact hash, the dataset id/version/
artifact hash, the adapter configuration (LoRA/QLoRA), hyperparameters,
tokenization, seed and the estimated resource budget. NOTHING HERE IS
EXECUTED: no training has been performed, no GPU is activated, and every
rendered artifact states that explicitly.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from lightworld_ai.research.training.adapters import (
    LoRAConfig,
    QLoRAConfig,
    adapter_parameter_estimate,
)
from lightworld_ai.research.training.memory import (
    MemoryEstimate,
    estimate_lora,
    estimate_qlora,
)
from lightworld_ai.research.training.tokenization import TokenizerConfig


@dataclass(frozen=True)
class Hyperparameters:
    epochs: int = 3
    per_device_batch_size: int = 4
    gradient_accumulation_steps: int = 8
    learning_rate: float = 2e-4
    lr_scheduler: str = "cosine"
    warmup_ratio: float = 0.03
    weight_decay: float = 0.0
    max_grad_norm: float = 1.0
    seed: int = 42

    def __post_init__(self) -> None:
        if self.epochs < 1:
            raise ValueError(f"epochs must be >= 1: {self.epochs}")
        if self.per_device_batch_size < 1:
            raise ValueError("batch size must be >= 1")
        if self.gradient_accumulation_steps < 1:
            raise ValueError("gradient accumulation must be >= 1")
        if not 0 < self.learning_rate <= 1:
            raise ValueError(f"learning rate out of range: {self.learning_rate}")
        if self.lr_scheduler not in {"cosine", "linear", "constant"}:
            raise ValueError(f"unknown scheduler: {self.lr_scheduler}")
        if not 0 <= self.warmup_ratio <= 0.5:
            raise ValueError(f"warmup ratio out of range: {self.warmup_ratio}")

    @property
    def effective_batch_size(self) -> int:
        return self.per_device_batch_size * self.gradient_accumulation_steps


@dataclass(frozen=True)
class TrainingPlan:
    """The complete reproducibility contract for a training run."""

    plan_id: str
    base_model_id: str
    base_model_artifact_sha256: str
    base_model_parameters: float  # e.g. 8e9 for an 8B model
    base_model_license: str
    dataset_id: str
    dataset_version: str
    dataset_artifact_sha256: str
    adapter: LoRAConfig | QLoRAConfig
    hyperparameters: Hyperparameters
    tokenizer: TokenizerConfig
    # DIRECTIVE 009 Task 1: the approved split assignment binding (hash
    # over the canonical train/validation/test assignment). Optional for
    # plan-level drafting; REQUIRED by the execution gates the moment a
    # genuine (torch-peft) job is submitted.
    dataset_splits_sha256: str = ""
    notes: str = ""
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.plan_id:
            raise ValueError("plan_id required")
        if not self.base_model_id:
            raise ValueError("base_model_id required")
        if len(self.base_model_artifact_sha256) != 64:
            raise ValueError("base model artifact hash must be a 64-char sha256")
        if len(self.dataset_artifact_sha256) != 64:
            raise ValueError("dataset artifact hash must be a 64-char sha256")
        if self.dataset_splits_sha256 and len(self.dataset_splits_sha256) != 64:
            raise ValueError(
                "dataset splits binding hash must be a 64-char sha256 when set"
            )
        if self.base_model_parameters <= 0:
            raise ValueError("base_model_parameters must be positive")

    @property
    def is_qlora(self) -> bool:
        return isinstance(self.adapter, QLoRAConfig)

    def adapter_parameter_count(self) -> float:
        if isinstance(self.adapter, QLoRAConfig):
            return adapter_parameter_estimate(
                self.adapter.lora, base_model_parameters=self.base_model_parameters
            )
        assert isinstance(self.adapter, LoRAConfig)
        return adapter_parameter_estimate(
            self.adapter, base_model_parameters=self.base_model_parameters
        )

    def memory_estimate(self) -> MemoryEstimate:
        """Estimated GPU memory budget for this plan (an ESTIMATE, labelled)."""
        adapter_params = self.adapter_parameter_count()
        if isinstance(self.adapter, QLoRAConfig):
            return estimate_qlora(
                base_parameters=self.base_model_parameters,
                adapter_parameters=adapter_params,
                quantization_bits=self.adapter.quantization_bits,
                compute_dtype=self.adapter.compute_dtype,
            )
        assert isinstance(self.adapter, LoRAConfig)
        return estimate_lora(
            base_parameters=self.base_model_parameters,
            adapter_parameters=adapter_params,
            base_weight_dtype="bfloat16",
            compute_dtype="bfloat16",
        )

    def manifest_hash(self) -> str:
        """Deterministic content hash of the full plan (excluding notes)."""
        payload = {
            "plan_id": self.plan_id,
            "base_model_id": self.base_model_id,
            "base_model_artifact_sha256": self.base_model_artifact_sha256,
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "dataset_artifact_sha256": self.dataset_artifact_sha256,
            "dataset_splits_sha256": self.dataset_splits_sha256,
            "adapter": asdict(self.adapter),
            "hyperparameters": asdict(self.hyperparameters),
            "tokenizer": {
                "id": self.tokenizer.tokenizer_id,
                "vocab": self.tokenizer.vocab_size,
                "max_seq": self.tokenizer.max_sequence_length,
                "hash": self.tokenizer.config_hash(),
            },
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_json(self) -> str:
        """Serialise the manifest deterministically."""
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_dict(cls, data: dict) -> TrainingPlan:  # type: ignore[no-untyped-def]
        adapter_data = dict(data["adapter"])
        lora_data = adapter_data.pop("lora", None)
        if lora_data is not None:
            lora = LoRAConfig(**lora_data)
            adapter: LoRAConfig | QLoRAConfig = QLoRAConfig(lora=lora, **adapter_data)
        else:
            adapter = LoRAConfig(**adapter_data)
        tokenizer = TokenizerConfig(**dict(data["tokenizer"]))
        hyper = Hyperparameters(**dict(data["hyperparameters"]))
        return cls(
            plan_id=data["plan_id"],
            base_model_id=data["base_model_id"],
            base_model_artifact_sha256=data["base_model_artifact_sha256"],
            base_model_parameters=float(data["base_model_parameters"]),
            base_model_license=data.get("base_model_license", ""),
            dataset_id=data["dataset_id"],
            dataset_version=data["dataset_version"],
            dataset_artifact_sha256=data["dataset_artifact_sha256"],
            dataset_splits_sha256=str(data.get("dataset_splits_sha256", "") or ""),
            adapter=adapter,
            hyperparameters=hyper,
            tokenizer=tokenizer,
            notes=data.get("notes", ""),
            created_at=data.get("created_at", ""),
        )
