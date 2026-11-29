"""Reproducible training-plan CLI (P1-C).

Validates a plan manifest, prints the deterministic manifest hash, the GPU
memory ESTIMATE and a model card draft. Nothing is executed: this CLI never
starts training, contacts a GPU service or claims a run occurred.

Usage:
    python -m lightworld_ai.research.training.plan_cli --plan plan.json
    python -m lightworld_ai.research.training.plan_cli --demo
"""
from __future__ import annotations

import argparse
import json
import sys

from lightworld_ai.research.training.adapters import LoRAConfig, QLoRAConfig
from lightworld_ai.research.training.model_card import ModelCard
from lightworld_ai.research.training.plans import Hyperparameters, TrainingPlan
from lightworld_ai.research.training.tokenization import TokenizerConfig

_DEMO_ARTIFACT = "9f" * 32


def _demo_plan() -> TrainingPlan:
    return TrainingPlan(
        plan_id="demo-plan-001",
        base_model_id="open-8b-candidate",
        base_model_artifact_sha256=_DEMO_ARTIFACT,
        base_model_parameters=8.0e9,
        base_model_license="apache-2.0",
        dataset_id="ds-demo",
        dataset_version="v1",
        dataset_artifact_sha256=_DEMO_ARTIFACT,
        adapter=QLoRAConfig(lora=LoRAConfig(rank=16, alpha=32.0)),
        hyperparameters=Hyperparameters(),
        tokenizer=TokenizerConfig(
            tokenizer_id="demo-bpe",
            vocab_size=32000,
            max_sequence_length=4096,
        ),
        notes="CLI demo plan; nothing is executed",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a training plan manifest (nothing is executed)."
    )
    parser.add_argument("--plan", help="path to a JSON training plan manifest")
    parser.add_argument(
        "--demo", action="store_true", help="validate the built-in demo plan"
    )
    args = parser.parse_args(argv)

    if args.demo or not args.plan:
        plan = _demo_plan()
    else:
        with open(args.plan) as handle:
            data = json.load(handle)
        plan = TrainingPlan.from_dict(data)

    estimate = plan.memory_estimate()
    card = ModelCard(
        model_id=plan.base_model_id,
        model_name=plan.base_model_id,
        weights_source="open-weights-upstream",
        license_reference=plan.base_model_license,
        base_model=None,
        version="1",
        artifact_sha256=plan.base_model_artifact_sha256,
        training_plan_id=plan.plan_id,
    )

    print(json.dumps({
        "plan_id": plan.plan_id,
        "manifest_sha256": plan.manifest_hash(),
        "adapter": "qlora" if plan.is_qlora else "lora",
        "adapter_parameters_estimate": round(plan.adapter_parameter_count(), 0),
        "effective_batch_size": plan.hyperparameters.effective_batch_size,
        "memory_estimate_gib": estimate.as_dict(),
        "executed": False,
        "note": "validation only: no training was performed and no GPU was used",
    }, indent=2))
    print()
    print(card.render_markdown())
    return 0


if __name__ == "__main__":
    sys.exit(main())
