"""LoRA and QLoRA adapter configuration (P1-C).

Configuration dataclasses and validation only: no training library is
imported, nothing is executed. Every rule is validated fail-closed so an
invalid adapter configuration can never enter a training manifest.
"""
from __future__ import annotations

from dataclasses import dataclass

LORA_TARGET_MODULES_DEFAULT = (
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
)


@dataclass(frozen=True)
class LoRAConfig:
    """Standard LoRA (low-rank adaptation) configuration."""

    rank: int = 16
    alpha: float = 32.0
    dropout: float = 0.05
    target_modules: tuple[str, ...] = LORA_TARGET_MODULES_DEFAULT
    # rslora: scale = alpha / sqrt(rank) instead of alpha / rank
    use_rslora_scaling: bool = False
    bias: str = "none"

    def __post_init__(self) -> None:
        if self.rank < 1 or self.rank > 1024:
            raise ValueError(f"LoRA rank out of range: {self.rank}")
        if self.alpha <= 0:
            raise ValueError(f"LoRA alpha must be positive: {self.alpha}")
        if not 0.0 <= self.dropout < 1.0:
            raise ValueError(f"LoRA dropout out of range: {self.dropout}")
        if self.bias not in {"none", "all", "lora_only"}:
            raise ValueError(f"unknown bias mode: {self.bias}")
        if not self.target_modules:
            raise ValueError("LoRA requires at least one target module")

    @property
    def effective_scale(self) -> float:
        """Scaling actually applied to the adapter output."""
        if self.use_rslora_scaling:
            return self.alpha / (self.rank**0.5)
        return self.alpha / self.rank


@dataclass(frozen=True)
class QLoRAConfig:
    """QLoRA: LoRA on top of a quantized frozen base model.

    The base weights are quantized (default 4-bit NF4) with paged optimizers
    and double quantization; only adapters are trained.
    """

    lora: LoRAConfig
    compute_dtype: str = "bfloat16"
    quantization_bits: int = 4
    quantization_type: str = "nf4"
    use_double_quantization: bool = True
    use_paged_optimizers: bool = True

    def __post_init__(self) -> None:
        if self.quantization_bits not in {4, 8}:
            raise ValueError(f"QLoRA supports 4 or 8 bits: {self.quantization_bits}")
        if self.quantization_type not in {"nf4", "fp4", "int8"}:
            raise ValueError(f"unknown quantization type: {self.quantization_type}")
        if self.quantization_bits == 8 and self.quantization_type != "int8":
            raise ValueError("8-bit quantization requires quantization_type=int8")
        if self.compute_dtype not in {"bfloat16", "float16", "float32"}:
            raise ValueError(f"unknown compute dtype: {self.compute_dtype}")


def adapter_parameter_estimate(
    lora: LoRAConfig,
    *,
    base_model_parameters: float,
    target_module_fraction: float = 0.25,
) -> float:
    """Estimate trainable adapter parameters.

    A heuristic recorded for capacity planning: attention/MLP projections
    covered by the default target modules make up roughly a quarter of
    decoder parameters, and each adapted weight matrix of size (d x d) gains
    two low-rank matrices (d x r) + (r x d) => 2*d*r vs d*d parameters,
    i.e. a fraction of about 2*r/d of the affected weights. With typical
    decoder hidden sizes around 4096, this yields ~r/2048 of the affected
    weight mass: rank 16 over a quarter of an 8B model is roughly 62M
    trainable parameters, which matches practical LoRA/QLoRA magnitudes.
    """
    if not 0 < target_module_fraction <= 1:
        raise ValueError("target_module_fraction must be in (0, 1]")
    effective_weights = base_model_parameters * target_module_fraction
    return effective_weights * (2 * lora.rank / 2048.0)
