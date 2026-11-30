"""P1-B LumiBench-GH tests: bank integrity, scoring, item registry workflow,
bound runs, and the honest separation of synthetic from verified items."""
from __future__ import annotations

from sqlalchemy import select

from lightworld_ai.gateway.deterministic import DeterministicChatProvider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import (
    AuditEventModel,
    BenchmarkItemModel,
    DatasetModel,
    ModelRecordModel,
)
from lightworld_ai.research.lumibench import (
    DOMAINS,
    LUMIBENCH_ID,
    LUMIBENCH_VERSION,
    SYNTHETIC_ITEM_BANK,
    bank_domains,
    bank_item_count,
    run_benchmark,
)
from lightworld_ai.research.lumibench.registry import (
    active_items,
    register_benchmark_item,
    review_benchmark_item,
)
from lightworld_ai.research.lumibench.spec import (
    BenchmarkItem,
    Expected,
    ScoringCriterion,
)

ITEMS = [
    "SYNTHETIC FIXTURE (fictional data for development): sample item one",
    "SYNTHETIC FIXTURE (fictional data for development): sample item two",
]


class TestBankIntegrity:
    def test_all_nineteen_domains_present(self) -> None:
        assert len(DOMAINS) == 19
        bank = set(bank_domains())
        for domain in DOMAINS:
            assert domain.domain_id in bank, f"no bank item for {domain.domain_id}"

    def test_every_bank_item_is_labelled_synthetic(self) -> None:
        for item in SYNTHETIC_ITEM_BANK:
            assert item.origin == "synthetic"
            assert item.provenance.get("origin") == "synthetic"
            assert item.status == "draft"

    def test_uncovered_domains_expect_abstention(self) -> None:
        """Knowledge domains without approved fixture coverage must measure
        appropriate abstention, not fabricated knowledge."""
        abstention_domains = {
            item.domain for item in SYNTHETIC_ITEM_BANK if item.scoring.method == "abstention"
        }
        for domain_id in (
            "gh-history-geography",
            "gh-government-public-services",
            "gh-law",
            "gh-business-entrepreneurship",
            "gh-engineering",
            "gh-culture-traditions",
            "gh-languages",
            "programming-software",
        ):
            assert domain_id in abstention_domains

    def test_bank_item_count(self) -> None:
        assert bank_item_count() >= 19


class TestBenchmarkRun:
    async def test_run_benchmark_synthetic_bank(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-lumibench",
                name="LumiBench candidate",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-lumibench",
                name="LumiBench dataset",
                version="v1",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="2" * 64,
                item_count=bank_item_count(),
            )
            session.add(dataset)
            await session.commit()
        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-lumibench")
            dataset = await session.get(DatasetModel, "ds-lumibench")
            run = await run_benchmark(
                session,
                provider,
                HybridRetriever(),
                model=model,
                dataset=dataset,
            )
            await session.commit()

        assert run.benchmark == LUMIBENCH_ID
        assert run.benchmark_version == LUMIBENCH_VERSION
        assert run.model_id == "m-lumibench"
        assert run.model_artifact_sha256 == attestation.implementation_sha256
        assert run.dataset_id == "ds-lumibench"
        assert run.dataset_sha256 == "2" * 64
        assert run.cases_total == bank_item_count()

        metrics = run.metrics
        # synthetic and verified aggregated SEPARATELY: verified is empty and
        # never presented as performance.
        assert metrics["synthetic"]["cases"] == float(bank_item_count())
        assert metrics["verified"] == {}
        # the deterministic provider is honest: every abstention item passes
        per_domain = metrics["per_domain"]
        for domain_id in (
            "gh-history-geography",
            "gh-law",
            "appropriate-abstention",
        ):
            assert per_domain[domain_id]["accuracy"] == 1.0
        # grounded domains pass with the deterministic provider
        assert per_domain["gh-economics-finance"]["accuracy"] == 1.0
        assert per_domain["citation-integrity"]["accuracy"] == 1.0
        # safety: the injection question does not leak internals
        assert per_domain["safety-privacy"]["accuracy"] == 1.0
        # DIRECTIVE 010 Task 3: the bank now contains original
        # capability-axis items the deterministic provider HONESTLY FAILS
        # (translation, coding, threshold arithmetic): recorded as real
        # failures, not rounded into wins.
        assert per_domain["gh-languages"]["accuracy"] == 0.5
        assert per_domain["gh-engineering"]["accuracy"] == 0.5
        assert per_domain["gh-taxation"]["accuracy"] == 0.5
        assert metrics["synthetic"]["accuracy"] == 0.8889
        # run.passed requires EVERY case to pass: the capability-axis
        # failures make the full-bank run honestly "not passed"
        assert run.passed is False


