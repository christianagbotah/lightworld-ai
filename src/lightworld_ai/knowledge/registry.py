"""Approved-source registry seeding and admin workflow operations."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.knowledge.fixtures import synthetic_fixture_sources
from lightworld_ai.knowledge.retrieval import HashingEmbedder
from lightworld_ai.models import AuditEventModel, SourceChunkModel, SourceModel
from lightworld_ai.source_policy import SourceApproval, Use

_ALLOWED_USES = {u.value for u in Use}


async def seed_synthetic_fixtures(session: AsyncSession) -> list[str]:
    """Idempotently seed the synthetic fixture sources (retrieval-only use).

    Returns the list of source_ids that were newly inserted or refreshed.
    """
    embedder = HashingEmbedder()
    seeded: list[str] = []
    for fixture in synthetic_fixture_sources():
        source_id = str(fixture["source_id"])
        existing = await session.get(SourceModel, source_id)
        if existing is not None:
            if existing.content_version == fixture["content_version"]:
                continue
            await session.execute(
                SourceChunkModel.__table__.delete().where(  # type: ignore[attr-defined]
                    SourceChunkModel.source_id == source_id
                )
            )
            for key in ("title", "publisher", "url", "license_reference",
                        "approved_uses", "synthetic", "status", "reviewer",
                        "content_version"):
                setattr(existing, key, fixture[key])
            existing.refreshed_at = fixture["refreshed_at"]
            await session.flush()
        else:
            session.add(
                SourceModel(
                    source_id=source_id,
                    title=str(fixture["title"]),
                    publisher=str(fixture["publisher"]),
                    url=str(fixture["url"]),
                    license_reference=str(fixture["license_reference"]),
                    approved_uses=list(fixture["approved_uses"]),
                    synthetic=bool(fixture["synthetic"]),
                    status="approved",
                    reviewer=str(fixture["reviewer"]),
                    content_version=str(fixture["content_version"]),
                    refreshed_at=fixture["refreshed_at"],
                )
            )
            # Parent row must exist before chunks (FK ordering on PostgreSQL).
            await session.flush()
        seeded.append(source_id)

        for ordinal, text in enumerate(fixture["chunks"]):
            session.add(
                SourceChunkModel(
                    source_id=source_id,
                    ordinal=ordinal,
                    content=text,
                    embedding=embedder.embed(text),
                )
            )
    await session.flush()
    return seeded


async def register_source(
    session: AsyncSession,
    *,
    source_id: str,
    title: str,
    publisher: str,
    url: str,
    license_reference: str,
    proposed_uses: list[str],
    actor: str,
) -> SourceModel:
    """Register a candidate source in pending status awaiting approval."""
    invalid = [u for u in proposed_uses if u not in _ALLOWED_USES]
    if invalid:
        raise ValueError(f"unknown uses: {invalid}")
    existing = await session.get(SourceModel, source_id)
    if existing is not None:
        raise ValueError(f"source already registered: {source_id}")
    model = SourceModel(
        source_id=source_id,
        title=title,
        publisher=publisher,
        url=url,
        license_reference=license_reference,
        approved_uses=[],
        synthetic=False,
        status="pending",
        reviewer="",
        content_version="v1",
    )
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action="source.registered",
            detail={
                "source_id": source_id,
                "proposed_uses": proposed_uses,
                "license_reference": license_reference,
            },
        )
    )
    await session.flush()
    return model


async def decide_source(
    session: AsyncSession,
    source_id: str,
    *,
    decision: str,
    reviewer: str,
    approved_uses: list[str],
    actor: str,
) -> SourceModel:
    """Apply an approval decision. Approvals must pass the fail-closed contract.

    The stored approved_uses are only accepted when a valid SourceApproval
    (built from license reference + reviewer + requested uses) permits them;
    missing evidence results in a denied/pending outcome rather than access.
    """
    if decision not in {"approve", "deny"}:
        raise ValueError("decision must be approve or deny")
    invalid = [u for u in approved_uses if u not in _ALLOWED_USES]
    if invalid:
        raise ValueError(f"unknown uses: {invalid}")
    model = await session.get(SourceModel, source_id)
    if model is None:
        raise LookupError(f"unknown source: {source_id}")

    if decision == "deny":
        model.status = "denied"
        model.approved_uses = []
        model.reviewer = reviewer
        session.add(
            AuditEventModel(
                actor=actor,
                action="source.denied",
                detail={"source_id": source_id, "reviewer": reviewer},
            )
        )
    else:
        approval = SourceApproval(
            source_id=source_id,
            license_reference=model.license_reference,
            reviewer=reviewer,
            approved_uses=frozenset(Use(u) for u in approved_uses),
        )
        permitted = [u for u in approved_uses if approval.permits(Use(u))]
        model.approved_uses = permitted
        model.reviewer = reviewer
        # Fail-closed: if any requested use was rejected by the contract, the
        # source does not become retrievable yet.
        model.status = "approved" if permitted == list(approved_uses) else "pending"
        session.add(
            AuditEventModel(
                actor=actor,
                action="source.approved",
                detail={
                    "source_id": source_id,
                    "reviewer": reviewer,
                    "permitted_uses": permitted,
                },
            )
        )
    await session.flush()
    return model
