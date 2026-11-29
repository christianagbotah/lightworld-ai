"""DIRECTIVE 007 Task 4: Lumi Research workflow regressions.

Covers:
  * research sessions and collections (tenant-scoped CRUD, isolation);
  * source discovery: the approved-registry adapter is REAL (finds seeded
    synthetic fixtures), external web discovery refuses honestly;
  * credibility metadata validation (tier/verification coherence);
  * citation management (deterministic formatting, stable keys);
  * evidence comparison with CONFLICT detection (deterministic);
  * report assembly + markdown export with the no-model-prose contract;
  * source freshness labels.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from tests.conftest import register_and_login

from lightworld_ai.research.workflow import (
    ClaimRecord,
    DiscoveryUnavailable,
    ExternalWebDiscoveryAdapter,
    compare_evidence,
    format_citation,
    freshness_label,
    validate_credibility,
)


async def _make_session(
    client: AsyncClient, headers: dict, title: str = "Cocoa pricing research"
) -> dict:
    response = await client.post(
        "/api/v1/research/sessions",
        json={"title": title, "topic": "cocoa"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestSessionsAndCollections:
    async def test_create_and_list(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "rw-1@example.com")
        session_row = await _make_session(client, headers)
        listed = await client.get("/api/v1/research/sessions", headers=headers)
        assert [s["session_id"] for s in listed.json()] == [session_row["session_id"]]

        collection = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/collections",
            json={"title": "Primary evidence", "description": "Tier-1 only"},
            headers=headers,
        )
        assert collection.status_code == 201, collection.text
        assert collection.json()["session_id"] == session_row["session_id"]

    async def test_tenant_isolation(self, client: AsyncClient) -> None:
        owner = await register_and_login(client, "rw-owner@example.com")
        session_row = await _make_session(client, owner)
        intruder = await register_and_login(client, "rw-intruder@example.com")
        collection = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/collections",
            json={"title": "hijack"},
            headers=intruder,
        )
        assert collection.status_code == 404
        sources = await client.get(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            headers=intruder,
        )
        assert sources.status_code == 404


class TestDiscovery:
    async def test_registry_adapter_is_real(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "rw-2@example.com")
        session_row = await _make_session(client, headers, "Fixture discovery")
        result = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/discover",
            json={"query": "economic indicators inflation", "limit": 5},
            headers=headers,
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["results"], "seeded approved fixtures must be discoverable"
        first = body["results"][0]
        assert "SYNTHETIC FIXTURE" in first["title"]
        assert first["adapter"] == "approved-registry-v1"
        assert "not verified Ghanaian data" in first["notes"]
        # Nothing was auto-imported.
        sources = await client.get(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            headers=headers,
        )
        assert sources.json()["sources"] == []

    async def test_external_discovery_refuses_honestly(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "rw-3@example.com")
        session_row = await _make_session(client, headers, "Web discovery")
        result = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/discover",
            json={"query": "anything"},
            headers=headers,
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["results"] == []
        assert body["unavailable_adapters"], "external adapter must be listed as unavailable"
        assert "no verified search provider" in body["unavailable_adapters"][0]

    async def test_external_adapter_never_fabricates(self) -> None:
        adapter = ExternalWebDiscoveryAdapter(
            search_url="http://search.example", verified=False
        )
        with pytest.raises(DiscoveryUnavailable):
            await adapter.discover("ghana cocoa prices")


class TestCredibilityAndCitations:
    async def test_credibility_validation(self) -> None:
        ok, _ = validate_credibility("primary", True, "publisher registry checked")
        assert ok
        bad_tier, _reason = validate_credibility("legendary", False, "")
        assert not bad_tier
        incoherent, reason2 = validate_credibility("unverified", True, "note")
        assert not incoherent
        assert "unverified" in reason2
        no_notes, _reason3 = validate_credibility("secondary", True, "")
        assert not no_notes

    async def test_source_record_and_credibility_update(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "rw-4@example.com")
        session_row = await _make_session(client, headers)
        source = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            json={
                "title": "Ghana Cocoa Board annual report",
                "publisher": "COCOBOD",
                "url": "https://example.org/cocobod-2024",
                "credibility_tier": "primary",
                "credibility_verified": True,
                "credibility_notes": "publisher registry cross-check",
            },
            headers=headers,
        )
        assert source.status_code == 201, source.text
        source_id = source.json()["source_id"]

        # Incoherent credibility update refuses.
        bad = await client.patch(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources/{source_id}",
            json={"credibility_tier": "unverified", "credibility_verified": True},
            headers=headers,
        )
        assert bad.status_code == 400

        good = await client.patch(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources/{source_id}",
            json={
                "credibility_tier": "secondary",
                "credibility_verified": True,
                "credibility_notes": "archive copy verified",
            },
            headers=headers,
        )
        assert good.status_code == 200, good.text

        sources = await client.get(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            headers=headers,
        )
        first = sources.json()["sources"][0]
        assert first["freshness"] == "fresh"

    async def test_citation_formatting_is_deterministic(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "rw-5@example.com")
        session_row = await _make_session(client, headers)
        source = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            json={
                "title": "Sample agricultural extension notes",
                "publisher": "Lightworld fixture",
                "credibility_tier": "secondary",
            },
            headers=headers,
        )
        source_id = source.json()["source_id"]
        citation = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/citations",
            json={"source_id": source_id, "excerpt": "sample quote"},
            headers=headers,
        )
        body = citation.json()
        assert body["citation_key"] == "[S1]"
        assert body["formatted"].startswith("Lightworld fixture (")
        assert "Retrieved" in body["formatted"]

        second = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/citations",
            json={"source_id": source_id},
            headers=headers,
        )
        assert second.json()["citation_key"] == "[S2]"


class TestEvidenceComparison:
    def test_conflicting_evidence_detected(self) -> None:
        result = compare_evidence(
            [
                ClaimRecord("cocoa price", "src-1", "GHS 12,400 per tonne"),
                ClaimRecord("Cocoa Price", "src-2", "GHS 13,100 per tonne"),
                ClaimRecord("export volume", "src-1", "1.2m tonnes"),
            ]
        )
        assert result["statements_compared"] == 2
        assert len(result["conflicts"]) == 1
        conflict = result["conflicts"][0]
        assert conflict["statement"] == "cocoa price"
        assert {p["value"] for p in conflict["positions"]} == {
            "GHS 12,400 per tonne",
            "GHS 13,100 per tonne",
        }
        assert len(result["agreements"]) == 1

    async def test_compare_endpoint(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "rw-6@example.com")
        session_row = await _make_session(client, headers)
        result = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/evidence/compare",
            json={
                "claims": [
                    {"statement": "inflation rate", "source_ref": "S1", "value": "42.1%"},
                    {"statement": "inflation rate", "source_ref": "S2", "value": "41.0%"},
                ]
            },
            headers=headers,
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["method"] == "deterministic-evidence-comparison-v1"
        assert len(body["conflicts"]) == 1
        assert "never resolved by a model" in body["note"]


class TestReports:
    async def test_report_assembly_and_markdown_export(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "rw-7@example.com")
        session_row = await _make_session(client, headers, "Export test")
        source = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/sources",
            json={
                "title": "Fixture source",
                "publisher": "Lightworld",
                "credibility_tier": "primary",
                "credibility_verified": True,
                "credibility_notes": "fixture",
            },
            headers=headers,
        )
        source_id = source.json()["source_id"]
        await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/citations",
            json={"source_id": source_id},
            headers=headers,
        )
        report = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/reports",
            json={
                "title": "Cocoa pricing evidence review",
                "sections": [
                    {
                        "title": "Findings",
                        "text": "Operator-authored analysis of the evidence.",
                    }
                ],
            },
            headers=headers,
        )
        assert report.status_code == 201, report.text
        body = report.json()
        assert body["report"]["assembly_method"] == "deterministic-inventory-v1"
        assert body["report"]["evidence_summary"]["source_count"] == 1

        exported = await client.get(
            f"/api/v1/research/sessions/{session_row['session_id']}"
            f"/reports/{body['report_id']}/export?format=markdown",
            headers=headers,
        )
        content = exported.json()["content"]
        assert content.startswith("# Cocoa pricing evidence review")
        assert "## Findings" in content
        assert "Fixture source" in content
        assert "No model-generated prose" in content

    async def test_report_isolation(self, client: AsyncClient) -> None:
        owner = await register_and_login(client, "rw-8@example.com")
        session_row = await _make_session(client, owner, "Isolated report")
        report = await client.post(
            f"/api/v1/research/sessions/{session_row['session_id']}/reports",
            json={"title": "T", "sections": [{"title": "S", "text": "B"}]},
            headers=owner,
        )
        report_id = report.json()["report_id"]
        intruder = await register_and_login(client, "rw-9@example.com")
        stolen = await client.get(
            f"/api/v1/research/sessions/{session_row['session_id']}"
            f"/reports/{report_id}/export?format=markdown",
            headers=intruder,
        )
        assert stolen.status_code == 404


class TestFreshness:
    def test_freshness_labels(self) -> None:
        now = datetime.now(UTC)
        assert freshness_label(now - timedelta(days=10)) == "fresh"
        assert freshness_label(now - timedelta(days=500)) == "stale"
        assert freshness_label(now - timedelta(days=900)) == "archived"

    def test_citation_formatter(self) -> None:
        published = datetime(2024, 3, 1, tzinfo=UTC)
        retrieved = datetime(2026, 11, 30, tzinfo=UTC)
        text = format_citation(
            title="Annual report",
            publisher="COCOBOD",
            url="https://example.org/r",
            published_at=published,
            retrieved_at=retrieved,
            license_reference="CC-BY-4.0",
        )
        assert text.startswith("COCOBOD (2024). Annual report.")
        assert "https://example.org/r" in text
        assert "(CC-BY-4.0)" in text
        assert "Retrieved November 30, 2026" in text
