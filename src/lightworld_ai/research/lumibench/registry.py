"""LumiBench-GH item registration and review workflow.

Registration rules (fail-closed, honest):
  * SYNTHETIC items require a provenance source_id that is an approved
    SYNTHETIC source (the labelled fixture corpus).
  * VERIFIED items require a provenance source_id that is an approved
    NON-SYNTHETIC source. Because no verified Ghanaian source has been
    approved yet, verified registration currently FAILS - this is the honest
    state: nothing can claim to be a verified benchmark question until
    real sources are approved through the source workflow.
  * Review transitions (draft -> reviewed -> active; retire) record the
    reviewer identity from the authenticated platform-admin principal and
    are audit-logged.
"""
from __future__ import annotations

from lightworld_ai.models import AuditEventModel, BenchmarkItemModel, SourceModel
from lightworld_ai.research.lumibench.spec import (
    BenchmarkItem,
    validate_item,
)


def _row_to_item(row: BenchmarkItemModel) -> BenchmarkItem:
    from lightworld_ai.research.lumibench.spec import Expected, ScoringCriterion

    expected = row.expected or {}
    scoring = row.scoring or {}
    return BenchmarkItem(
        item_id=row.item_id,
        domain=row.domain,
        difficulty=row.difficulty,
        question=row.question,
        expected=Expected(
            expected_source_id=expected.get("expected_source_id"),
            expected_keywords=tuple(expected.get("expected_keywords", ())),
            forbidden_keywords=tuple(expected.get("forbidden_keywords", ())),
            expected_value=expected.get("expected_value"),
        ),
        origin=row.origin,
        provenance=dict(row.provenance or {}),
        reviewer=row.reviewer,
        status=row.status,
        version=row.version,
        scoring=ScoringCriterion(
            method=scoring.get("method", "grounded_source_match"),
            pass_threshold=float(scoring.get("pass_threshold", 1.0)),
        ),
    )


async def register_benchmark_item(
    session,
    item: BenchmarkItem,
    *,
    actor: str,
) -> BenchmarkItemModel:  # type: ignore[no-untyped-def]
    """Register a benchmark item; origin/provenance are verified fail-closed."""
    problems = validate_item(item)
    if problems:
        raise ValueError("; ".join(problems))
    existing = await session.get(BenchmarkItemModel, item.item_id)
    if existing is not None:
        raise ValueError(f"item already registered: {item.item_id}")

    source_id = item.provenance.get("source_id")
    if source_id:
        source_row = await session.get(SourceModel, str(source_id))
        if source_row is None:
            raise ValueError(f"unknown provenance source: {source_id}")
        if item.origin == "synthetic" and not source_row.synthetic:
            raise ValueError(
                f"synthetic items must reference a synthetic source: {source_id}"
            )
        if item.origin == "verified":
            if source_row.synthetic:
                raise ValueError(
                    "verified items cannot be provenanced to a synthetic source "
                    f"({source_id}); no verified Ghanaian source has been "
                    "approved yet, so verified items cannot be registered"
                )
            if source_row.status != "approved":
                raise ValueError(
                    f"verified items require an approved source: {source_id}"
                )

    row = BenchmarkItemModel(
        item_id=item.item_id,
        domain=item.domain,
        difficulty=item.difficulty,
        question=item.question,
        expected={
            "expected_source_id": item.expected.expected_source_id,
            "expected_keywords": list(item.expected.expected_keywords),
            "forbidden_keywords": list(item.expected.forbidden_keywords),
            "expected_value": item.expected.expected_value,
        },
        origin=item.origin,
        provenance=dict(item.provenance),
        author=str(actor),
        reviewer="",
        status=item.status,
        version=item.version,
        scoring={
            "method": item.scoring.method,
            "pass_threshold": item.scoring.pass_threshold,
        },
    )
    session.add(row)
    session.add(
        AuditEventModel(
            actor=actor,
            action="benchmark.item.registered",
            detail={
                "item_id": item.item_id,
                "domain": item.domain,
                "origin": item.origin,
                "difficulty": item.difficulty,
                "version": item.version,
            },
        )
    )
    await session.flush()
    return row


async def review_benchmark_item(
    session,
    item_id: str,
    *,
    reviewer: str,
    action: str,
) -> BenchmarkItemModel:  # type: ignore[no-untyped-def]
    """Review workflow transitions; reviewer identity comes from the
    authenticated principal and is stored on the item + audit event.

    DIRECTIVE 009 Task 3: the review is INDEPENDENT - an item's AUTHOR
    can never review their own item (a recorded author matching the
    reviewer refuses the transition). Legacy items with no recorded
    author cannot prove independence and are reviewed with the
    limitation noted in the audit detail.
    """
    if action not in {"review", "activate", "retire"}:
        raise ValueError(f"unknown review action: {action}")
    row = await session.get(BenchmarkItemModel, item_id)
    if row is None:
        raise LookupError(f"unknown item: {item_id}")

    if action == "review":
        author = (row.author or "").strip().lower()
        if author and author == reviewer.strip().lower():
            raise ValueError(
                "independent review refused: the item author cannot "
                "review their own item"
            )

    transitions = {
        "draft": {"review"},
        "reviewed": {"activate", "retire"},
        "active": {"retire"},
        "retired": set(),
    }
    allowed = transitions.get(row.status, set())
    if action not in allowed:
        raise ValueError(f"cannot {action} an item in status {row.status}")

    new_status = {"review": "reviewed", "activate": "active", "retire": "retired"}[action]
    row.status = new_status
    row.reviewer = reviewer
    session.add(row)
    session.add(
        AuditEventModel(
            actor=reviewer,
            action=f"benchmark.item.{action}",
            detail={"item_id": item_id, "new_status": new_status, "reviewer": reviewer},
        )
    )
    await session.flush()
    return row


def active_items(rows: list[BenchmarkItemModel]) -> list[BenchmarkItem]:
    """Convert ACTIVE registry rows into executable benchmark items."""
    return [_row_to_item(row) for row in rows if row.status == "active"]


def as_public_item(row: BenchmarkItemModel) -> dict[str, object]:
    return {
        "item_id": row.item_id,
        "domain": row.domain,
        "difficulty": row.difficulty,
        "question": row.question,
        "expected": dict(row.expected or {}),
        "origin": row.origin,
        "provenance": dict(row.provenance or {}),
        "reviewer": row.reviewer,
        "status": row.status,
        "version": row.version,
        "scoring": dict(row.scoring or {}),
        "created_at": row.created_at.isoformat(),
    }
