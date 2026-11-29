"""Research foundation: dataset registry, evaluation harness, model registry,
experiment manifests and promotion gates."""
from lightworld_ai.research.datasets import (
    as_public,
    build_manifest,
    register_dataset,
    sha256_text,
    verify_integrity,
)
from lightworld_ai.research.evaluation import (
    BENCHMARK_CASES,
    BENCHMARK_ID,
    run_evaluation,
)
from lightworld_ai.research.registry import (
    DEFAULT_GATES,
    evaluate_gates,
    record_experiment,
    register_model,
    request_promotion,
)

__all__ = [
    "BENCHMARK_CASES",
    "BENCHMARK_ID",
    "DEFAULT_GATES",
    "as_public",
    "build_manifest",
    "evaluate_gates",
    "record_experiment",
    "register_dataset",
    "register_model",
    "request_promotion",
    "run_evaluation",
    "sha256_text",
    "verify_integrity",
]