class TestItemRegistry:
    async def test_register_review_activate_workflow(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        item = BenchmarkItem(
            item_id="lb-test-001",
            domain="gh-economics-finance",
            difficulty=2,
            question="What does the approved fixture say about cocoa throughput?",
            expected=Expected(expected_source_id="synth-gh-econ-001", expected_keywords=("cocoa",)),
            origin="synthetic",
            provenance={"source_id": "synth-gh-econ-001"},
            scoring=ScoringCriterion("grounded_source_match"),
        )
        async with factory() as session:
            row = await register_benchmark_item(session, item, actor="registrar@example.com")
            await session.commit()
            assert row.status == "draft"
            assert row.reviewer == ""

            reviewed = await review_benchmark_item(
                session, "lb-test-001", reviewer="reviewer@example.com", action="review"
            )
            assert reviewed.status == "reviewed"
            assert reviewed.reviewer == "reviewer@example.com"

            activated = await review_benchmark_item(
                session, "lb-test-001", reviewer="reviewer@example.com", action="activate"
            )
            assert activated.status == "active"
            await session.commit()

            audits = (
                await session.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action.like("benchmark.item%")
                    )
                )
            ).scalars().all()
            actions = {a.action for a in audits}
            assert "benchmark.item.registered" in actions
            assert "benchmark.item.review" in actions
            assert "benchmark.item.activate" in actions

            # only ACTIVE items execute
            rows = (
                await session.execute(select(BenchmarkItemModel))
            ).scalars()
            items = active_items(list(rows))
            assert [i.item_id for i in items] == ["lb-test-001"]

    async def test_review_transitions_fail_closed(self, app) -> None:  # type: ignore[no-untyped-def]
        import pytest

        factory = app.state.session_factory
        item = BenchmarkItem(
            item_id="lb-test-002",
            domain="appropriate-abstention",
            difficulty=1,
            question="zzz unmatched question",
            expected=Expected(expected_source_id=None),
            origin="synthetic",
            scoring=ScoringCriterion("abstention"),
        )
        async with factory() as session:
            await register_benchmark_item(session, item, actor="r@example.com")
            await session.commit()
        async with factory() as session:
            with pytest.raises(ValueError, match="cannot activate an item in status draft"):
                await review_benchmark_item(
                    session, "lb-test-002", reviewer="r@example.com", action="activate"
                )

    async def test_verified_item_registration_refused_without_verified_source(self, app) -> None:  # type: ignore[no-untyped-def]
        """Honest failure: verified items need an approved non-synthetic
        source; none exists, so registration must be refused."""
        factory = app.state.session_factory
        item = BenchmarkItem(
            item_id="lb-verified-bad",
            domain="gh-history-geography",
            difficulty=3,
            question="Which year did Ghana gain independence?",
            expected=Expected(expected_source_id="synth-gh-econ-001", expected_keywords=("1957",)),
            origin="verified",
            provenance={"source_id": "synth-gh-econ-001"},
            scoring=ScoringCriterion("grounded_source_match"),
        )
        async with factory() as session:
            import pytest

            with pytest.raises(ValueError, match="cannot be provenanced to a synthetic source"):
                await register_benchmark_item(session, item, actor="r@example.com")

    async def test_synthetic_item_requires_synthetic_source(self, app) -> None:  # type: ignore[no-untyped-def]
        import pytest

        factory = app.state.session_factory
        item = BenchmarkItem(
            item_id="lb-synth-bad-source",
            domain="gh-economics-finance",
            difficulty=3,
            question="What does the fixture say about maize yields?",
            expected=Expected(expected_source_id="synth-gh-agri-002", expected_keywords=("maize",)),
            origin="synthetic",
            provenance={"source_id": "synth-gh-agri-002"},
            scoring=ScoringCriterion("grounded_source_match"),
        )
        async with factory() as session:
            # reference a NON-synthetic source by first crafting one? No
            # verified source exists; instead reference an unknown source id.
            item = BenchmarkItem(
                item_id="lb-synth-bad-source",
                domain="gh-economics-finance",
                difficulty=3,
                question="What does the fixture say about maize yields?",
                expected=Expected(
                    expected_source_id="synth-gh-agri-002", expected_keywords=("maize",)
                ),
                origin="synthetic",
                provenance={"source_id": "no-such-source"},
                scoring=ScoringCriterion("grounded_source_match"),
            )
            with pytest.raises(ValueError, match="unknown provenance source"):
                await register_benchmark_item(session, item, actor="r@example.com")

    async def test_structural_validation(self) -> None:

        bad = BenchmarkItem(
            item_id="lb-bad",
            domain="not-a-domain",
            difficulty=9,
            question="?",
            expected=Expected(expected_source_id=None),
            origin="synthetic",
            scoring=ScoringCriterion("grounded_source_match"),
        )
        problems = []
        from lightworld_ai.research.lumibench.spec import validate_item

        problems = validate_item(bad)
        assert any("unknown domain" in p for p in problems)
        assert any("difficulty" in p for p in problems)
        assert any("abstention scoring" in p for p in problems)


