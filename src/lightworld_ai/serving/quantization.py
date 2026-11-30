"""Genuinely executable CPU quantization for verified local artifacts.

DIRECTIVE 010 Task 1 (research requirement): "Research and implement
commercially suitable quantized inference options without activating paid
infrastructure."

This module implements the ONE option that is both commercially suitable
for our Apache-2.0/ MIT-only weight policy and executable on the CPU-only
hosts we actually run today: PyTorch built-in dynamic int8 weight-only
quantization (``torch.ao.quantization.quantize_dynamic``). It is:

* **License-clean** - part of torch itself (BSD-3-style license), no new
  dependency, no cloud service, no paid tier.
* **CPU-executable** - int8 dynamic quantization is a CPU inference
  optimization by design; it needs no GPU and no CUDA runtime.
* **Honest** - quantization CHANGES a model's numerics. Nothing here
  claims the quantized model equals the original; the measurement harness
  reports parameter-byte savings, wall-clock generation latency and
  whether outputs differ, per prompt. Where accuracy matters, the
  quantized candidate must pass the same evaluation gates as any other
  model candidate (LumiBench-GH + held-out) before it is served.

Options we deliberately DO NOT implement and why (see
docs/QUANTIZATION_RESEARCH.md for the full trade-off table):

* bitsandbytes int8/int4 - CUDA-only at runtime; we have no GPUs.
* GGUF / llama.cpp quantizations - a different serving stack; adopting it
  would bypass our identity-bound serving runtime; recorded as a future
  option behind the same attestation contract, not activated.
* ONNX Runtime int8 - viable, but adds a second runtime + export step;
  recorded as future work, not activated.

Everything here fails closed when torch is absent: the functions raise
``QuantizationUnavailable`` so callers cannot mistake "not measured" for
"measured equal".
"""
from __future__ import annotations

import io
import math
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

QUANTIZATION_METHOD = "torch.ao.quantization.quantize_dynamic(int8)"


class QuantizationUnavailable(RuntimeError):
    """Quantization was requested but the runtime cannot perform it."""


def _require_torch() -> Any:
    try:
        import torch
    except Exception as exc:  # pragma: no cover - exercised only without torch
        raise QuantizationUnavailable(
            "dynamic int8 quantization requires torch; refusing to fake a result"
        ) from exc
    return torch


@dataclass
class GenerationSample:
    """One measured generation on one prompt."""

    prompt: str
    output_text: str
    new_tokens: int
    seconds: float

    def to_dict(self) -> dict[str, object]:
        return {
            "prompt": self.prompt,
            "output_text": self.output_text,
            "new_tokens": self.new_tokens,
            "seconds": round(self.seconds, 4),
        }


@dataclass
class QuantizationMeasurement:
    """Honest before/after measurement of one quantization pass."""

    method: str = QUANTIZATION_METHOD
    dtype_original: str = ""
    parameter_bytes_original: int = 0
    parameter_bytes_quantized: int = 0
    samples_original: list[GenerationSample] = field(default_factory=list)
    samples_quantized: list[GenerationSample] = field(default_factory=list)
    outputs_identical: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def byte_reduction_ratio(self) -> float:
        if self.parameter_bytes_original <= 0:
            return 0.0
        return 1.0 - (self.parameter_bytes_quantized / self.parameter_bytes_original)

    @property
    def mean_latency_original_seconds(self) -> float:
        return _mean([s.seconds for s in self.samples_original])

    @property
    def mean_latency_quantized_seconds(self) -> float:
        return _mean([s.seconds for s in self.samples_quantized])

    def to_dict(self) -> dict[str, object]:
        return {
            "method": self.method,
            "dtype_original": self.dtype_original,
            "parameter_bytes_original": self.parameter_bytes_original,
            "parameter_bytes_quantized": self.parameter_bytes_quantized,
            "byte_reduction_ratio": round(self.byte_reduction_ratio, 4),
            "mean_latency_original_seconds": round(
                self.mean_latency_original_seconds, 4
            ),
            "mean_latency_quantized_seconds": round(
                self.mean_latency_quantized_seconds, 4
            ),
            "outputs_identical": self.outputs_identical,
            "notes": list(self.notes),
            "samples_original": [s.to_dict() for s in self.samples_original],
            "samples_quantized": [s.to_dict() for s in self.samples_quantized],
        }


def _mean(values: Iterable[float]) -> float:
    values = [v for v in values if math.isfinite(v)]
    if not values:
        return 0.0
    return sum(values) / len(values)


