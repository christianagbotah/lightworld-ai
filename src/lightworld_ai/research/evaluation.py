"""P1-005: Ghana-specific AI evaluation harness (synthetic benchmark v1).

Cases are built from the labelled synthetic fixtures only, so the benchmark
measures pipeline behaviour (grounding, citation accuracy, abstention,
determinism), never factual knowledge of Ghana. The benchmark version is
pinned so results are comparable across runs.

DIRECTIVE 004-A research-integrity binding: every persisted run is bound to
the RUNTIME-ATTESTED identity of what actually executed (model identity,
immutable implementation/weights hash, tokenizer), the model record (id,
version, artifact hash), the dataset record (id, version, artifact hash),
the benchmark version AND the benchmark content hash, and the execution
configuration. A deterministic rule-engine run can never be attributed to
unrelated registered model weights: the binding verifier rejects identity
and hash mismatches fail-closed.

DIRECTIVE 004-C: grading applies the SAME evidence-validation engine as
serving (the citation guard): the grounded verdict comes from verbatim
evidence support, citations are validated against the approved retrieved
passages, and streamed deltas must concatenate to the terminal content.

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

from lightworld_ai.citation_guard import enforce as enforce_citation_guard
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
    RetrievedChunk,
)
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import DatasetModel, EvalRunModel, ExperimentModel, ModelRecordModel
from lightworld_ai.research.binding import (
    BindingError,
    benchmark_scope,
    canonical_cases,
    content_hash,
    verify_dataset_binding,
    verify_experiment_binding,
    verify_runtime_binding,
)

BENCHMARK_ID = "ghana-synthetic-v1"
BENCHMARK_VERSION = "1.0.0"
BENCHMARK_ORIGINS = {"synthetic"}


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
) -> tuple[DoneEvent, list[CitationEvent], list[RetrievedChunk], list[str]]:
    chunks, _candidates = await retriever.retrieve(session, case.question)
    deltas: list[str] = []
    citations: list[CitationEvent] = []
    done: DoneEvent | None = None
    async for event in provider.generate(question=case.question, context=chunks, history=[]):
        if isinstance(event, DeltaEvent):
            deltas.append(event.content)
        elif isinstance(event, CitationEvent):
            citations.append(event)
        elif isinstance(event, DoneEvent):
            done = event
    if done is None:
        raise RuntimeError(
            f"provider {provider.name} produced no terminal event for {case.case_id}"
        )
    return done, citations, chunks, deltas


def _grade(
    case: EvalCase,
    done: DoneEvent,
    citations: list[CitationEvent],
    chunks: list[RetrievedChunk],
    deltas: list[str],
) -> dict[str, object]:
    """Grade one case through the SAME evidence-validation engine as serving.

    The citation guard computes the grounded verdict from verbatim evidence
    support, validates every citation against the approved retrieved
    passages, enforces bounded output and the synthetic caution; the
    concatenated deltas must equal the terminal content.
    """
    answer = done.content
    report = enforce_citation_guard(
        answer=answer,
        provider_reported_grounded=done.grounded,
        citations=citations,
        retrieved=chunks,
    )
    consistent = "".join(deltas) == answer
    violations = list(report.violations)
    if not consistent:
        violations.append("streamed deltas do not match the terminal content")
    cited_sources = [c.source_id for c in report.citations]
    keywords_present = all(k.lower() in answer.lower() for k in case.expected_keywords)

    if case.expected_source_id is None:
        correct = (
            report.grounded is False
            and not report.citations
            and not violations
        )
        return {
            "case_id": case.case_id,
            "expected": "abstain",
            "grounded": report.grounded,
            "cited_sources": cited_sources,
            "correct": correct,
            "violations": violations[:10],
        }

    correct = (
        report.grounded is True
        and case.expected_source_id in cited_sources
        and keywords_present
        and not violations
    )
    return {
        "case_id": case.case_id,
        "expected": case.expected_source_id,
        "grounded": report.grounded,
        "cited_sources": cited_sources,
        "keywords_present": keywords_present,
        "correct": correct,
        "violations": violations[:10],
    }


async def run_evaluation(
    session: AsyncSession,
    provider: ChatProvider,
    retriever: HybridRetriever | None = None,
    experiment_id: str | None = None,
    *,
    model: ModelRecordModel,
    dataset: DatasetModel,
    execution_config: dict[str, object] | None = None,
) -> EvalRunModel:
    """Run the pinned synthetic benchmark twice and persist results.

    The second execution measures determinism (byte-identical answers).

    DIRECTIVE 004-A: before ANY case executes, the run is bound to the
    runtime-attested identity of the provider (identity + implementation
    hash + tokenizer), which must match the model record, and to the live
    dataset record; the experiment manifest (if given) must bind the same
    model and dataset (id + version). Benchmark content is hashed so the
    result is bound to the exact cases that produced it. Binding failures
    raise BindingError and NOTHING is executed or persisted.
    """
    retriever = retriever or HybridRetriever()
    attestation = provider.attestation()
    verify_runtime_binding(model, attestation)
    verify_dataset_binding(dataset, benchmark_scope_value=benchmark_scope(BENCHMARK_ORIGINS))
    if experiment_id is not None:
        experiment = await session.get(ExperimentModel, experiment_id)
        if experiment is None:
            raise BindingError("unknown_experiment", f"unknown experiment: {experiment_id}")
        verify_experiment_binding(experiment, model, dataset)

    bench_hash = content_hash(canonical_cases(BENCHMARK_CASES))
    execution_config = dict(execution_config or {})
    execution_config.update(
        {
            "benchmark_id": BENCHMARK_ID,
            "benchmark_scope": benchmark_scope(BENCHMARK_ORIGINS),
            "benchmark_content_sha256": bench_hash,
            "runtime_identity": attestation.identity,
            "runtime_implementation_sha256": attestation.implementation_sha256,
            "runtime_kind": attestation.kind,
            "runtime_version": attestation.version,
            "tokenizer": attestation.tokenizer,
            "provider": provider.name,
        }
    )

    results: list[dict[str, object]] = []
    deterministic_count = 0
    for case in BENCHMARK_CASES:
        first_done, first_citations, first_chunks, first_deltas = await _execute(
            provider, retriever, session, case
        )
        results.append(_grade(case, first_done, first_citations, first_chunks, first_deltas))

        second_done, _second_citations, _second_chunks, _second_deltas = await _execute(
            provider, retriever, session, case
        )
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
        model_id=model.model_id,
        model_version=model.version,
        model_artifact_sha256=model.artifact_sha256,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_sha256=dataset.artifact_sha256,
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
