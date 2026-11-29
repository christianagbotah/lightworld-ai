"""SYNTHETIC development fixtures for the Ghana knowledge engine.

Every fixture is explicitly fabricated text for retrieval/generation pipeline
testing. The texts deliberately use fictional values and `.invalid` URLs so
they can never be mistaken for verified Ghanaian data. Verified sources enter
the registry only through the reviewed approval workflow once real licenses
are confirmed (P1-001/P1-002).

Contract enforced across the system:
  * ``synthetic=True`` on every fixture source row;
  * retrieval-approved use only (never training, never redistribution);
  * answers citing synthetic fixtures carry the synthetic caution.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, TypedDict

SYNTHETIC_LICENSE_REFERENCE = "synthetic fixture - development only, no real license"
SYNTHETIC_CONTENT_VERSION = "synthetic-2026-11-28"

_fixture_seed: list[dict[str, Any]] = [
    {
        "source_id": "synth-gh-econ-001",
        "title": "SYNTHETIC FIXTURE: sample economic indicators (fictional)",
        "publisher": "Lightworld development fixture (not Ghana Statistical Service)",
        "url": "https://example.invalid/lightworld-synthetic/econ-001",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): The reference "
                "inflation index in this sample passage is 42.1 percent for the "
                "fictional base period. "
                "SYNTHETIC FIXTURE (fictional data for development): Sample cocoa "
                "throughput in this fixture is 1,234 fictional tonnes per quarter."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): The cedi "
                "reference exchange rate in this fixture text is 99.99 fictional "
                "units per sample basket."
            ),
        ],
    },
    {
        "source_id": "synth-gh-agri-002",
        "title": "SYNTHETIC FIXTURE: sample agricultural extension notes (fictional)",
        "publisher": "Lightworld development fixture (not Ministry of Food and Agriculture)",
        "url": "https://example.invalid/lightworld-synthetic/agri-002",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): Sample cocoa "
                "farm extension guidance in this fixture recommends fictional "
                "harvest intervals of 21 days for demonstration purposes only. "
                "SYNTHETIC FIXTURE (fictional data for development): Sample maize "
                "yield in this passage is 5.5 fictional tonnes per hectare."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Irrigation "
                "scheduling in this fixture uses fictional 14-day rotation windows."
            ),
        ],
    },
    {
        "source_id": "synth-gh-edu-003",
        "title": "SYNTHETIC FIXTURE: sample education calendar notes (fictional)",
        "publisher": "Lightworld development fixture (not Ghana Education Service)",
        "url": "https://example.invalid/lightworld-synthetic/edu-003",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): A sample term "
                "calendar in this fixture begins on a fictional date and runs for "
                "12 fictional weeks. "
                "SYNTHETIC FIXTURE (fictional data for development): Sample "
                "curriculum review cycles in this passage occur every fictional "
                "5-year interval."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Teacher "
                "training sessions in this fixture use fictional 2-day modules."
            ),
        ],
    },
    {
        "source_id": "synth-gh-tax-004",
        "title": "SYNTHETIC FIXTURE: sample tax administration notes (fictional)",
        "publisher": "Lightworld development fixture (not Ghana Revenue Authority)",
        "url": "https://example.invalid/lightworld-synthetic/tax-004",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): A sample "
                "filing threshold in this fixture is a fictional 3,000 units. "
                "SYNTHETIC FIXTURE (fictional data for development): Sample "
                "withholding rate in this passage is a fictional 7.5 percent."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Refund "
                "processing in this fixture takes a fictional 30-day window."
            ),
        ],
    },
    {
        "source_id": "synth-gh-health-005",
        "title": "SYNTHETIC FIXTURE: sample health service notes (fictional)",
        "publisher": "Lightworld development fixture (not Ghana Health Service)",
        "url": "https://example.invalid/lightworld-synthetic/health-005",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): Sample clinic "
                "catchment population in this fixture is 25,000 fictional persons. "
                "SYNTHETIC FIXTURE (fictional data for development): Antenatal "
                "visit frequency in this passage is a fictional 6-visit schedule."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Vaccination "
                "cold-chain checks in this fixture occur at fictional weekly "
                "intervals."
            ),
        ],
    },
    {
        "source_id": "synth-gh-logistics-006",
        "title": "SYNTHETIC FIXTURE: sample ports and logistics notes (fictional)",
        "publisher": "Lightworld development fixture (not Ghana Ports and Harbours Authority)",
        "url": "https://example.invalid/lightworld-synthetic/logistics-006",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): Sample "
                "container dwell time in this fixture is 4.2 fictional days. "
                "SYNTHETIC FIXTURE (fictional data for development): Customs "
                "clearance steps in this passage number a fictional 6 stages."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Berth "
                "allocation windows in this fixture use fictional 12-hour slots."
            ),
        ],
    },
    {
        "source_id": "synth-gh-energy-007",
        "title": "SYNTHETIC FIXTURE: sample energy sector notes (fictional)",
        "publisher": "Lightworld development fixture (not Energy Commission)",
        "url": "https://example.invalid/lightworld-synthetic/energy-007",
        "chunks": [
            (
                "SYNTHETIC FIXTURE (fictional data for development): Sample "
                "renewable share in this fixture is 55 fictional percent. "
                "SYNTHETIC FIXTURE (fictional data for development): Solar "
                "capacity in this passage is 850 fictional megawatts."
            ),
            (
                "SYNTHETIC FIXTURE (fictional data for development): Grid "
                "stability checks in this fixture occur at fictional 15-minute "
                "intervals."
            ),
        ],
    },
]


class FixtureSource(TypedDict):
    source_id: str
    title: str
    publisher: str
    url: str
    license_reference: str
    approved_uses: list[str]
    synthetic: bool
    status: str
    reviewer: str
    content_version: str
    refreshed_at: datetime
    chunks: list[str]


def synthetic_fixture_sources() -> list[FixtureSource]:
    """Fixture rows for seeding the approved-source registry (retrieval-only)."""
    refreshed = datetime(2026, 11, 28, tzinfo=UTC)
    return [
        {
            "source_id": item["source_id"],
            "title": item["title"],
            "publisher": item["publisher"],
            "url": item["url"],
            "license_reference": SYNTHETIC_LICENSE_REFERENCE,
            "approved_uses": ["retrieval"],
            "synthetic": True,
            "status": "approved",
            "reviewer": "synthetic-bootstrap",
            "content_version": SYNTHETIC_CONTENT_VERSION,
            "refreshed_at": refreshed,
            "chunks": item["chunks"],
        }
        for item in _fixture_seed
    ]
