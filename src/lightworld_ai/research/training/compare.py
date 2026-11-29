"""Evaluation comparison for candidate models (P1-C).

Compares bound evaluation runs. Comparisons are only meaningful between runs
bound to the SAME benchmark and (for paired comparison) the same dataset
hash; mismatched bindings are refused rather than silently compared.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RunComparison:
    left_run_id: str
    right_run_id: str
    benchmark: str
    benchmark_versions_match: bool
    dataset_hashes_match: bool
    metrics_delta: dict[str, float]


def compare_runs(left, right) -> RunComparison:  # type: ignore[no-untyped-def]
    """Compare two bound EvalRunModel rows.

    Refuses to compare runs of different benchmarks (ValueError) because the
    metrics are not commensurable.
    """
    if left.benchmark != right.benchmark:
        raise ValueError(
            f"cannot compare different benchmarks: {left.benchmark} vs {right.benchmark}"
        )
    delta: dict[str, float] = {}
    keys = sorted(set(left.metrics or {}) | set(right.metrics or {}))
    for key in keys:
        left_value = float((left.metrics or {}).get(key, 0.0))
        right_value = float((right.metrics or {}).get(key, 0.0))
        delta[key] = round(right_value - left_value, 4)
    return RunComparison(
        left_run_id=str(left.eval_run_id),
        right_run_id=str(right.eval_run_id),
        benchmark=str(left.benchmark),
        benchmark_versions_match=left.benchmark_version == right.benchmark_version,
        dataset_hashes_match=left.dataset_sha256 == right.dataset_sha256,
        metrics_delta=delta,
    )
