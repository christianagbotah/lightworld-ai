"""Quantization and inference export configuration (P1-C).

Pure configuration + manifest hashing: no model weights are loaded, quantized
or exported here. Export manifests pin the base artifact hash so a deployed
export can always be traced to the exact model version it was produced from.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

SUPPORTED_FORMATS = (
    "int8-dynamic",
    "int4-gguf-q4_k_m",
    "int4-nf4",
    "awq-int4",
    "gptq-int4",
)


@dataclass(frozen=True)
class QuantizationConfig:
    """Inference quantization configuration."""

    format: str = "int8-dynamic"
    kv_cache_dtype: str = "int8"
    compute_dtype: str = "bfloat16"
    calibration_dataset_id: str | None = None
    calibration_dataset_version: str | None = None

    def __post_init__(self) -> None:
        if self.format not in SUPPORTED_FORMATS:
            raise ValueError(
                f"unsupported quantization format: {self.format} "
                f"(supported: {', '.join(SUPPORTED_FORMATS)})"
            )
        if self.kv_cache_dtype not in {"int8", "fp8", "float16", "bfloat16"}:
            raise ValueError(f"unknown kv cache dtype: {self.kv_cache_dtype}")
        if self.compute_dtype not in {"bfloat16", "float16", "float32"}:
            raise ValueError(f"unknown compute dtype: {self.compute_dtype}")
        if self.format.startswith("awq") and not self.calibration_dataset_id:
            raise ValueError("AWQ requires a calibration dataset id")

    def bits_per_weight(self) -> float:
        if self.format == "int8-dynamic":
            return 8.0
        if self.format == "int8":
            return 8.0
        return 4.0

    def estimated_weights_gib(self, parameters: float) -> float:
        """Estimated size of the quantized weights (labelled estimate)."""
        bytes_ = parameters * self.bits_per_weight() / 8
        return round(bytes_ / (1024**3), 2)


@dataclass(frozen=True)
class ExportManifest:
    """Inference export manifest: traceable to the exact base artifact."""

    base_model_id: str
    base_model_artifact_sha256: str
    quantization: QuantizationConfig
    created_at: str
    notes: str = ""

    def __post_init__(self) -> None:
        if len(self.base_model_artifact_sha256) != 64:
            raise ValueError("base artifact hash must be a 64-char sha256")

    def manifest_hash(self) -> str:
        canonical = (
            f"{self.base_model_id}|{self.base_model_artifact_sha256}|"
            f"{self.quantization.format}|{self.quantization.kv_cache_dtype}"
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
