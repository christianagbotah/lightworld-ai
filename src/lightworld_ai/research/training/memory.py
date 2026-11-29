"""GPU memory estimation for training plans (P1-C).

Formula-based estimation for capacity planning. These are ESTIMATES for
deciding feasibility and hardware sizing; they are clearly labelled as
estimates and are never presented as measured usage. No GPU is activated
anywhere in this package.

Model (bytes per configuration, AdamW-family optimizers):

  weights            = params * bytes_per_param
  optimizer states   = full fine-tune with fp32 master copies:
                       params * (4 m + 4 v + optional 4 master) bytes
                       -> 8 bytes/param without master copy (bnb/8-bit:
                       2 x 1 byte states), 12 with
  gradients          = params * bytes_per_grad (fp16/bf16 => 2, fp32 => 4)
  activations        = empirical heuristic: ~ bytes_per_seq * sequences,
                       scaled by gradient checkpointing and precision
  cuda/context       = fixed platform overhead
"""
from __future__ import annotations

from dataclasses import dataclass

_BYTES_PER_PARAM = {
    "float32": 4,
    "bfloat16": 2,
    "float16": 2,
    "int4": 0.5,
    "nf4": 0.5,
    "int8": 1,
}

_CUDA_OVERHEAD_BYTES = 1_000_000_000  # ~1 GiB context/allocator overhead


@dataclass(frozen=True)
class MemoryEstimate:
    """Breakdown of an estimated GPU memory budget (bytes)."""

    weights: float
    optimizer_states: float
    gradients: float
    activations: float
    platform_overhead: float

    @property
    def total_bytes(self) -> float:
        return (
            self.weights
            + self.optimizer_states
            + self.gradients
            + self.activations
            + self.platform_overhead
        )

    @property
    def total_gib(self) -> float:
        return self.total_bytes / (1024**3)

    def as_dict(self) -> dict[str, float]:
        return {
            "weights": self.weights,
            "optimizer_states": self.optimizer_states,
            "gradients": self.gradients,
            "activations": self.activations,
            "platform_overhead": self.platform_overhead,
            "total_bytes": self.total_bytes,
            "total_gib": round(self.total_gib, 2),
        }


def estimate_full_finetune(
    *,
    parameters: float,
    weight_dtype: str = "bfloat16",
    optimizer: str = "adamw-fp32",
    gradient_dtype: str = "bfloat16",
) -> MemoryEstimate:
    if weight_dtype not in _BYTES_PER_PARAM:
        raise ValueError(f"unknown weight dtype: {weight_dtype}")
    weights = parameters * _BYTES_PER_PARAM[weight_dtype]
    states_per_param = {"adamw-fp32": 8, "adamw-8bit": 2, "adafactor": 4}[optimizer]
    optimizer_states = parameters * states_per_param
    gradients = parameters * _BYTES_PER_PARAM[gradient_dtype]
    activations = 0.0
    return MemoryEstimate(weights, optimizer_states, gradients, activations, _CUDA_OVERHEAD_BYTES)


def estimate_lora(
    *,
    base_parameters: float,
    adapter_parameters: float,
    base_weight_dtype: str = "bfloat16",
    compute_dtype: str = "bfloat16",
) -> MemoryEstimate:
    """LoRA: frozen base weights + trainable adapters (fp32 optimizer)."""
    if base_weight_dtype not in _BYTES_PER_PARAM:
        raise ValueError(f"unknown base dtype: {base_weight_dtype}")
    weights = base_parameters * _BYTES_PER_PARAM[base_weight_dtype]
    optimizer_states = adapter_parameters * 8
    gradients = adapter_parameters * _BYTES_PER_PARAM[compute_dtype]
    return MemoryEstimate(weights, optimizer_states, gradients, 0.0, _CUDA_OVERHEAD_BYTES)


def estimate_qlora(
    *,
    base_parameters: float,
    adapter_parameters: float,
    quantization_bits: int = 4,
    compute_dtype: str = "bfloat16",
) -> MemoryEstimate:
    """QLoRA: 4/8-bit frozen base + LoRA adapters in compute precision."""
    if quantization_bits not in {4, 8}:
        raise ValueError(f"quantization bits must be 4 or 8: {quantization_bits}")
    bytes_per_weight = quantization_bits / 8
    weights = base_parameters * bytes_per_weight
    optimizer_states = adapter_parameters * 8  # paged, counted in full
    gradients = adapter_parameters * _BYTES_PER_PARAM[compute_dtype]
    return MemoryEstimate(weights, optimizer_states, gradients, 0.0, _CUDA_OVERHEAD_BYTES)


def activation_estimate(
    *,
    sequence_length: int,
    hidden_size: int,
    layer_count: int,
    batch_size: int,
    compute_dtype: str = "bfloat16",
    gradient_checkpointing: bool = True,
) -> float:
    """Activation memory heuristic per forward pass.

    ~ (hidden * seq * layers * 34 bytes-equivalent) per token in fp16 without
    checkpointing; checkpointing trades compute for roughly a square-root
    reduction. The constant is an order-of-magnitude engineering heuristic,
    documented as such.
    """
    bytes_per_unit = _BYTES_PER_PARAM[compute_dtype]
    per_token = hidden_size * layer_count * 34 * bytes_per_unit / 2
    factor = 1.0 if not gradient_checkpointing else 0.30
    return per_token * sequence_length * batch_size * factor
