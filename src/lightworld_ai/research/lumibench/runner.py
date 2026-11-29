"""LumiBench-GH benchmark runner.

Executes benchmark items against a provider+retriever pair and persists the
run through the SAME bound EvalRunModel machinery as the P1-005 harness
(P1-A binding): the run records the exact model identifier, artifact hash and
version, dataset id/version/hash, benchmark version and execution
configuration, plus per-item results and per-domain metrics with synthetic
and verified items aggregated SEPARATELY.
"""
from __future__ import annotations

import uuid
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DoneEvent,
)
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel
from lightworld_ai.research.lumibench.items import SYNTHETIC_ITEM_BANK
from lightworld_ai.research.lumibench.scoring import aggregate_results, score_item
from lightworld_ai.research.lumibench.spec import BenchmarkItem

LUMIBENCH_ID = "lumibench-gh"
LUMIBENCH_VERSION = "0.1.0"


async def _execute_item(
    provider: ChatProvider, retriever: HybridRetriever, session: AsyncSession, item: BenchmarkItem
) -> tuple[DoneEvent, list[CitationEvent]]:
    chunks, _candidates = await retriever.retrieve(session, item.question)
    events = []
    async for event in provider.generate(
        question=item.question, context=chunks, history=[]
    ):
        events.append(event)
    done = next(e for e in events if isinstance(e, DoneEvent))
    citations = [e for e in events if isinstance(e, CitationEvent)]
    return done, citations


async def run_benchmark(
    session: AsyncSession,
    provider: ChatProvider,
    retriever: HybridRetriever | None = None,
    *,
    model: ModelRecordModel | None = None,
    dataset: DatasetModel | None = None,
    items: list[BenchmarkItem] | None = None,
    execution_config: dict[str, object] | None = None,
) -> EvalRunModel:
    """Run LumiBench-GH over the given items and persist a bound run.

    Items default to the synthetic bank v1 (clearly labelled). Only ACTIVE
    items from the item registry should be passed in production use; the
    caller decides the active set (see routes + registry).
    """
    retriever = retriever or HybridRetriever()
    items = items if items is not None else list(SYNTHETIC_ITEM_BANK)
    execution_config = dict(execution_config or {})
    execution_config.setdefault("benchmark_id", LUMIBENCH_ID)
    execution_config.setdefault("item_count", len(items))
    execution_config.setdefault("provider", provider.name)

    results: list[dict[str, object]] = []
    for item in items:
        done, citations = await _execute_item(provider, retriever, session, item)
        results.append(
            score_item(
                item,
                answer=done.content,
                grounded=done.grounded,
                cited_sources=[c.source_id for c in citations],
            )
        )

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
        model_id=model.model_id if model is not None else "",
        model_version=model.version if model is not None else "",
        model_artifact_sha256=model.artifact_sha256 if model is not None else "",
        dataset_id=dataset.dataset_id if dataset is not None else "",
        dataset_version=dataset.version if dataset is not None else "",
        dataset_sha256=dataset.artifact_sha256 if dataset is not None else "",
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
