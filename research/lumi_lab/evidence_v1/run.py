"""LUMI-EVID-001: measured evaluation of the evidence-grounded reasoning layer.

DIRECTIVE 013 Task 2. Offline, deterministic, no LLM anywhere in the loop.

The runner seeds a fresh SQLite database per scenario (the repository's
clearly-labelled synthetic fixtures and/or equally-labelled evaluation-only
sources), queries the REAL permission-checked HybridRetriever pipeline, then
applies the evidence-grounded reasoning layer (answerability, passage
selection, multi-document synthesis) and mechanically compares the ACTUAL
outcome against the PREREGISTERED expectation in cases.json. Any mismatch
fails the run. An LLM's self-reported confidence is never used as proof of
anything here - every check is a direct comparison against seeded content.

Usage:
    python3 research/lumi_lab/evidence_v1/run.py <work-dir>

Outputs (inside the work directory):
    result.json      per-scenario actual vs expected with pass/fail verdict
    SHA256SUMS       digests of cases.json and result.json
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from lightworld_ai.db import init_dev_tables  # noqa: E402
from lightworld_ai.gateway.base import RetrievedChunk  # noqa: E402
from lightworld_ai.knowledge.evidence_reasoning import (  # noqa: E402
    decide_answerability,
    select_passages,
    synthesize_findings,
)
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures  # noqa: E402
from lightworld_ai.knowledge.retrieval import HashingEmbedder, HybridRetriever  # noqa: E402
from lightworld_ai.models import SourceChunkModel, SourceModel  # noqa: E402

REFRESHED_AT = datetime(2026, 12, 1, tzinfo=UTC)
SYNTHETIC_LICENSE = "synthetic-development-only"


def _eval_source(source_id: str, content: str) -> dict[str, object]:
    return {
        "source_id": source_id,
        "title": f"SYNTHETIC EVALUATION SOURCE (fictional): {source_id}",
        "publisher": "Lightworld evaluation fixture (not a real publisher)",
        "url": f"https://example.invalid/lightworld-eval/{source_id}",
        "license_reference": SYNTHETIC_LICENSE,
        "approved_uses": ["retrieval"],
        "synthetic": True,
        "status": "approved",
        "reviewer": "synthetic-evaluation-bootstrap",
        "content_version": "eval-v1",
        "refreshed_at": REFRESHED_AT,
        "chunks": [content],
    }


def load_cases() -> dict[str, object]:
    cases_path = Path(__file__).resolve().parent / "cases.json"
    return json.loads(cases_path.read_text(encoding="utf-8"))


async def _seed_and_retrieve(
    work: Path, case: dict[str, object]
) -> tuple[list[RetrievedChunk], int]:
    """Fresh DB per scenario; seed; run the real retrieval pipeline."""
    db_path = work / f"{case['id']}.db"
    if db_path.exists():
        db_path.unlink()
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_dev_tables(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    seed_spec = case["seed"]
    try:
        async with factory() as session:
            if seed_spec == "fixtures":
                await seed_synthetic_fixtures(session)
            else:
                cases = load_cases()
                embedder = HashingEmbedder()
                for source_id in seed_spec:  # type: ignore[union-attr]
                    content = str(
                        cases["evaluation_sources"][source_id]  # type: ignore[index]
                    )
                    spec = _eval_source(source_id, content)
                    session.add(
                        SourceModel(
                            source_id=spec["source_id"],  # type: ignore[arg-type]
                            title=spec["title"],  # type: ignore[arg-type]
                            publisher=spec["publisher"],  # type: ignore[arg-type]
                            url=spec["url"],  # type: ignore[arg-type]
                            license_reference=spec["license_reference"],  # type: ignore[arg-type]
                            approved_uses=spec["approved_uses"],  # type: ignore[arg-type]
                            synthetic=spec["synthetic"],  # type: ignore[arg-type]
                            status=spec["status"],  # type: ignore[arg-type]
                            reviewer=spec["reviewer"],  # type: ignore[arg-type]
                            content_version=spec["content_version"],  # type: ignore[arg-type]
                            refreshed_at=REFRESHED_AT,
                        )
                    )
                    await session.flush()
                    session.add(
                        SourceChunkModel(
                            source_id=source_id,
                            ordinal=0,
                            content=content,
                            embedding=embedder.embed(content),
                        )
                    )
                    await session.flush()
            await session.commit()

        async with factory() as session:
            retriever = HybridRetriever()
            chunks, candidate_count = await retriever.retrieve(
                session, str(case["question"])
            )
    finally:
        await engine.dispose()
    return chunks, candidate_count


def _check_expected(
    case: dict[str, object],
    chunks: list[RetrievedChunk],
    decision: object,
    selection: object,
    findings: list[object],
) -> list[str]:
    """Mechanically compare actual vs preregistered expected."""
    expected = case["expected"]  # type: ignore[index]
    violations: list[str] = []
    actual_answerable = decision.answerable  # type: ignore[attr-defined]
    want_answerable = expected["answerable"]  # type: ignore[index]
    if actual_answerable != want_answerable:
        violations.append(
            f"answerable: expected {want_answerable}, got {actual_answerable} "
            f"(refusal_reason={decision.refusal_reason!r})"  # type: ignore[attr-defined]
        )
    if expected.get("refusal_reason_nonempty") and not decision.refusal_reason:  # type: ignore[attr-defined]
        violations.append("refusal_reason: expected non-empty, got empty")
    min_conflicts = expected.get("min_conflicts")  # type: ignore[union-attr]
    if min_conflicts is not None and decision.conflicts_present < min_conflicts:  # type: ignore[attr-defined]
        violations.append(
            f"conflicts_present: expected >= {min_conflicts}, "
            f"got {decision.conflicts_present}"  # type: ignore[attr-defined]
        )
    want_superseded = expected.get("superseded_present")  # type: ignore[union-attr]
    if want_superseded is not None and decision.superseded_present != want_superseded:  # type: ignore[attr-defined]
        violations.append(
            f"superseded_present: expected {want_superseded}, "
            f"got {decision.superseded_present}"  # type: ignore[attr-defined]
        )
    missing_kind = expected.get("missing_kind")  # type: ignore[union-attr]
    if missing_kind is not None:
        kinds = [m.kind for m in decision.missing_information]  # type: ignore[attr-defined]
        if missing_kind not in kinds:
            violations.append(
                f"missing_information kinds: expected {missing_kind!r}, got {kinds!r}"
            )
    require_value = expected.get("require_value_in_selected")  # type: ignore[union-attr]
    if require_value is not None:
        selected_text = " ".join(c.content for c in selection.selected)  # type: ignore[attr-defined]
        if require_value not in selected_text:
            violations.append(
                f"required value {require_value!r} not present in selected "
                f"passages ({len(selection.selected)} selected)"  # type: ignore[attr-defined]
            )
    min_docs = expected.get("min_synthesis_documents")  # type: ignore[union-attr]
    if min_docs is not None:
        best = max(
            (len(f.documents) for f in findings), default=0
        )
        if best < min_docs:
            violations.append(
                f"synthesis documents: expected >= {min_docs}, got {best}"
            )
    return violations


async def run_all(work: Path) -> int:
    cases = load_cases()
    scenario_results: list[dict[str, object]] = []
    passed = 0
    for case in cases["scenarios"]:  # type: ignore[index]
        chunks, candidate_count = await _seed_and_retrieve(work, case)
        decision = decide_answerability(str(case["question"]), chunks)
        selection = select_passages(str(case["question"]), chunks)
        findings = synthesize_findings(chunks)
        violations = _check_expected(case, chunks, decision, selection, findings)
        ok = not violations
        passed += 1 if ok else 0
        scenario_results.append(
            {
                "id": case["id"],
                "seed": case["seed"],
                "question": case["question"],
                "retrieved_chunk_ids": [c.chunk_id for c in chunks],
                "retrieved_source_ids": sorted({c.source_id for c in chunks}),
                "candidate_count": candidate_count,
                "expected": case["expected"],
                "actual": decision.to_dict(),
                "selected": selection.to_dict(),
                "synthesis": [f.to_dict() for f in findings],
                "violations": violations,
                "verdict": "PASS" if ok else "FAIL",
            }
        )
        print(f"[{'PASS' if ok else 'FAIL'}] {case['id']}")
        for violation in violations:
            print(f"       - {violation}")

    total = len(cases["scenarios"])  # type: ignore[index]
    result = {
        "experiment": cases["experiment"],
        "directive": cases["directive"],
        "executed_at": datetime.now(tz=UTC).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "retriever": "HybridRetriever (top_k=4, min_score=0.10, rerank on)",
            "database": "sqlite+aiosqlite, fresh per scenario",
        },
        "summary": {
            "total_scenarios": total,
            "passed": passed,
            "failed": total - passed,
            "all_passed": passed == total,
        },
        "scenarios": scenario_results,
    }
    result_path = work / "result.json"
    result_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    cases_path = Path(__file__).resolve().parent / "cases.json"
    lines = []
    for path in (cases_path, result_path):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.name}")
    (work / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nSummary: {passed}/{total} scenarios passed")
    print(f"Result written to {result_path}")
    return 0 if passed == total else 1


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    work = Path(sys.argv[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    return asyncio.run(run_all(work))


if __name__ == "__main__":
    raise SystemExit(main())
