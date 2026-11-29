"""Model cards with mandatory honesty fields (P1-C).

A model card documents a model registry entry. The rendered card ALWAYS
states whether training has been executed; Lightworld has performed NO
training, and every card produced today renders exactly that fact. Cards also
record the full research-integrity binding (base model artifact hash,
dataset hashes, bound evaluation run ids) so a card can never drift from its
evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ModelCard:
    model_id: str
    model_name: str
    weights_source: str
    license_reference: str
    base_model: str | None
    version: str
    artifact_sha256: str
    training_plan_id: str | None = None
    trained: bool = False
    training_executed: bool = False
    training_dataset_ids: list[str] = field(default_factory=list)
    evaluation_run_ids: list[str] = field(default_factory=list)
    intended_use: str = (
        "Research and evaluation of grounded Ghanaian AI assistance."
    )
    limitations: list[str] = field(default_factory=lambda: [
        "Trained on no data: no training has been performed.",
        "Answers only from approved retrieved passages; abstains otherwise.",
        "Synthetic fixtures are clearly labelled and are not verified Ghanaian data.",
    ])
    out_of_scope_uses: list[str] = field(default_factory=lambda: [
        "Medical, legal or financial advice without a qualified human in the loop.",
        "Automated government or legal decision-making.",
    ])

    def render_markdown(self) -> str:
        trained_line = (
            "**Training executed: YES**" if self.training_executed
            else "**Training executed: NO - no training has been performed; "
            "this card describes a registered model/manifest only.**"
        )
        datasets = (
            ", ".join(self.training_dataset_ids) if self.training_dataset_ids
            else "none (no training has occurred)"
        )
        evaluations = (
            ", ".join(self.evaluation_run_ids) if self.evaluation_run_ids
            else "none recorded"
        )
        limitations = "\n".join(f"- {item}" for item in self.limitations)
        out_of_scope = "\n".join(f"- {item}" for item in self.out_of_scope_uses)
        return f"""# Model card: {self.model_name}

- Model ID: `{self.model_id}` (version {self.version})
- Weights source: {self.weights_source}
- Base model: {self.base_model or "n/a"}
- Artifact sha256: `{self.artifact_sha256 or "<not provided>"}`
- License: {self.license_reference}

{trained_line}

## Training data
{datasets}

## Training plan
{self.training_plan_id or "none (no training has occurred)"}

## Evaluation
Bound evaluation runs: {evaluations}

## Intended use
{self.intended_use}

## Limitations
{limitations}

## Out-of-scope uses
{out_of_scope}
"""


def card_from_registry_row(row) -> ModelCard:  # type: ignore[no-untyped-def]
    """Build a card from a ModelRecordModel registry row (never claims
    training: rows cannot carry training evidence in this system yet)."""
    return ModelCard(
        model_id=row.model_id,
        model_name=row.name,
        weights_source=row.weights_source,
        license_reference=row.license_reference,
        base_model=row.base_model,
        version=row.version,
        artifact_sha256=row.artifact_sha256,
    )
