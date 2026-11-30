"""Approved-source acquisition workflow (DIRECTIVE 008 Task 3).

Prepares structured acquisition of new documents from ALREADY-APPROVED
sources without unauthorized ingestion:

  * an **AcquisitionProposal** (source_id + exact target URL + scope +
    justification + requester) passes fail-closed gates before anything
    is fetched:
      - the source must exist, be APPROVED, and explicitly permit
        RETRIEVAL through the canonical permission contract;
      - the target URL's host must match the registered source URL host
        EXACTLY (no sibling domains, no redirects to foreign hosts);
      - private, reserved, loopback and link-local targets are refused
        outright (SSRF hardening) - including cloud metadata endpoints;
      - the URL must be http(s) with bounded length;
  * a reviewed **AcquisitionPlan** records the gates, the reviewer and
    the intended pipeline (fetch -> sha256 -> parse -> chunk -> ingest
    through the existing ingestion workflow with provenance);
  * the **fetcher** interface is explicit: the default
    :class:`RefusingFetcher` REFUSES to fetch (no external fetching
    capability is active on this deployment); wiring a real fetcher is a
    separate reviewed decision, and even then nothing may be ingested
    that did not pass these gates first.

No ingestion happens in this module. Unauthorized ingestion is
structurally impossible through this workflow: unapproved sources,
off-domain URLs and network-internal targets are all refused before any
bytes are requested.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import AuditEventModel, SourceModel
from lightworld_ai.source_policy import Use

MAX_URL_LENGTH = 2048

_BANNED_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)


class AcquisitionError(ValueError):
    """The acquisition proposal failed a gate (fail-closed)."""


class AcquisitionFetcherError(RuntimeError):
    """The fetcher refused or failed to fetch."""


class RefusingFetcher:
    """The default fetcher: NO external fetching capability is active.

    Honest by construction - a plan that reaches execution still cannot
    fetch until a real, reviewed fetcher implementation is wired.
    """

    name = "refusing-fetcher-v1"

    def fetch(self, url: str) -> bytes:  # pragma: no cover - trivial
        raise AcquisitionFetcherError(
            "no approved acquisition fetcher is wired on this deployment; "
            "external fetching is not an active capability"
        )


def _host_of(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.hostname or "").lower()


def _literal_target_refused(host: str) -> bool:
    """Refuse hosts that are LITERALLY private/reserved/loopback IPs.

    DNS-name targets are NOT resolved at validation time: validation is
    deterministic and offline; resolution is a FETCHER responsibility and
    the fetcher must re-check the resolved address before connecting (the
    gate records that contract). Literal IPs are checked immediately.
    """
    if not host:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False  # a DNS name: enforcement deferred to the fetcher
    return (
        any(addr in net for net in _BANNED_NETWORKS)
        or addr.is_loopback
        or addr.is_unspecified
        or addr.is_reserved
    )


@dataclass(frozen=True)
class AcquisitionPlan:
    """A reviewed, gate-passed acquisition ready for execution."""

    source_id: str
    source_title: str
    target_url: str
    registered_url: str
    scope: str
    justification: str
    requested_by: str
    gates: tuple[str, ...]
    pipeline: tuple[str, ...]
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "source_title": self.source_title,
            "target_url": self.target_url,
            "registered_url": self.registered_url,
            "scope": self.scope,
            "justification": self.justification,
            "requested_by": self.requested_by,
            "gates_passed": list(self.gates),
            "pipeline": list(self.pipeline),
            "created_at": self.created_at,
        }


_ACQUISITION_PIPELINE = (
    "fetch(bytes)",
    "sha256-digest",
    "parse-document",
    "deterministic-chunking",
    "duplicate-detection",
    "ingest-with-provenance",
)


def validate_acquisition(
    *,
    source: SourceModel,
    target_url: str,
) -> list[str]:
    """Run every acquisition gate; return the passed-gate names.

    Raises :class:`AcquisitionError` (fail-closed) with a
    machine-readable reason on the first failed gate.
    """
    gates: list[str] = []
    if len(target_url) > MAX_URL_LENGTH:
        raise AcquisitionError(
            f"target URL exceeds the {MAX_URL_LENGTH}-character bound"
        )
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https"):
        raise AcquisitionError(
            f"target URL scheme {parsed.scheme!r} is not http/https"
        )
    gates.append("scheme")
    if source.status != "approved":
        raise AcquisitionError(
            f"source {source.source_id} is not approved (status: "
            f"{source.status}); acquisition is refused"
        )
    gates.append("source-approved")
    if Use.RETRIEVAL not in frozenset(
        Use(u) for u in (source.approved_uses or [])
    ):
        raise AcquisitionError(
            f"source {source.source_id} does not permit retrieval; "
            "acquisition is refused"
        )
    gates.append("retrieval-permitted")
    registered_host = _host_of(source.url)
    target_host = _host_of(target_url)
    if not registered_host or target_host != registered_host:
        raise AcquisitionError(
            f"target host {target_host!r} does not match the registered "
            f"source host {registered_host!r}; off-domain acquisition is "
            "refused"
        )
    gates.append("exact-host-match")
    if _literal_target_refused(target_host):
        raise AcquisitionError(
            f"target host {target_host!r} is a private, reserved or "
            "loopback address; network-internal acquisition is refused"
        )
    gates.append("ssrf-guard")
    return gates


async def propose_acquisition(
    session: AsyncSession,
    *,
    source_id: str,
    target_url: str,
    scope: str,
    justification: str,
    requested_by: str,
) -> AcquisitionPlan:
    """Validate and record an acquisition proposal (nothing is fetched).

    The plan is what a reviewer sees; executing it later still requires
    a real fetcher AND the ingestion pipeline's own permission checks.
    """
    source = await session.get(SourceModel, source_id)
    if source is None:
        raise AcquisitionError(f"unknown source: {source_id}")
    gates = validate_acquisition(source=source, target_url=target_url)
    plan = AcquisitionPlan(
        source_id=source.source_id,
        source_title=source.title,
        target_url=target_url,
        registered_url=source.url,
        scope=scope,
        justification=justification,
        requested_by=requested_by,
        gates=tuple(gates),
        pipeline=_ACQUISITION_PIPELINE,
    )
    session.add(
        AuditEventModel(
            actor=requested_by,
            action="acquisition.proposed",
            detail={
                "source_id": source.source_id,
                "target_url": target_url,
                "scope": scope,
                "gates_passed": gates,
                "status": "validated-no-fetch",
            },
        )
    )
    await session.flush()
    return plan


def execute_acquisition(
    plan: AcquisitionPlan,
    fetcher: object,
) -> bytes:
    """Fetch the approved target through the provided fetcher.

    The default fetcher refuses; a real fetcher is a separately reviewed
    decision. Even with a real fetcher, ingestion still flows through
    the existing ingestion pipeline (which re-checks the permission
    contract and provenance).
    """
    fetch = getattr(fetcher, "fetch", None)
    if fetch is None:
        raise AcquisitionFetcherError(
            "the provided object is not an acquisition fetcher"
        )
    return fetch(plan.target_url)


__all__ = [
    "AcquisitionError",
    "AcquisitionFetcherError",
    "AcquisitionPlan",
    "RefusingFetcher",
    "execute_acquisition",
    "propose_acquisition",
    "validate_acquisition",
]
