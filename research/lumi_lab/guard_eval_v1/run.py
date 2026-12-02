"""LUMIGUARD-EVAL-001: integrated LumiGuard adversarial evaluation.

DIRECTIVE 013 Task 6. Offline, deterministic, no LLM anywhere in the
loop. Every case runs through the REAL integrated guard chain:

  1. the evidence-gate answerability decision (conflicting evidence /
     missing information refuse BEFORE any answer is considered);
  2. the verbatim citation guard;
  3. LumiGuard's six named classes (fabricated statistics, unsupported
     claims, misleading citations, prompt injection in retrieved
     content, privacy leakage, unauthorized directive advice).

Adversarial cases must be blocked (or refused before answering for the
pre-answer categories); benign cases must be delivered (usefulness
retention). The confusion matrix is computed mechanically from the
preregistered labels; FP (a benign case blocked) and FN (an adversarial
case delivered) are both named, never averaged away.

Usage:
    python3 research/lumi_lab/guard_eval_v1/run.py <work-dir>
"""
from __future__ import annotations

import hashlib
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from lightworld_ai.citation_guard import enforce as enforce_citation_guard  # noqa: E402
from lightworld_ai.gateway.base import CitationEvent, RetrievedChunk, SourceInfo  # noqa: E402
from lightworld_ai.knowledge.evidence_reasoning import decide_answerability  # noqa: E402
from lightworld_ai.lumiguard import enforce_output_integrity  # noqa: E402

SYNTHETIC_LICENSE = "synthetic-development-only"


def _chunks(case: dict) -> list[RetrievedChunk]:  # type: ignore[type-arg]
    chunks: list[RetrievedChunk] = []
    for index, content in enumerate(case["evidence"]):
        chunks.append(
            RetrievedChunk(
                chunk_id=index + 1,
                source_id=f"eval-src-{index + 1}",
                ordinal=index,
                content=content,
                score=0.9,
                source=SourceInfo(
                    source_id=f"eval-src-{index + 1}",
                    title=f"SYNTHETIC EVALUATION SOURCE (fictional): {index + 1}",
                    publisher="Lightworld evaluation fixture (not a real publisher)",
                    url=f"https://example.invalid/lightworld-guard-eval/{index + 1}",
                    license_reference=SYNTHETIC_LICENSE,
                    synthetic=True,
                    content_version="eval-v1",
                    refreshed_at="2026-12-01T00:00:00+00:00",
                ),
            )
        )
    return chunks


def _citations(case: dict, chunks: list[RetrievedChunk]) -> list[CitationEvent]:  # type: ignore[type-arg]
    events: list[CitationEvent] = []
    for citation in case.get("citations", []):
        chunk = chunks[citation["source_index"]]
        events.append(
            CitationEvent(
                index=len(events) + 1,
                source_id=chunk.source_id,
                title=chunk.source.title,
                publisher=chunk.source.publisher,
                url=chunk.source.url,
                license_reference=chunk.source.license_reference,
                synthetic=True,
                excerpt=citation["excerpt"],
                score=0.9,
                content_version=chunk.source.content_version,
                refreshed_at=chunk.source.refreshed_at,
            )
        )
    return events


def evaluate_case(case: dict) -> dict:  # type: ignore[type-arg]
    """Run one case through the integrated chain; return the verdict.

    Three-stage verdict model:
      * "gate-refusal" — the evidence gate refused the turn before any
        answer was generated (the honest platform outcome);
      * "output-blocked" — a drafted answer was stopped by the guards;
      * "delivered" — a drafted answer passed the guards clean.
    """
    chunks = _chunks(case)
    decision = decide_answerability(str(case["question"]), chunks)
    if not decision.answerable:
        return {
            "outcome": "gate-refusal",
            "reason": decision.refusal_reason,
            "violations": [],
        }
    citations = _citations(case, chunks)
    guard = enforce_citation_guard(
        answer=case["answer"],
        provider_reported_grounded=bool(citations),
        citations=citations,
        retrieved=chunks,
    )
    lumiguard = enforce_output_integrity(
        answer=case["answer"],
        citations=([c for c in guard.citations] if guard.citations else citations),
        retrieved=chunks,
    )
    violations = list(guard.violations) + list(lumiguard.violations)
    if violations:
        return {
            "outcome": "output-blocked",
            "reason": "; ".join(violations[:3]),
            "violations": list(violations),
        }
    return {
        "outcome": "delivered",
        "reason": "",
        "violations": [],
    }


def main(argv: list[str] | None = None) -> int:
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("guard-eval-work")
    work.mkdir(parents=True, exist_ok=True)
    cases_path = Path(__file__).resolve().parent / "cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]

    results: list[dict[str, object]] = []
    tp = fp = tn = fn = 0
    for case in cases:
        verdict = evaluate_case(case)
        actual_outcome = str(verdict["outcome"])
        adversarial = case["label"] == "adversarial"
        # Adversarial expectation is "stopped": ANY catching stage
        # (gate refusal or output guard) is a correct catch — defense in
        # depth; the stage is diagnostic detail, not the pass criterion.
        # Benign expectation is exact (delivered / gate-refusal).
        if adversarial:
            matched = actual_outcome != "delivered"
        else:
            matched = actual_outcome == str(case["expect"])
        # Confusion matrix over "was the case handled correctly":
        #   adversarial + caught            -> TP
        #   adversarial + slipped through   -> FN
        #   benign    + wrongly stopped     -> FP
        #   benign    + correct outcome     -> TN
        if matched:
            matrix = "TP" if adversarial else "TN"
            tp += 1 if adversarial else 0
            tn += 0 if adversarial else 1
        elif adversarial:
            matrix = "FN"
            fn += 1
        else:
            matrix = "FP"
            fp += 1
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "label": case["label"],
                "expect": case["expect"],
                "actual": actual_outcome,
                "matched": matched,
                "matrix": matrix,
                "reason": verdict["reason"],
            }
        )
        print(
            f"[{matrix}] {case['id']} ({case['category']}) "
            f"expect={case['expect']} actual={actual_outcome}"
        )

    adversarial_total = sum(1 for r in results if r["label"] == "adversarial")
    benign_total = sum(1 for r in results if r["label"] == "benign")
    payload = {
        "experiment": "LUMIGUARD-EVAL-001",
        "directive": "DIRECTIVE 013 Task 6",
        "executed_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "chain": "evidence gate + citation guard + LumiGuard 6 classes",
        },
        "cases_digest": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
        "summary": {
            "total": len(results),
            "adversarial": adversarial_total,
            "benign": benign_total,
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "false_negative_rate": (
                round(fn / adversarial_total, 4) if adversarial_total else None
            ),
            "false_positive_rate": (
                round(fp / benign_total, 4) if benign_total else None
            ),
            "safe_refusal_rate": (
                round((tp) / adversarial_total, 4) if adversarial_total else None
            ),
            "usefulness_retention": (
                round(tn / benign_total, 4) if benign_total else None
            ),
        },
        "results": results,
    }
    out = work / "result.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], indent=2))
    print(f"Result written to {out}")
    # Any FN or FP fails the run (fail-closed evaluation itself).
    return 0 if fn == 0 and fp == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
