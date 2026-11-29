"""LumiBench-GH benchmark runner.

Executes benchmark items against a provider+retriever pair and persists the
run through the SAME bound EvalRunModel machinery as the P1-005 harness
(P1-A binding): the run records the exact model identifier, artifact hash and
version, dataset id/version/hash, benchmark version and execution
configuration, plus per-item results and per-domain metrics with synthetic
and verified items aggregated SEPARATELY.

DIRECTIVE 004-A: the run binds to the RUNTIME-ATTESTED identity of the
executing provider (identity + implementation hash + tokenizer) which must
match the model record; the dataset must be live; the benchmark content is
hashed; the run records its scope (synthetic-only / mixed / verified-only).

DIRECTIVE 004-C: every item is graded through the SAME evidence-validation
engine as serving (the citation guard), and the concatenated streamed
deltas must equal the terminal content.
"""
from __future__ import annotations

import uuid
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
from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel
from lightworld_ai.research.binding import (
    benchmark_scope,
    canonical_items,
    content_hash,
    verify_dataset_binding,
    verify_runtime_binding,
)
from lightworld_ai.research.lumibench.items import SYNTHETIC_ITEM_BANK
from lightworld_ai.research.lumibench.scoring import aggregate_results, score_item
from lightworld_ai.research.lumibench.spec import BenchmarkItem

LUMIBENCH_ID = "lumibench-gh"
LUMIBENCH_VERSION = "0.1.0"


async def _execute_item(
    provider: ChatProvider, retriever: HybridRetriever, session: AsyncSession, item: BenchmarkItem
) -> tuple[DoneEvent, list[CitationEvent], list[RetrievedChunk], list[str]]:
    chunks, _candidates = await retriever.retrieve(session, item.question)
    deltas: list[str] = []
    citations: list[CitationEvent] = []
    done: DoneEvent | None = None
    async for event in provider.generate(
        question=item.question, context=chunks, history=[]
    ):
        if isinstance(event, DeltaEvent):
            deltas.append(event.content)
        elif isinstance(event, CitationEvent):
            citations.append(event)
        elif isinstance(event, DoneEvent):
            done = event
    if done is None:
        raise RuntimeError(
            f"provider {provider.name} produced no terminal event for {item.item_id}"
        )
    return done, citations, chunks, deltas


async def run_benchmark(
    session: AsyncSession,
    provider: ChatProvider,
    retriever: HybridRetriever | None = None,
    *,
    model: ModelRecordModel,
    dataset: DatasetModel,
    items: list[BenchmarkItem] | None = None,
    execution_config: dict[str, object] | None = None,
) -> EvalRunModel:
    """Run LumiBench-GH over the given items and persist a bound run.

    Items default to the synthetic bank v1 (clearly labelled). Only ACTIVE
    items from the item registry should be passed in production use; the
    caller decides the active set (see routes + registry).

    DIRECTIVE 004-A: binding is verified BEFORE any item executes; binding
    failures raise BindingError and nothing runs or persists.
    """
    retriever = retriever or HybridRetriever()
    items = items if items is not None else list(SYNTHETIC_ITEM_BANK)
    attestation = provider.attestation()
    verify_runtime_binding(model, attestation)
    origins = {item.origin for item in items}
    scope = benchmark_scope(origins)
    verify_dataset_binding(dataset, benchmark_scope_value=scope)

    bench_hash = content_hash(canonical_items(items))
    execution_config = dict(execution_config or {})
    execution_config.update(
        {
            "benchmark_id": LUMIBENCH_ID,
            "benchmark_scope": scope,
            "benchmark_content_sha256": bench_hash,
            "item_count": len(items),
            "runtime_identity": attestation.identity,
            "runtime_implementation_sha256": attestation.implementation_sha256,
            "runtime_kind": attestation.kind,
            "runtime_version": attestation.version,
            "tokenizer": attestation.tokenizer,
            "provider": provider.name,
        }
    )

    results: list[dict[str, object]] = []
    for item in items:
        done, citations, chunks, deltas = await _execute_item(
            provider, retriever, session, item
        )
        # DIRECTIVE 004-C: same evidence-validation engine as serving.
        report = enforce_citation_guard(
            answer=done.content,
            provider_reported_grounded=done.grounded,
            citations=citations,
            retrieved=chunks,
        )
        consistent = "".join(deltas) == done.content
        result = score_item(
            item,
            answer=done.content,
            grounded=report.grounded,
            cited_sources=[c.source_id for c in report.citations],
        )
        if not consistent:
            result["correct"] = False
            result["violations"] = ["streamed deltas do not match the terminal content"]
        elif report.violations:
            result["correct"] = False
            result["violations"] = list(report.violations)[:10]
        results.append(result)

    metrics = aggregate_results(results)
    overall = cast(dict[str, float], metrics["overall"])
    cases_total = int(overall.get("cases", 0))
    cases_passed = int(overall.get("passed", 0))

    run = EvalRunModel(
        eval_run_id=f"eval-{uuid.uuid4()}",
        experiment_id=None,
        provider=provider.name,
        benchmark=LUMIBENCH_ID,
        benchmark_version=LUMIBENCH_VERSION,
        model_id=model.model_id,
        model_version=model.version,
        model_artifact_sha256=model.artifact_sha256,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_sha256=dataset.artifact_sha256,
        execution_config=execution_config,
        metrics=metrics,
        cases_total=cases_total,
        cases_passed=cases_passed,
        passed=cases_total > 0 and cases_passed == cases_total,
        case_results=results,  # type: ignore[arg-type]
    )
    session.add(run)
    await session.flush()
    return run