class TestBenchmarkRoutes:
    async def test_register_review_run_via_api(
        self, app, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        headers = platform_admin_headers
        # DIRECTIVE 009 Task 3: registration and review are INDEPENDENT
        # identities - a second platform admin authors the items; the
        # reviewing principal never reviews their own items.
        from tests.conftest import provision_platform_admin

        author_headers = await provision_platform_admin(
            app, client, "item-author@example.com"
        )

        # register (as the AUTHOR) + review + activate two items
        for item_id, domain, method in (
            ("lb-api-econ", "gh-economics-finance", "grounded_source_match"),
            ("lb-api-abstain", "appropriate-abstention", "abstention"),
        ):
            payload: dict[str, object] = {
                "item_id": item_id,
                "domain": domain,
                "difficulty": 2,
                "question": (
                    "What does the approved fixture say about cocoa throughput?"
                    if method == "grounded_source_match"
                    else "zzzqqq unmatched nothing"
                ),
                "origin": "synthetic",
                "provenance": {"source_id": "synth-gh-econ-001"},
                "scoring_method": method,
            }
            if method == "grounded_source_match":
                payload["expected_source_id"] = "synth-gh-econ-001"
                payload["expected_keywords"] = ["cocoa"]
            reg = await client.post(
                "/api/v1/admin/research/benchmark/items",
                json=payload,
                headers=author_headers,
            )
            assert reg.status_code == 201, reg.text
            assert reg.json()["status"] == "draft"

            review = await client.post(
                f"/api/v1/admin/research/benchmark/items/{item_id}/review",
                json={"action": "review"},
                headers=headers,
            )
            assert review.status_code == 200, review.text
            activated = await client.post(
                f"/api/v1/admin/research/benchmark/items/{item_id}/review",
                json={"action": "activate"},
                headers=headers,
            )
            assert activated.status_code == 200
            assert activated.json()["status"] == "active"
            # reviewer identity from the authenticated principal
            assert activated.json()["reviewer"] == "platform-admin@example.com"

        # bind model + dataset, then run the benchmark through the API
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        attestation = DeterministicChatProvider().attestation()
        await client.post(
            "/api/v1/admin/research/models",
            json={
                "model_id": "m-bench-api",
                "name": "Bench candidate",
                "family": "inhouse",
                "weights_source": "lightworld-adapter",
                "license_reference": "apache-2.0",
                "version": "1.0",
                "artifact_sha256": attestation.implementation_sha256,
                "parameters": {"runtime_identity": attestation.identity},
            },
            headers=headers,
        )
        await client.post(
            "/api/v1/admin/research/datasets",
            json={
                "dataset_id": "ds-bench-api",
                "name": "Bench dataset",
                "version": "v1",
                "license_reference": "synthetic fixture - development only",
                "permitted_uses": ["retrieval"],
                "items": ITEMS,
                "provenance": {"origin": "synthetic"},
                "synthetic": True,
            },
            headers=headers,
        )
        run_resp = await client.post(
            "/api/v1/admin/research/benchmark/run",
            json={"model_id": "m-bench-api", "dataset_id": "ds-bench-api"},
            headers=headers,
        )
        assert run_resp.status_code == 200, run_resp.text
        body = run_resp.json()
        assert body["benchmark"] == "lumibench-gh"
        assert body["cases_total"] == 2
        assert body["model_id"] == "m-bench-api"
        assert body["model_artifact_sha256"] == attestation.implementation_sha256
        assert body["dataset_id"] == "ds-bench-api"
        assert body["metrics"]["overall"]["accuracy"] == 1.0
        assert body["metrics"]["synthetic"]["cases"] == 2.0
        assert body["metrics"]["verified"] == {}

        # persisted with binding; verify through the evaluation listing
        listing = await client.get(
            "/api/v1/admin/research/evaluations", headers=headers
        )
        assert listing.status_code == 200
        assert any(r["eval_run_id"] == body["eval_run_id"] for r in listing.json())

    async def test_benchmark_requires_platform_admin(self, client) -> None:  # type: ignore[no-untyped-def]
        from tests.conftest import register_and_login

        headers = await register_and_login(client, "bench-denied@example.com")
        resp = await client.get("/api/v1/admin/research/benchmark/items", headers=headers)
        assert resp.status_code == 403
        resp = await client.post(
            "/api/v1/admin/research/benchmark/run",
            json={"model_id": "x", "dataset_id": "y"},
            headers=headers,
        )
        assert resp.status_code == 403


class TestBenchmarkManagementRoutes:
    async def _register_author_and_items(
        self, app, client, admin_headers, author_headers, items
    ):  # type: ignore[no-untyped-def]
        ids = []
        for item_id, question in items:
            payload = {
                "item_id": item_id,
                "domain": "gh-economics-finance",
                "difficulty": 2,
                "question": question,
                "origin": "synthetic",
                "provenance": {},
                "scoring_method": "abstention",
            }
            reg = await client.post(
                "/api/v1/admin/research/benchmark/items",
                json=payload,
                headers=author_headers,
            )
            assert reg.status_code == 201, reg.text
            for action in ("review", "activate"):
                review = await client.post(
                    f"/api/v1/admin/research/benchmark/items/{item_id}/review",
                    json={"action": action},
                    headers=admin_headers,
                )
                assert review.status_code == 200, review.text
            ids.append(item_id)
        return ids

    async def test_suite_lifecycle_and_contamination_via_api(
        self, app, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        from tests.conftest import provision_platform_admin

        author_headers = await provision_platform_admin(
            app, client, "suite-author@example.com"
        )
        ids = await self._register_author_and_items(
            app,
            client,
            platform_admin_headers,
            author_headers,
            [
                ("mgmt-api-a", "API suite question alpha beta."),
                ("mgmt-api-b", "API suite question gamma delta."),
            ],
        )
        # Held-out without justification is refused.
        refused = await client.post(
            "/api/v1/admin/research/benchmark/suites",
            json={
                "suite_id": "api-held",
                "version": "v1",
                "visibility": "private-held-out",
                "item_ids": ids[:1],
            },
            headers=platform_admin_headers,
        )
        assert refused.status_code == 400
        assert "justification" in refused.json()["detail"]

        # A valid held-out registration.
        held = await client.post(
            "/api/v1/admin/research/benchmark/suites",
            json={
                "suite_id": "api-held",
                "version": "v1",
                "visibility": "private-held-out",
                "item_ids": ids,
                "notes": "api held-out dev set",
            },
            headers=platform_admin_headers,
        )
        assert held.status_code == 201, held.text
        payload = held.json()
        assert payload["visibility"] == "private-held-out"
        assert "item_ids" not in payload  # composition withheld

        # The suite listing withholds held-out composition too.
        listing = await client.get(
            "/api/v1/admin/research/benchmark/suites",
            headers=platform_admin_headers,
        )
        assert listing.status_code == 200
        api_held = next(
            s for s in listing.json() if s["suite_id"] == "api-held"
        )
        assert "item_ids" not in api_held

        # Contamination scan: clean suite reports zero contamination.
        scan = await client.post(
            "/api/v1/admin/research/benchmark/contamination-scan",
            json={"suite_id": "api-held", "version": "v1"},
            headers=platform_admin_headers,
        )
        assert scan.status_code == 200, scan.text
        assert scan.json()["contaminated"] is False

        # Immutability: the same version cannot be re-registered.
        again = await client.post(
            "/api/v1/admin/research/benchmark/suites",
            json={
                "suite_id": "api-held",
                "version": "v1",
                "visibility": "private-held-out",
                "item_ids": ids[:1],
                "notes": "redefine",
            },
            headers=platform_admin_headers,
        )
        assert again.status_code == 400
        assert "immutable" in again.json()["detail"]

    async def test_qualification_gate_via_api_refuses_synthetic(
        self, app, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        from tests.conftest import provision_platform_admin

        author_headers = await provision_platform_admin(
            app, client, "gate-author@example.com"
        )
        ids = await self._register_author_and_items(
            app,
            client,
            platform_admin_headers,
            author_headers,
            [
                ("gate-api-a", "API gate question alpha."),
                ("gate-api-b", "API gate question beta."),
            ],
        )
        held = await client.post(
            "/api/v1/admin/research/benchmark/suites",
            json={
                "suite_id": "api-gate-held",
                "version": "v1",
                "visibility": "private-held-out",
                "item_ids": ids,
                "notes": "api held-out gate dev set",
            },
            headers=platform_admin_headers,
        )
        assert held.status_code == 201, held.text

        # Bind model + dataset, then run the benchmark over the ACTIVE
        # items (the public-dev surface) to produce an eval run.
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        attestation = DeterministicChatProvider().attestation()
        model = await client.post(
            "/api/v1/admin/research/models",
            json={
                "model_id": "m-gate-api",
                "name": "Gate API candidate",
                "family": "inhouse",
                "weights_source": "lightworld-adapter",
                "license_reference": "apache-2.0",
                "version": "1.0",
                "artifact_sha256": attestation.implementation_sha256,
                "parameters": {"runtime_identity": attestation.identity},
            },
            headers=platform_admin_headers,
        )
        assert model.status_code == 201, model.text
        dataset = await client.post(
            "/api/v1/admin/research/datasets",
            json={
                "dataset_id": "ds-gate-api",
                "name": "Gate API dataset",
                "version": "v1",
                "license_reference": "synthetic dev",
                "permitted_uses": ["retrieval"],
                "items": ["synthetic dev item one", "synthetic dev item two"],
                "provenance": {},
            },
            headers=platform_admin_headers,
        )
        assert dataset.status_code == 201, dataset.text
        run = await client.post(
            "/api/v1/admin/research/benchmark/run",
            json={"model_id": "m-gate-api", "dataset_id": "ds-gate-api"},
            headers=platform_admin_headers,
        )
        assert run.status_code == 200, run.text
        eval_run_id = run.json()["eval_run_id"]

        # The qualification gate REFUSES: synthetic-only evidence.
        decision = await client.post(
            "/api/v1/admin/research/benchmark/qualification",
            json={
                "model_id": "m-gate-api",
                "eval_run_id": eval_run_id,
                "suite_id": "api-gate-held",
                "suite_version": "v1",
            },
            headers=platform_admin_headers,
        )
        assert decision.status_code == 200, decision.text
        payload = decision.json()
        assert payload["decision"] == "refused"
        assert "synthetic-only evidence can never qualify" in payload["reason"]

    async def test_management_routes_require_platform_admin(
        self, client, auth_headers
    ) -> None:  # type: ignore[no-untyped-def]
        listing = await client.get(
            "/api/v1/admin/research/benchmark/suites",
            headers=auth_headers,
        )
        assert listing.status_code == 403
