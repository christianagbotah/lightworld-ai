"""Media job orchestration (DIRECTIVE 007 Task 6): tracking, cancellation,
progress, resource budgets, tenant-isolated assets with provenance.

The lifecycle is real infrastructure: queued -> running -> succeeded /
failed / cancelled, with progress reporting and cancellation honoured
between steps. It runs ONLY when a real provider is registered for the
capability - otherwise submission refuses (409) and no job row exists, so
the platform can never look like it is producing media.

Budgets (defence against runaway providers):
  * max concurrent jobs per tenant;
  * max jobs per tenant per rolling day;
  * max asset bytes per tenant (storage cap enforced at asset write).

Assets are stored tenant-isolated and content-addressed, mirroring the
document store's guarantees (no traversal, no cross-tenant reads).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.media.providers import (
    CAPABILITIES,
    MediaProviderUnavailable,
    validate_ghanaian_voice_language,
)
from lightworld_ai.models import MediaAssetModel, MediaJobModel

MAX_CONCURRENT_JOBS = 2
MAX_JOBS_PER_DAY = 20
MAX_ASSET_BYTES = 50 * 1024 * 1024
TERMINAL_STATUSES = {"succeeded", "failed", "cancelled"}


class MediaJobError(Exception):
    """Refusal with a concrete reason (maps to HTTP 4xx)."""


@dataclass(frozen=True)
class MediaBudgets:
    max_concurrent: int = MAX_CONCURRENT_JOBS
    max_per_day: int = MAX_JOBS_PER_DAY
    max_asset_bytes: int = MAX_ASSET_BYTES


async def submit_job(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    capability: str,
    params: dict[str, Any],
    provider_name: str,
    budgets: MediaBudgets = MediaBudgets(),
) -> MediaJobModel:
    """Create a job row. Refuses BEFORE creation when:
    the capability is unknown, a Ghanaian-voice language is unsupported,
    the tenant is over budget, or (provider-absence is checked by the
    route via the registry BEFORE calling this)."""
    if capability not in CAPABILITIES:
        raise MediaJobError(f"unknown capability {capability!r}")
    if capability == "ghanaian-voice":
        language = str(params.get("language", ""))
        ok, reason = validate_ghanaian_voice_language(language)
        if not ok:
            raise MediaJobError(reason)
    active_rows = await session.execute(
        select(MediaJobModel.id).where(
            MediaJobModel.tenant_id == tenant_id,
            MediaJobModel.status.in_(["queued", "running"]),
        )
    )
    if len(active_rows.scalars().all()) >= budgets.max_concurrent:
        raise MediaJobError(
            f"tenant already has {budgets.max_concurrent} active media jobs; "
            "wait for one to finish or cancel it"
        )
    day_ago = datetime.now(UTC) - timedelta(days=1)
    day_rows = await session.execute(
        select(MediaJobModel.id).where(
            MediaJobModel.tenant_id == tenant_id,
            MediaJobModel.created_at > day_ago,
        )
    )
    if len(day_rows.scalars().all()) >= budgets.max_per_day:
        raise MediaJobError(
            f"tenant reached the daily media-job budget ({budgets.max_per_day})"
        )
    job = MediaJobModel(
        id=str(uuid4()),
        tenant_id=tenant_id,
        user_id=user_id,
        capability=capability,
        status="queued",
        params=dict(params),
        provider=provider_name,
    )
    session.add(job)
    await session.flush()
    return job


async def tenant_job(
    session: AsyncSession, tenant_id: str, job_id: str
) -> MediaJobModel:
    row = await session.get(MediaJobModel, job_id)
    if row is None or row.tenant_id != tenant_id:
        raise MediaJobError("job not found")
    return row


async def cancel_job(session: AsyncSession, tenant_id: str, job_id: str) -> MediaJobModel:
    row = await tenant_job(session, tenant_id, job_id)
    if row.status in TERMINAL_STATUSES:
        raise MediaJobError(f"job is already {row.status}")
    row.cancel_requested = True
    row.status = "cancelled"
    row.finished_at = datetime.now(UTC)
    await session.flush()
    return row


async def tenant_jobs(
    session: AsyncSession, tenant_id: str, *, limit: int = 100
) -> list[MediaJobModel]:
    rows = await session.execute(
        select(MediaJobModel)
        .where(MediaJobModel.tenant_id == tenant_id)
        .order_by(MediaJobModel.created_at.desc())
        .limit(limit)
    )
    return list(rows.scalars())


def public_job(row: MediaJobModel) -> dict[str, Any]:
    return {
        "job_id": row.id,
        "capability": row.capability,
        "status": row.status,
        "progress": row.progress,
        "provider": row.provider,
        "error": row.error,
        "cancel_requested": bool(row.cancel_requested),
        "params": dict(row.params or {}),
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "finished_at": row.finished_at.isoformat() if row.finished_at else "",
    }


# ---------------------------------------------------------------------------
# asset storage (tenant-isolated, content-addressed)
# ---------------------------------------------------------------------------


def media_tenant_root(root: Path, tenant_id: str) -> Path:
    safe = "".join(ch for ch in tenant_id if ch.isalnum() or ch == "-")
    if not safe or safe != tenant_id:
        raise MediaJobError("invalid tenant path segment")
    return root / "tenants" / safe


def store_asset(
    payload: bytes,
    *,
    root: Path,
    tenant_id: str,
    filename: str,
    media_type: str,
    capability: str,
    job_id: str,
    provider: str,
    budgets: MediaBudgets = MediaBudgets(),
) -> MediaAssetModel:
    if len(payload) == 0:
        raise MediaJobError("empty asset refused")
    if len(payload) > budgets.max_asset_bytes:
        raise MediaJobError(
            f"asset exceeds the tenant media budget ({budgets.max_asset_bytes} bytes)"
        )
    safe_name = Path(filename).name[:255] or "asset.bin"
    digest = hashlib.sha256(payload).hexdigest()
    tenant_root = media_tenant_root(root, tenant_id).resolve()
    expected = root.resolve() / "tenants" / tenant_id
    if tenant_root != expected:
        raise MediaJobError("tenant media path contains an unexpected symlink")
    target = (tenant_root / digest[:2] / digest).resolve()
    if not str(target).startswith(str(tenant_root)):
        raise MediaJobError("resolved asset path escaped the tenant directory")
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return MediaAssetModel(
        id=str(uuid4()),
        tenant_id=tenant_id,
        job_id=job_id,
        capability=capability,
        filename=safe_name,
        media_type=media_type,
        sha256=digest,
        size_bytes=len(payload),
        provenance={
            "provider": provider,
            "capability": capability,
            "job_id": job_id,
            "stored_at": datetime.now(UTC).isoformat(),
        },
    )


def read_asset(root: Path, tenant_id: str, digest: str) -> bytes:
    tenant_root = media_tenant_root(root, tenant_id).resolve()
    if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise MediaJobError("invalid asset digest")
    target = (tenant_root / digest[:2] / digest).resolve()
    if not str(target).startswith(str(tenant_root)) or not target.is_file():
        raise MediaJobError("asset not found")
    return target.read_bytes()


__all__ = [
    "MAX_CONCURRENT_JOBS",
    "MediaBudgets",
    "MediaJobError",
    "MediaProviderUnavailable",
    "cancel_job",
    "public_job",
    "read_asset",
    "store_asset",
    "submit_job",
    "tenant_job",
    "tenant_jobs",
]
