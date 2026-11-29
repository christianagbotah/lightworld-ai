"""Reproducible, provider-independent model training infrastructure (P1-C).

Modules:
  * tokenization  - tokenizer configuration with deterministic coverage stats
  * adapters      - LoRA / QLoRA configuration validation
  * memory        - GPU memory ESTIMATION formulas (full/LoRA/QLoRA)
  * plans         - training plan manifests + reproducibility hashes
  * checkpoints   - checkpoint manifests, hashes and retention policy
  * model_card    - model cards with mandatory honesty fields
  * quantization  - inference quantization + export manifests
  * compare       - bound evaluation-run comparison
  * plan_cli      - manifest validation CLI (nothing executes)

 NOTHING in this package performs training, activates GPUs or claims any
 model has been trained. See docs/TRAINING_INFRASTRUCTURE.md.
"""
from lightworld_ai.research.training.adapters import (
    LoRAConfig,
    QLoRAConfig,
    adapter_parameter_estimate,
)
from lightworld_ai.research.training.checkpoints import (
    CheckpointManifest,
    CheckpointPolicy,
    checkpoint_sha256,
    verify_checkpoint,
)
from lightworld_ai.research.training.compare import compare_runs
from lightworld_ai.research.training.memory import (
    MemoryEstimate,
    activation_estimate,
    estimate_full_finetune,
    estimate_lora,
    estimate_qlora,
)
from lightworld_ai.research.training.model_card import ModelCard, card_from_registry_row
from lightworld_ai.research.training.plans import Hyperparameters, TrainingPlan
from lightworld_ai.research.training.quantization import (
    ExportManifest,
    QuantizationConfig,
)
from lightworld_ai.research.training.tokenization import (
    TokenizerConfig,
    script_coverage,
)

__all__ = [
    "CheckpointManifest",
    "CheckpointPolicy",
    "ExportManifest",
    "Hyperparameters",
    "LoRAConfig",
    "MemoryEstimate",
    "ModelCard",
    "QLoRAConfig",
    "QuantizationConfig",
    "TokenizerConfig",
    "TrainingPlan",
    "activation_estimate",
    "adapter_parameter_estimate",
    "card_from_registry_row",
    "checkpoint_sha256",
    "compare_runs",
    "estimate_full_finetune",
    "estimate_lora",
    "estimate_qlora",
    "script_coverage",
    "verify_checkpoint",
]
