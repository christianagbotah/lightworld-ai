"""DIRECTIVE 009 Task 2: knowledge-engine admin API tests.

The human-review interfaces and the authorized training-dataset export,
exercised through the platform-admin API surface (reviewer identity is
always the authenticated principal, never the request body).
"""
from __future__ import annotations


class TestKnowledgeReviewEndpoints:
    async def test_source_review_workflow(
        self, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        registered = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "ghana-review-test",
                "title": "Ghana Review Test Source",
                "publisher": "publisher",
                "url": "https://ghana-review-test.example.invalid/doc",
                "license_reference": "pending-review",
                "proposed_uses": ["retrieval"],
            },
            headers=platform_admin_headers,
        )
        assert registered.status_code == 201

        # The licensing + commercial-use review refuses training without
        # the commercial-use determination.
        refused = await client.post(
            "/api/v1/admin/sources/ghana-review-test/review",
            json={
                "approved_uses": ["retrieval", "training"],
                "license_reference": "CC-BY-4.0",
                "sector": "taxation",
                "commercial_use_permitted": False,
            },
            headers=platform_admin_headers,
        )
        assert refused.status_code == 400
        assert "commercial-use" in refused.json()["detail"]

        # The full review records sector + commercial-use determination.
        approved = await client.post(
            "/api/v1/admin/sources/ghana-review-test/review",
            json={
                "approved_uses": ["retrieval", "training"],
                "license_reference": "CC-BY-4.0 with training grant",
                "sector": "taxation",
                "commercial_use_permitted": True,
                "commercial_use_rationale": "license permits commercial reuse",
                "decision": "approve",
            },
            headers=platform_admin_headers,
        )
        assert approved.status_code == 200
        payload = approved.json()
        assert payload["sector"] == "taxation"
        assert payload["commercial_use_permitted"] is True
        assert payload["status"] == "approved"

        # Unknown sector refuses (the expanded registry covers the
        # previously requested industries: mining is now VALID).
        bad_sector = await client.post(
            "/api/v1/admin/sources/ghana-review-test/review",
            json={
                "approved_uses": ["retrieval"],
                "license_reference": "CC-BY-4.0",
                "sector": "not-a-sector",
            },
            headers=platform_admin_headers,
        )
        assert bad_sector.status_code == 400

    async def test_content_review_and_export_gates(
        self, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        # A fully reviewed, training-permitted source.
        registered = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "ghana-export-test",
                "title": "Ghana Export Test Source",
                "publisher": "publisher",
                "url": "https://ghana-export-test.example.invalid/doc",
                "license_reference": "CC-BY-4.0",
                "proposed_uses": ["retrieval", "training"],
            },
            headers=platform_admin_headers,
        )
        assert registered.status_code == 201
        reviewed = await client.post(
            "/api/v1/admin/sources/ghana-export-test/review",
            json={
                "approved_uses": ["retrieval", "training"],
                "license_reference": "CC-BY-4.0 with training grant",
                "sector": "healthcare",
                "commercial_use_permitted": True,
                "commercial_use_rationale": "license permits commercial reuse",
                "decision": "approve",
            },
            headers=platform_admin_headers,
        )
        assert reviewed.status_code == 200

        # Ingest a document with enough distinct content.
        ingest = await client.post(
            "/api/v1/admin/ingest",
            json={
                "source_id": "ghana-export-test",
                "kind": "text",
                # ~12k chars of distinct health guidance sentences so
                # the deterministic 1200-char chunker yields >= 10 chunks.
                "content": " ".join(
                    f"Ghana health guidance item {i} reference gh-{i:03d} "
                    f"covers district protocol topic {i} for facilities."
                    for i in range(120)
                ),
            },
            headers=platform_admin_headers,
        )
        assert ingest.status_code == 200, ingest.text

        # Export WITHOUT a content review refuses (human review gate).
        refused = await client.post(
            "/api/v1/admin/knowledge/export-training-dataset",
            json={"source_id": "ghana-export-test", "dataset_id": "gh-export"},
            headers=platform_admin_headers,
        )
        assert refused.status_code == 400
        assert "human review" in refused.json()["detail"]

        # Approving content review for the current version opens export.
        approved_review = await client.post(
            "/api/v1/admin/sources/ghana-export-test/content-review",
            json={"decision": "approved", "notes": "verified provenance"},
            headers=platform_admin_headers,
        )
        assert approved_review.status_code == 201, approved_review.text
        assert approved_review.json()["decision"] == "approved"

        export = await client.post(
            "/api/v1/admin/knowledge/export-training-dataset",
            json={
                "source_id": "ghana-export-test",
                "dataset_id": "ghana-healthcare-export-v1",
            },
            headers=platform_admin_headers,
        )
        assert export.status_code == 200, export.text
        payload = export.json()
        assert payload["dataset_id"] == "ghana-healthcare-export-v1"
        assert payload["dataset_splits_sha256"]
        assert set(payload["splits"]) == {"train", "validation", "test"}

        # The review history lists the human decision.
        history = await client.get(
            "/api/v1/admin/sources/ghana-export-test/content-reviews",
            headers=platform_admin_headers,
        )
        assert history.status_code == 200
        assert any(
            r["decision"] == "approved" for r in history.json()
        )

    async def test_tenant_principal_cannot_review(
        self, client, auth_headers
    ) -> None:  # type: ignore[no-untyped-def]
        refused = await client.post(
            "/api/v1/admin/sources/whatever/review",
            json={"approved_uses": ["retrieval"], "license_reference": "x"},
            headers=auth_headers,
        )
        assert refused.status_code == 403


