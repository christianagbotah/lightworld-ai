"""DIRECTIVE 009 corrections: near-duplicate revisions, hash-bound
approvals and worker-level resource hardening.

Regression coverage for the three engineering corrections ordered after
PR #17 was integrated:

* **Near-duplicate revisions** - a small factual change (a revised tax
  rate) inside otherwise highly similar text MUST be ingested as a
  replacement snapshot; the near-duplicate signal is provenance
  reporting, never a discard gate.
* **Hash-bound content approvals** - reviews bind to the immutable
  content hash + version; a stale or unbound review never serves.
* **Worker hardening** - hung steps fail closed (max_step_seconds +
  process force-exit), the scheduler force-terminates workloads
  exceeding authorized wall-clock budgets with a durable marker, logs
  drain to files (never pipes) and worker directories stay isolated
  across scheduler restarts.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from tests.test_knowledge_engine_d009 import _make_source

from lightworld_ai.knowledge.engine import (
    content_serving_allowed,
    review_content_version,
)
from lightworld_ai.knowledge.ingestion import ingest_document
from lightworld_ai.knowledge.retrieval import HashingEmbedder
from lightworld_ai.models import (
    KnowledgeContentReviewModel,
    SourceChunkModel,
    SourceModel,
)


def _approve(session, source: SourceModel) -> None:  # type: ignore[no-untyped-def]
    source.status = "approved"
    source.approved_uses = ["retrieval"]


class TestNearDuplicateRevision:
    async def test_revised_tax_rate_ingested_despite_similarity(self, app) -> None:  # type: ignore[no-untyped-def]
        """A small factual change in near-identical text is a REVISION.

        The revision chunk is a near-duplicate of the old chunk
        (Jaccard similarity far above the 0.8 threshold); the old gate
        quarantined it as "fully duplicated" and silently DISCARDED the
        revised tax rate. The corrected gate compares the ordered chunk
        sequence: any genuine change is accepted.
        """
        factory = app.state.session_factory
        embedder = HashingEmbedder()
        async with factory() as session:
            source = await _make_source(session, "src-tax-revision")
            _approve(session, source)
            await session.flush()

            first = (
                "The standard rate of corporate income tax for the "
                "qualifying company is twenty five percent of chargeable "
                "income for the year of assessment."
            )
            second = (
                "Registered farmers are entitled to a concessional rate "
                "of one percent on chargeable income derived from "
                "farming activities in the fiscal period."
            )
            result_one = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=f"{first}\n\n{second}",
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            assert not result_one.quarantined
            await session.commit()
            rows = (
                (
                    await session.execute(
                        select(SourceChunkModel)
                        .where(SourceChunkModel.source_id == source.source_id)
                        .order_by(SourceChunkModel.ordinal)
                    )
                )
                .scalars()
                .all()
            )
            assert [row.content for row in rows] == [first, second]
            unchanged_row_id = rows[1].id
            unchanged_embedding = list(rows[1].embedding or [])

            # The revision: the SAME document with ONE number changed.
            revised_first = first.replace("twenty five", "thirty")
            result_two = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=f"{revised_first}\n\n{second}",
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            assert not result_two.quarantined, (
                "a revised tax rate must never be discarded merely "
                "because the surrounding text is highly similar"
            )
            await session.flush()
            rows = (
                (
                    await session.execute(
                        select(SourceChunkModel)
                        .where(SourceChunkModel.source_id == source.source_id)
                        .order_by(SourceChunkModel.ordinal)
                    )
                )
                .scalars()
                .all()
            )
            assert [row.content for row in rows] == [revised_first, second]
            # The unchanged passage keeps its row identity and embedding.
            assert rows[1].id == unchanged_row_id
            assert list(rows[1].embedding or []) == unchanged_embedding
            # The revised chunk replaced the old text.
            assert first not in {row.content for row in rows}

    async def test_identical_chunk_sequence_still_quarantined(self, app) -> None:  # type: ignore[no-untyped-def]
        """Legacy all-duplicate quarantine is RETAINED: byte-identical
        chunk sequences (e.g. whitespace-only raw changes) are not
        re-indexed and bump nothing."""
        factory = app.state.session_factory
        embedder = HashingEmbedder()
        async with factory() as session:
            source = await _make_source(session, "src-formatting-only")
            _approve(session, source)
            await session.flush()
            body = (
                "The regional coordinator published the cocoa quota.\n\n"
                "The quota covers the northern production belt."
            )
            first = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=body,
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            assert not first.quarantined
            await session.commit()
            # Whitespace differs in raw form; parsed chunks identical.
            respaced = body.replace("\n\n", "\n\n\n")
            second = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=respaced,
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            assert second.quarantined is True
            assert second.quarantine_reasons == [
                "every chunk duplicates existing content for this source"
            ]


class TestHashBoundApprovals:
    async def test_revision_requires_fresh_review_before_serving(self, app) -> None:  # type: ignore[no-untyped-def]
        """Content changed -> the previous approval no longer serves.

        The review was recorded for (version, hash) of the OLD
        snapshot; after the revision ingests, serving is closed until a
        NEW review binds to the NEW version + hash (fail-closed).
        """
        factory = app.state.session_factory
        embedder = HashingEmbedder()
        async with factory() as session:
            source = await _make_source(session, "src-hash-binding")
            _approve(session, source)
            await session.flush()
            original = "The levy on imported printing ink is five percent of customs value."
            revised = original.replace("five", "seven")
            await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=original,
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            await session.commit()
            old_version = source.content_version
            old_hash = source.ingested_sha256
            await review_content_version(
                session,
                source=source,
                content_version=old_version,
                reviewer="content-reviewer@lightworld.local",
                decision="approved",
            )
            await session.commit()
            assert await content_serving_allowed(session, source) is True

            # Ingest the REVISED snapshot (a near-duplicate revision).
            await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=revised,
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            await session.commit()
            assert source.content_version != old_version
            assert source.ingested_sha256 != old_hash
            # Stale approval does not serve the revised content.
            assert await content_serving_allowed(session, source) is False

            # A fresh review bound to the NEW version + hash serves.
            await review_content_version(
                session,
                source=source,
                content_version=source.content_version,
                reviewer="content-reviewer@lightworld.local",
                decision="approved",
            )
            await session.commit()
            assert await content_serving_allowed(session, source) is True

    async def test_stale_hash_review_never_serves(self, app) -> None:  # type: ignore[no-untyped-def]
        """A review row whose content hash mismatches the source's
        current ingested hash is not a valid approval - even when the
        version strings match (e.g. a legacy unbound row)."""
        factory = app.state.session_factory
        embedder = HashingEmbedder()
        async with factory() as session:
            source = await _make_source(session, "src-stale-hash")
            _approve(session, source)
            await session.flush()
            await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw="Port handling charges apply to containerized cargo arriving at Tema.",
                embedder=embedder,
                operator="reviewer@lightworld.local",
            )
            await session.commit()
            # Forge a legacy/unbound approval: right version, WRONG hash.
            session.add(
                KnowledgeContentReviewModel(
                    source_id=source.source_id,
                    content_version=source.content_version,
                    content_sha256="0" * 64,  # never the real content hash
                    decision="approved",
                    reviewer="legacy@lightworld.local",
                )
            )
            await session.commit()
            assert await content_serving_allowed(session, source) is False

    async def test_review_of_non_current_version_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        """Reviews bind to the source's CURRENT version: reviewing a
        hypothetical other version is refused (fail-closed)."""
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-version-bind")
            _approve(session, source)
            await session.flush()
            with pytest.raises(Exception, match="CURRENT content version"):
                await review_content_version(
                    session,
                    source=source,
                    content_version="v999",
                    reviewer="content-reviewer@lightworld.local",
                    decision="approved",
                )


class TestWorkerHardening:
    def test_hung_step_fails_closed_with_force_exit(self, tmp_path: Path) -> None:
        """max_step_seconds bounds EVERY step: a step that does not
        return within it fails the job closed (persisted state) and
        flags force_exit so the worker process dies despite the stuck
        thread."""
        from lightworld_ai.research.training.execution import build_executor

        executor = build_executor(
            backend_kind="deterministic-reference",
            workdir=tmp_path,
            step_delay=30.0,  # each "step" hangs for 30s
            checkpoint_interval=5,
        )
        manifest: dict[str, object] = {
            "job_name": "hung:m:d",
            "base_model_id": "m",
            "base_model_version": "v1",
            "base_model_artifact_sha256": "a" * 64,
            "dataset_id": "d",
            "dataset_version": "v1",
            "dataset_artifact_sha256": "b" * 64,
            "adapter_name": "adapter-hung",
            "learning_rate": 2e-4,
            "batch_size": 4,
            "max_steps": 4,
            "resource_limits": {
                "max_gpu_hours": 1.0,
                "max_memory_gb": 16,
                "max_steps": 4,
                "max_step_seconds": 0.25,
            },
            "authorization": {
                "authorized_by": "operator@lightworld.local",
                "scope": "adapter-training:m:d",
            },
            "extra_config": {"seed": 7, "lora_rank": 16},
        }
        import asyncio

        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            requested_by="operator@lightworld.local",
        )
        result = asyncio.run(executor.run(job.job_id))
        assert result.status == "failed"
        assert result.force_exit is True
        assert "hung step" in result.failure_reason
        assert "max_step_seconds" in result.failure_reason
        # The failed state was persisted BEFORE the timeout surfaced.
        state = json.loads(
            (tmp_path / "jobs" / job.job_id / "state.json").read_text(
                encoding="utf-8"
            )
        )
        assert state["job"]["status"] == "failed"
        assert state["job"]["force_exit"] is True

    def test_scheduler_force_terminates_budget_exceeding_worker(
        self, tmp_path: Path
    ) -> None:
        """A workload exceeding its authorized wall-clock budget is
        force-terminated by the SCHEDULER (SIGKILL) with a durable,
        self-describing marker - a hung step cannot bypass the bound."""
        from lightworld_ai.research.training.workers import (
            BUDGET_EXCEEDED_MARKER,
            WorkerScheduler,
        )

        def _manifest() -> dict[str, object]:
            return {
                "job_name": "budget:m:d",
                "base_model_id": "m",
                "base_model_version": "v1",
                "base_model_artifact_sha256": "a" * 64,
                "dataset_id": "d",
                "dataset_version": "v1",
                "dataset_artifact_sha256": "b" * 64,
                "adapter_name": "adapter-budget",
                "learning_rate": 2e-4,
                "batch_size": 4,
                "max_steps": 40,  # ~40 * 0.15s >> the 0.8s budget
                "resource_limits": {
                    "max_gpu_hours": 1.0,
                    "max_memory_gb": 16,
                    "max_steps": 40,
                },
                "authorization": {
                    "authorized_by": "operator@lightworld.local",
                    "scope": "adapter-training:m:d",
                },
                "extra_config": {"seed": 7, "lora_rank": 16},
            }

        # NO manifest wall budget: the SCHEDULER default bounds it.
        scheduler = WorkerScheduler(
            workdir=tmp_path / "pool",
            step_delay=0.15,
            default_wall_budget=0.8,
        )
        manifest = _manifest()
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        scheduler.submit(
            manifest=manifest, manifest_sha256=sha,
            requested_by="operator@lightworld.local",
        )
        scheduler.run_to_completion(timeout=60)
        finished = scheduler.finished()
        assert len(finished) == 1
        handle = finished[0]
        # Forced termination is recorded on the handle AND durably.
        assert handle.forced_termination is not None
        assert "wall-clock budget exceeded" in handle.forced_termination
        marker_path = handle.worker_dir / BUDGET_EXCEEDED_MARKER
        assert marker_path.is_file()
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        assert marker["ticket"] == 1
        assert marker["budget_seconds"] == 0.8
        assert marker["elapsed_seconds"] >= 0.8
        # SIGKILL: the process died from the signal (negative returncode).
        assert handle.exit_code is not None and handle.exit_code < 0

    def test_worker_logs_drain_to_file_not_pipes(self, tmp_path: Path) -> None:
        """Worker stdout/stderr stream into a durable log FILE: no OS
        pipe exists to fill, so a chatty worker can never wedge."""
        from lightworld_ai.research.training.workers import WorkerScheduler

        manifest: dict[str, object] = {
            "job_name": "logs:m:d",
            "base_model_id": "m",
            "base_model_version": "v1",
            "base_model_artifact_sha256": "a" * 64,
            "dataset_id": "d",
            "dataset_version": "v1",
            "dataset_artifact_sha256": "b" * 64,
            "adapter_name": "adapter-logs",
            "learning_rate": 2e-4,
            "batch_size": 4,
            "max_steps": 2,
            "resource_limits": {"max_gpu_hours": 1.0, "max_memory_gb": 16, "max_steps": 2},
            "authorization": {
                "authorized_by": "operator@lightworld.local",
                "scope": "adapter-training:m:d",
            },
            "extra_config": {"seed": 7, "lora_rank": 16},
        }
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        scheduler = WorkerScheduler(workdir=tmp_path / "pool")
        scheduler.submit(
            manifest=manifest, manifest_sha256=sha,
            requested_by="operator@lightworld.local",
        )
        scheduler.run_to_completion(timeout=60)
        handle = scheduler.finished()[0]
        assert handle.exit_code == 0
        # No pipe handles were ever created for this worker.
        assert handle.process.stdout is None
        assert handle.process.stderr is None
        # The durable log file exists in the worker's own directory.
        assert handle.log_path is not None and handle.log_path.is_file()
        # The log file handle is closed after the worker was reaped.
        assert handle.log_file is None

    def test_worker_dirs_isolated_across_scheduler_restarts(
        self, tmp_path: Path
    ) -> None:
        """A RESTARTED scheduler over the same workdir never reuses or
        overwrites another incarnation's worker directory."""
        from lightworld_ai.research.training.workers import WorkerScheduler

        def _manifest() -> dict[str, object]:
            return {
                "job_name": "iso:m:d",
                "base_model_id": "m",
                "base_model_version": "v1",
                "base_model_artifact_sha256": "a" * 64,
                "dataset_id": "d",
                "dataset_version": "v1",
                "dataset_artifact_sha256": "b" * 64,
                "adapter_name": "adapter-iso",
                "learning_rate": 2e-4,
                "batch_size": 4,
                "max_steps": 2,
                "resource_limits": {"max_gpu_hours": 1.0, "max_memory_gb": 16, "max_steps": 2},
                "authorization": {
                    "authorized_by": "operator@lightworld.local",
                    "scope": "adapter-training:m:d",
                },
                "extra_config": {"seed": 7, "lora_rank": 16},
            }

        pool = tmp_path / "pool"
        first = WorkerScheduler(workdir=pool)
        manifest = _manifest()
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        first.submit(manifest=manifest, manifest_sha256=sha, requested_by="o@l.local")
        first.step()
        original_handle = first._active[0]
        original_spec = (original_handle.worker_dir / "spec.json").read_text(
            encoding="utf-8"
        )

        # A RESTARTED scheduler (new instance, same workdir) spawns its
        # own job into a FRESH directory - never the same name.
        second = WorkerScheduler(workdir=pool)
        second.submit(manifest=manifest, manifest_sha256=sha, requested_by="o@l.local")
        second.step()
        restarted_handle = second._active[0]
        assert restarted_handle.worker_dir != original_handle.worker_dir
        assert restarted_handle.worker_dir.parent == original_handle.worker_dir.parent
        # The first worker's spec was NOT overwritten.
        assert (
            original_handle.worker_dir / "spec.json"
        ).read_text(encoding="utf-8") == original_spec

        first.run_to_completion(timeout=60)
        second.run_to_completion(timeout=60)
        assert first.finished()[0].exit_code == 0
        assert second.finished()[0].exit_code == 0
