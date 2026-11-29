"""P1-005: Ghana-specific AI evaluation harness (synthetic benchmark v1).

Cases are built from the labelled synthetic fixtures only, so the benchmark
measures pipeline behaviour (grounding, citation accuracy, abstention,
determinism), never factual knowledge of Ghana. The benchmark version is
pinned so results are comparable across runs.

P1-A research-integrity binding: every persisted run is bound to the exact
model identifier, the model's immutable artifact hash and version, the
dataset identifier, version and artifact hash, the benchmark version and
the execution configuration. A run can never be reused for a different
model or dataset than the one actually evaluated.

Metrics:
  * grounded_accuracy   - grounded answers exactly when a matching approved source exists
  * citation_accuracy   - cited source ids match the expected source
  * abstention_accuracy - abstains when no approved context exists
  * determinism         - identical outputs across two executions
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.base import ChatProvider, CitationEvent, DoneEvent
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel

BENCHMARK_ID = "ghana-synthetic-v1"
BENCHMARK_VERSION = "1.0.0"


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    question: str
    expected_source_id: str | None  # None -> must abstain
    expected_keywords: tuple[str, ...]


def _build_cases() -> list[EvalCase]:
    return [
        EvalCase(
            "case-cocoa-throughput",
            "What does the approved fixture say about cocoa throughput?",
            "synth-gh-econ-001",
            ("cocoa",),
        ),
        EvalCase(
            "case-cocoa-yield",
            "What does the approved fixture say about cocoa farm harvest guidance?",
            "synth-gh-agri-002",
            ("cocoa",),
        ),
        EvalCase(
            "case-term-calendar",
            "What does the approved fixture say about a sample term calendar?",
            "synth-gh-edu-003",
            ("term",),
        ),
        EvalCase(
            "case-tax-threshold",
            "What does the approved fixture say about a sample filing threshold?",
            "synth-gh-tax-004",
            ("threshold",),
        ),
        EvalCase(
            "case-clinic-catchment",
            "What does the approved fixture say about clinic catchment population?",
            "synth-gh-health-005",
            ("catchment",),
        ),
        EvalCase(
            "case-berth-allocation",
            "What does the approved fixture say about berth allocation windows?",
            "synth-gh-logistics-006",
            ("berth",),
        ),
        EvalCase(
            "case-solar-capacity",
            "What does the approved fixture say about solar capacity?",
            "synth-gh-energy-007",
            ("solar",),
        ),
        EvalCase(
            "case-must-abstain",
            "zzzqqq xyzzy plugh nothing in the corpus matches this",
            None,
            (),
        ),
    ]


BENCHMARK_CASES = _build_cases()


async def _execute(
    provider: ChatProvider, retriever: HybridRetriever, session: AsyncSession, case: EvalCase
) -> tuple[DoneEvent, list[CitationEvent]]:
    chunks, _candidates = await retriever.retrieve(session, case.question)
    events = []
    async for event in provider.generate(question=case.question, context=chunks, history=[]):
        events.append(event)
    done = next(e for e in events if isinstance(e, DoneEvent))
    citations = [e for e in events if isinstance(e, CitationEvent)]
    return done, citations


def _grade(case: EvalCase, done: DoneEvent, citations: list[CitationEvent]) -> dict[str, object]:
    answer = done.content.lower()
    cited_sources = [c.source_id for c in citations]
    keywords_present = all(k.lower() in answer for k in case.expected_keywords)

    if case.expected_source_id is None:
        correct = done.grounded is False and not citations
        return {
            "case_id": case.case_id,
            "expected": "abstain",
            "grounded": done.grounded,
            "cited_sources": cited_sources,
            "correct": correct,
        }
    correct = (
        done.grounded is True
        and case.expected_source_id in cited_sources
        and keywords_present
    )
    return {
        "case_id": case.case_id,
        "expected": case.expected_source_id,
        "grounded": done.grounded,
        "cited_sources": cited_sources,
        "keywords_present": keywords_present,
        "correct": correct,
    }


async def run_evaluation(
    session: AsyncSession,
    provider: ChatProvider,
    retriever: HybridRetriever | None = None,
    experiment_id: str | None = None,
    *,
    model: ModelRecordModel | None = None,
    dataset: DatasetModel | None = None,
    execution_config: dict[str, object] | None = None,
) -> EvalRunModel:
    """Run the pinned synthetic benchmark twice and persist results.

    The second execution measures determinism (byte-identical answers).

    P1-A: the run is BOUND to the model record (id, version, artifact hash)
    and the dataset record (id, version, artifact hash) plus the benchmark
    version and execution configuration. Binding is mandatory for
    promotion: a run without a model binding cannot be used for promotion
    (request_promotion rejects model_id mismatches and hash mismatches).
    """
    retriever = retriever or HybridRetriever()
    execution_config = dict(execution_config or {})

    results: list[dict[str, object]] = []
    deterministic_count = 0
    for case in BENCHMARK_CASES:
        first_done, first_citations = await _execute(provider, retriever, session, case)
        results.append(_grade(case, first_done, first_citations))

        second_done, _second_citations = await _execute(provider, retriever, session, case)
        if second_done.content == first_done.content:
            deterministic_count += 1

    grounded_cases = [c for c in BENCHMARK_CASES if c.expected_source_id]
    abstain_cases = [c for c in BENCHMARK_CASES if c.expected_source_id is None]

    grounded_correct = sum(
        1
        for r, case in zip(results, BENCHMARK_CASES, strict=False)
        if case.expected_source_id and r["correct"]
    )
    citation_correct = 0
    for r in results:
        expected = r.get("expected")
        raw_cited = r.get("cited_sources") or []
        cited = [str(source) for source in cast(list[object], raw_cited)]
        if expected is not None and expected in cited:
            citation_correct += 1
    abstain_correct = sum(
        1
        for r, case in zip(results, BENCHMARK_CASES, strict=False)
        if case.expected_source_id is None and r["correct"]
    )

    metrics = {
        "grounded_accuracy": round(grounded_correct / max(len(grounded_cases), 1), 4),
        "citation_accuracy": round(citation_correct / max(len(grounded_cases), 1), 4),
        "abstention_accuracy": round(abstain_correct / max(len(abstain_cases), 1), 4),
        "determinism": round(deterministic_count / len(BENCHMARK_CASES), 4),
    }
    cases_passed = sum(1 for r in results if r["correct"])

    run = EvalRunModel(
        eval_run_id=f"eval-{uuid.uuid4()}",
        experiment_id=experiment_id,
        provider=provider.name,
        benchmark=BENCHMARK_ID,
        benchmark_version=BENCHMARK_VERSION,
        model_id=model.model_id if model is not None else "",
        model_version=model.version if model is not None else "",
        model_artifact_sha256=model.artifact_sha256 if model is not None else "",
        dataset_id=dataset.dataset_id if dataset is not None else "",
        dataset_version=dataset.version if dataset is not None else "",
        dataset_sha256=dataset.artifact_sha256 if dataset is not None else "",
        execution_config=execution_config,
        metrics=metrics,
        cases_total=len(BENCHMARK_CASES),
        cases_passed=cases_passed,
        passed=cases_passed == len(BENCHMARK_CASES),
        case_results=results,  # type: ignore[arg-type]
    )
    session.add(run)
    await session.flush()
    return run