class TestAcquisitionRefreshEndpoints:
    async def test_due_and_refresh_report_honestly_without_fetcher(
        self, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        """The acquisition worker endpoints: freshness-driven scheduling
        plus one honest beat (the DEFAULT fetcher refuses - no external
        fetching capability is active on this deployment)."""
        registered = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "ghana-acq-test",
                "title": "Ghana Acquisition Test Source",
                "publisher": "publisher",
                "url": "https://ghana-acq-test.example.invalid/doc",
                "license_reference": "pending-review",
                "proposed_uses": ["retrieval"],
            },
            headers=platform_admin_headers,
        )
        assert registered.status_code == 201
        await client.post(
            "/api/v1/admin/sources/ghana-acq-test/review",
            json={
                "approved_uses": ["retrieval"],
                "license_reference": "CC-BY-4.0",
                "sector": "telecoms",
            },
            headers=platform_admin_headers,
        )
        # Never refreshed: the source is DUE.
        due = await client.get(
            "/api/v1/admin/acquisition/due",
            headers=platform_admin_headers,
        )
        assert due.status_code == 200
        due_payload = due.json()
        assert any(
            item["source_id"] == "ghana-acq-test"
            and item["freshness"] == "never refreshed"
            and item["sector"] == "telecoms"
            for item in due_payload
        )

        # One worker beat: the refusing fetcher fails the fetch
        # TERMINALLY (honest reporting; nothing was fetched).
        refresh = await client.post(
            "/api/v1/admin/acquisition/refresh",
            headers=platform_admin_headers,
        )
        assert refresh.status_code == 200, refresh.text
        run = refresh.json()
        assert run["scheduled"] >= 1
        outcome = next(
            o for o in run["outcomes"] if o["source_id"] == "ghana-acq-test"
        )
        assert outcome["status"] == "failed"
        assert "no approved acquisition fetcher is wired" in outcome["detail"]
        assert outcome["attempts_used"] == 1
        assert outcome["pending_human_review"] is False

    async def test_tenant_principal_cannot_run_acquisition(
        self, client, auth_headers
    ) -> None:  # type: ignore[no-untyped-def]
        refused = await client.post(
            "/api/v1/admin/acquisition/refresh",
            headers=auth_headers,
        )
        assert refused.status_code == 403
        refused_due = await client.get(
            "/api/v1/admin/acquisition/due",
            headers=auth_headers,
        )
        assert refused_due.status_code == 403
