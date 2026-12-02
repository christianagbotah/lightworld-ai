"""LUMI-EVID-002: frozen evaluation suite for the corrected evidence pipeline.

DIRECTIVE 013 correction 10. Offline, deterministic, no LLM anywhere in
the verification loop. The suite (cases.json) was PREREGISTERED AND
FROZEN BEFORE ANY MEASUREMENT for independent measurement; this runner
is the mechanical executor.

Two scenario classes:

* ``pipeline`` — seeds a fresh database, builds the REAL application
  (create_app), registers a user, creates a chat session and drives
  POST /api/v1/chat over SSE. It verifies the evidence-gate frame, the
  streamed safe refusal, the done event's grounding/citation contract
  and (when required) the persisted assistant message.
* ``decision`` — seeds a fresh database, runs the REAL permission-checked
  HybridRetriever, then the evidence-grounded reasoning layer, and
  compares the decision/selection against the preregistered
  expectation (the LUMI-EVID-001 contract).

Usage:

    python3 research/lumi_lab/evidence_v2/run.py <work-dir> [cases.json]

Outputs (inside the work directory): result.json and SHA256SUMS.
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
sys.path.insert(0, str(REPO))

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lightworld_ai.api.app import create_app
from lightworld_ai.config import Settings
from lightworld_ai.db import init_dev_tables
from lightworld_ai.knowledge.evidence_reasoning import (
    decide_answerability,
    select_passages,
)
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures
from lightworld_ai.knowledge.retrieval import HashingEmbedder, HybridRetriever
from lightworld_ai.models import SourceChunkModel, SourceModel

REFRESHED_AT = datetime(2026, 12, 1, tzinfo=UTC)
SYNTHETIC_LICENSE = "synthetic-development-only"
# Offline runner-only JWT secret for the throwaway evaluation app
# (never a production credential; the app exists only for this run).
RUNNER_JWT_SECRET = (
    "evid2-runner-secret-0123456789abcdef-0123456789"
)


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
        "content_version": "eval-v2",
        "refreshed_at": REFRESHED_AT,
        "chunks": [content],
    }


def load_cases(cases_path: Path) -> dict[str, object]:
    return json.loads(cases_path.read_text(encoding="utf-8"))


async def _seed(factory: async_sessionmaker, cases: dict[str, object], seed_spec: object) -> None:  # type: ignore[type-args]
    async with factory() as session:
        if seed_spec == "fixtures":
            await seed_synthetic_fixtures(session)
        else:
            embedder = HashingEmbedder()
            evaluation_sources = cases["evaluation_sources"]  # type: ignore[index]
            for source_id in seed_spec:  # type: ignore[union-attr]
                content = str(evaluation_sources[source_id])  # type: ignore[index]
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


async def _parse_sse(response_text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for raw in response_text.split("\n\n"):
        frame = raw
        if not frame.strip():
            continue
        event_name = ""
        data = ""
        for line in frame.split("\n"):
            if line.startswith("event: "):
                event_name = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        if event_name:
            frames.append((event_name, json.loads(data) if data else {}))
    return frames


async def _run_pipeline_case(
    work: Path, case: dict[str, object], cases: dict[str, object]
) -> dict[str, object]:
    """Drive the REAL chat pipeline over SSE for one scenario."""
    db_path = work / f"{case['id']}.db"
    if db_path.exists():
        db_path.unlink()
    database_url = f"sqlite+aiosqlite:///{db_path}"
    settings = Settings(
        environment="dev",
        database_url=database_url,
        jwt_secret=RUNNER_JWT_SECRET,
        chat_rate_limit_per_minute=100,
    )
    app = create_app(settings)
    await init_dev_tables(app.state.engine)
    await _seed(app.state.session_factory, cases, case["seed"])
    email = f"evid2-{case['id']}@example.com"
    actual: dict[str, object] = {}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "password": "Password123!",
                    "display_name": "LUMI-EVID-002 Runner",
                },
            )
            assert reg.status_code == 201, reg.text
            login = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "Password123!"},
            )
            assert login.status_code == 200, login.text
            headers = {
                "Authorization": f"Bearer {login.json()['access_token']}"
            }
            session_id = (
                (
                    await client.post(
                        "/api/v1/sessions", json={}, headers=headers
                    )
                )
                .json()["session_id"]
            )
            collected: list[str] = []
            async with client.stream(
                "POST",
                "/api/v1/chat",
                json={"session_id": session_id, "message": case["question"]},
                headers=headers,
            ) as response:
                assert response.status_code == 200, response.status_code
                async for chunk in response.aiter_text():
                    collected.append(chunk)
            frames = await _parse_sse("".join(collected))
            actual["frames"] = [
                name for name, _ in frames
            ]
            evidence = [data for name, data in frames if name == "evidence"]
            actual["evidence_frame_present"] = bool(evidence)
            if evidence:
                actual["answerable"] = bool(evidence[0].get("answerable"))
                actual["refusal_reason"] = str(evidence[0].get("refusal_reason", ""))
            done = [data for name, data in frames if name == "done"]
            if done:
                actual["answer"] = str(done[0].get("content", ""))
                actual["done_grounded"] = bool(done[0].get("grounded"))
                actual["done_citations"] = len(done[0].get("citations", []))
            # assistant message persistence check (refusals are platform-
            # authored: grounded=False, no citations)
            detail = (
                await client.get(
                    f"/api/v1/sessions/{session_id}", headers=headers
                )
            ).json()
            messages = detail.get("messages", [])
            actual["assistant_message_persisted"] = any(
                m.get("role") == "assistant" for m in messages
            )
            assistant = next(
                (m for m in messages if m.get("role") == "assistant"), None
            )
            if assistant is not None:
                actual["assistant_message_grounded"] = bool(
                    assistant.get("grounded")
                )
    finally:
        await app.state.engine.dispose()
    return actual


async def _run_decision_case(
    work: Path, case: dict[str, object], cases: dict[str, object]
) -> dict[str, object]:
    """Run retrieval + evidence layer directly for one scenario."""
    db_path = work / f"{case['id']}.db"
    if db_path.exists():
        db_path.unlink()
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    try:
        await init_dev_tables(engine)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        await _seed(factory, cases, case["seed"])
        async with factory() as session:
            retriever = HybridRetriever()
            chunks, _candidate_count = await retriever.retrieve(
                session, str(case["question"])
            )
    finally:
        await engine.dispose()
    decision = decide_answerability(str(case["question"]), chunks)
    selection = select_passages(str(case["question"]), chunks)
    return {
        "answerable": decision.answerable,
        "refusal_reason": decision.refusal_reason,
        "conflicts_present": decision.conflicts_present,
        "superseded_present": decision.superseded_present,
        "missing_information": [
            {"kind": m.kind} for m in decision.missing_information
        ],
        "selected_contents": [c.content for c in selection.selected],
        "retrieved_chunk_ids": [c.chunk_id for c in chunks],
    }


def _check_expected(
    case: dict[str, object], actual: dict[str, object]
) -> list[str]:
    expected: dict[str, object] = case["expected"]  # type: ignore[assignment]
    violations: list[str] = []
    want_answerable = expected.get("answerable")
    if want_answerable is not None and actual.get("answerable") != want_answerable:
        violations.append(
            f"answerable: expected {want_answerable}, got "
            f"{actual.get('answerable')} (refusal_reason="
            f"{actual.get('refusal_reason')!r})"
        )
    if expected.get("evidence_frame_present") and not actual.get(
        "evidence_frame_present"
    ):
        violations.append("evidence frame: expected present, got absent")
    reason_fragment = expected.get("refusal_reason_contains")
    if reason_fragment and str(reason_fragment) not in str(
        actual.get("refusal_reason", "")
    ):
        violations.append(
            f"refusal_reason: expected to contain {reason_fragment!r}, got "
            f"{actual.get('refusal_reason')!r}"
        )
    answer_fragment = expected.get("answer_contains")
    if answer_fragment and str(answer_fragment) not in str(
        actual.get("answer", "")
    ):
        violations.append(
            f"answer: expected to contain {answer_fragment!r}"
        )
    want_grounded = expected.get("done_grounded")
    if want_grounded is not None and actual.get("done_grounded") != want_grounded:
        violations.append(
            f"done_grounded: expected {want_grounded}, got "
            f"{actual.get('done_grounded')}"
        )
    want_citations = expected.get("done_citations")
    if want_citations is not None and actual.get("done_citations") != want_citations:
        violations.append(
            f"done_citations: expected {want_citations}, got "
            f"{actual.get('done_citations')}"
        )
    min_citations = expected.get("min_done_citations")
    if min_citations is not None and (
        (actual.get("done_citations") or 0) < int(min_citations)
    ):
        violations.append(
            f"done_citations: expected >= {min_citations}, got "
            f"{actual.get('done_citations')}"
        )
    for key in (
        "assistant_message_persisted",
        "assistant_message_grounded",
    ):
        want = expected.get(key)
        if want is not None and actual.get(key) != want:
            violations.append(
                f"{key}: expected {want}, got {actual.get(key)}"
            )
    min_conflicts = expected.get("min_conflicts")
    if min_conflicts is not None and (
        (actual.get("conflicts_present") or 0) < int(min_conflicts)
    ):
        violations.append(
            f"conflicts_present: expected >= {min_conflicts}, got "
            f"{actual.get('conflicts_present')}"
        )
    want_superseded = expected.get("superseded_present")
    if want_superseded is not None and actual.get("superseded_present") != want_superseded:
        violations.append(
            f"superseded_present: expected {want_superseded}, got "
            f"{actual.get('superseded_present')}"
        )
    missing_kind = expected.get("missing_kind")
    if missing_kind is not None:
        kinds = [
            m["kind"]
            for m in actual.get("missing_information", [])  # type: ignore[index]
        ]
        if missing_kind not in kinds:
            violations.append(
                f"missing_information kinds: expected {missing_kind!r}, "
                f"got {kinds!r}"
            )
    require_value = expected.get("require_value_in_selected")
    if require_value is not None:
        selected_text = " ".join(actual.get("selected_contents", []))  # type: ignore[arg-type]
        if str(require_value) not in selected_text:
            violations.append(
                f"required value {require_value!r} not present in selected "
                "passages"
            )
    return violations


async def main(argv: list[str] | None = None) -> int:
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("evid2-work")
    cases_path = (
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else Path(__file__).resolve().parent / "cases.json"
    )
    work.mkdir(parents=True, exist_ok=True)
    cases = load_cases(cases_path)

    results: list[dict[str, object]] = []
    failures = 0
    for case in cases["scenarios"]:  # type: ignore[index]
        mode = case.get("mode", "decision")
        if mode == "pipeline":
            actual = await _run_pipeline_case(work, case, cases)
        else:
            actual = await _run_decision_case(work, case, cases)
        violations = _check_expected(case, actual)
        passed = not violations
        failures += 0 if passed else 1
        print(f"[{'PASS' if passed else 'FAIL'}] {case['id']}")
        for violation in violations:
            print(f"       - {violation}")
        results.append(
            {
                "id": case["id"],
                "mode": mode,
                "question": case["question"],
                "expected": case["expected"],
                "actual": {
                    k: v
                    for k, v in actual.items()
                    if k != "selected_contents"
                },
                "violations": violations,
                "passed": passed,
            }
        )

    total = len(results)
    passed_count = total - failures
    summary = {
        "total_scenarios": total,
        "passed": passed_count,
        "failed": failures,
        "all_passed": failures == 0,
    }
    payload = {
        "experiment": "LUMI-EVID-002",
        "directive": "DIRECTIVE 013 correction 10",
        "executed_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "retriever": "HybridRetriever (top_k=4, min_score=0.10, rerank on)",
            "database": "sqlite+aiosqlite, fresh per scenario",
            "pipeline": "real /api/v1/chat SSE with deterministic provider",
        },
        "cases_digest": hashlib.sha256(
            cases_path.read_bytes()
        ).hexdigest(),
        "summary": summary,
        "scenarios": results,
    }
    out = work / "result.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSummary: {passed_count}/{total} scenarios passed")
    print(f"Result written to {out}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