def parameter_storage_bytes(model: Any) -> int:
    """Total storage bytes of the model's parameters (dtype-aware).

    Counts actual on-disk-equivalent bytes: ``numel * element_size`` per
    parameter tensor. For quantized models the packed int8 parameters
    therefore count ONE byte per element, which is exactly the storage
    claim we want to verify.
    """
    torch = _require_torch()
    try:
        packed_modules: tuple[type, ...] = (torch.ao.nn.quantized.dynamic.Linear,)  # type: ignore[attr-defined]
    except AttributeError:  # pragma: no cover - old torch without dynamic qt
        packed_modules = ()
    total = 0
    seen: set[int] = set()
    for parameter in model.parameters():  # type: ignore[attr-defined]
        total += parameter.numel() * parameter.element_size()
        seen.add(parameter.data_ptr())
    for module in model.modules():  # type: ignore[attr-defined]
        if isinstance(module, packed_modules) and hasattr(module, "_weight_bias"):
            weight, bias = module._weight_bias()
            if weight is not None and id(weight) not in seen:
                total += weight.numel() * weight.element_size()
            if bias is not None and torch.is_tensor(bias) and id(bias) not in seen:
                total += bias.numel() * bias.element_size()
    return int(total)


def dynamic_int8_quantize(model: Any) -> Any:
    """Return a dynamically int8-quantized copy of ``model`` (CPU).

    Quantizes ``nn.Linear`` modules to int8 weight-only dynamic. The
    ORIGINAL model object is not mutated; the returned object is a new
    module tree sharing nothing with the caller's weights storage.
    """
    torch = _require_torch()
    quantize = torch.ao.quantization.quantize_dynamic
    return quantize(model, {torch.nn.Linear}, dtype=torch.qint8)


def generate_samples(
    model: Any,
    tokenizer: Any,
    prompts: Iterable[str],
    *,
    max_new_tokens: int = 24,
    device: str = "cpu",
) -> list[GenerationSample]:
    """Generate deterministically (greedy) for each prompt and time it.

    Greedy decoding only (``do_sample=False``): measurements must be
    reproducible, not creative.
    """
    torch = _require_torch()
    samples: list[GenerationSample] = []
    for prompt in prompts:
        inputs = tokenizer(prompt, return_tensors="pt").to(device)
        start = time.perf_counter()
        with torch.no_grad():
            output_ids = model.generate(
                **inputs,
                max_new_tokens=int(max_new_tokens),
                do_sample=False,
            )
        seconds = time.perf_counter() - start
        new_ids = output_ids[0][inputs["input_ids"].shape[1] :]
        text = tokenizer.decode(new_ids, skip_special_tokens=True)
        samples.append(
            GenerationSample(
                prompt=prompt,
                output_text=text,
                new_tokens=int(new_ids.shape[0]),
                seconds=seconds,
            )
        )
    return samples


def measure_dynamic_int8(
    model: Any,
    tokenizer: Any,
    prompts: Iterable[str],
    *,
    max_new_tokens: int = 24,
    device: str = "cpu",
    dtype_label: str = "",
) -> QuantizationMeasurement:
    """Quantize ``model`` dynamically to int8 and measure before/after.

    The caller passes a model ALREADY ON ``device`` in its original
    dtype. The measurement reports storage bytes and greedy-generation
    latency for the original and the int8 copy, and states plainly
    whether outputs changed.
    """
    prompts = [str(p) for p in prompts]
    if not prompts:
        raise ValueError("measure_dynamic_int8 requires at least one prompt")

    _require_torch()  # fail closed when torch is absent
    measurement = QuantizationMeasurement()

    original_dtype = str(next(model.parameters()).dtype)  # type: ignore[attr-defined]
    measurement.dtype_original = dtype_label or original_dtype
    measurement.parameter_bytes_original = parameter_storage_bytes(model)

    measurement.samples_original = generate_samples(
        model, tokenizer, prompts, max_new_tokens=max_new_tokens, device=device
    )

    quantized = dynamic_int8_quantize(model)
    measurement.parameter_bytes_quantized = parameter_storage_bytes(quantized)

    measurement.samples_quantized = generate_samples(
        quantized,
        tokenizer,
        prompts,
        max_new_tokens=max_new_tokens,
        device=device,
    )

    measurement.outputs_identical = all(
        a.output_text == b.output_text
        for a, b in zip(
            measurement.samples_original, measurement.samples_quantized, strict=True
        )
    )
    if not measurement.outputs_identical:
        measurement.notes.append(
            "int8 outputs differ from the original dtype on at least one prompt; "
            "the quantized candidate must pass the same evaluation gates as any "
            "other model candidate before it is served"
        )
    if measurement.parameter_bytes_quantized >= measurement.parameter_bytes_original:
        measurement.notes.append(
            "quantized storage is NOT smaller for this artifact: architectures "
            "with weight-tied heads or few nn.Linear modules (e.g. GPT2 uses "
            "Conv1D blocks that dynamic int8 does not cover) gain no storage "
            "reduction - the honest numbers are recorded, not rounded into a win"
        )
    measurement.notes.append(
        f"method {QUANTIZATION_METHOD}; CPU-only; no paid infrastructure"
    )
    del quantized
    return measurement


def serialized_state_size_bytes(model: Any) -> int:
    """Serialized safetensors-equivalent size of the model state dict.

    Uses ``torch.save`` into an in-memory buffer (measured, not guessed).
    """
    torch = _require_torch()
    buffer = io.BytesIO()
    torch.save(model.state_dict(), buffer)  # type: ignore[attr-defined]
    return int(buffer.tell())
