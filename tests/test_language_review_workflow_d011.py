"""DIRECTIVE 011 Task 3: the Ghanaian-language native-speaker review
workflow (docs/research/LANGUAGE_EVALUATION_PROTOCOL.md implemented).

Every protocol rule is pinned by a regression:

* §3.1 recruitment: consent + compensation agreed BEFORE review work,
  per-language registration, named/pseudonymous choice recorded.
* §3.2 review: all five tasks (fluency/correctness/difficulty/sensitivity/
  rights) with explicit verdicts + reasons; two-reviewer agreement with
  third-reviewer resolution for disagreements.
* §3.3 the append-only JSONL review log lives OUTSIDE the public repo
  (paths inside a GitHub-cloned repo tree are refused); corrections are
  new entries, never edits; aggregate stats only.
* §5 corpus items: stable ids, coverage categories, difficulty labels,
  provenance blocks and the rights gate (empty approved_uses is
  unverified and unscoreable); engineering fixtures and synthetic items
  never claim source provenance and never yield capability.
* §6 honest status: per-language workflow status records the GENUINE
  blockers (no reviewer panel, no items, rights unverified,
  unresolved disagreements) as data.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from lightworld_ai.languages.registry import language_for
from lightworld_ai.languages.review_workflow import (
    COVERAGE_CATEGORIES,
    ORIGIN_ENGINEERING,
    ORIGIN_NATIVE_REVIEWED,
    ORIGIN_SYNTHETIC,
    REVIEW_TASKS,
    ReviewLog,
    ReviewWorkflowError,
    build_corpus_item,
    decision_is_accept,
    ensure_confidential_path,
    item_is_scoreable,
    record_item_decision,
    register_reviewer,
    reviewer_agreement,
    workflow_status_for_language,
)


def _reviewer(language: str = "tw", reviewer_id: str = "rev-001"):
    return register_reviewer(
        reviewer_id=reviewer_id,
        language=language,
        region_or_dialect="Akuapem",
        years_of_literacy=20,
        identity_mode="pseudonymous",
        consent_text_version="consent-v1",
        compensation_rate="GH¢ 80/hour",
        compensation_scope="per-item review",
        compensation_method="bank transfer",
    )


def _accepted_checks() -> dict[str, tuple[str, str]]:
    return {task: ("accept", "ok") for task in REVIEW_TASKS}


def _rejected_checks() -> dict[str, tuple[str, str]]:
    return {task: ("reject", "not right") for task in REVIEW_TASKS}


class TestReviewerRecruitment:
    def test_registration_records_consent_and_compensation(self) -> None:
        profile = _reviewer()
        assert profile.consent_recorded
        assert profile.compensation_agreed
        assert profile.language == "tw"
        assert profile.identity_mode == "pseudonymous"

    def test_unknown_language_refused(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            register_reviewer(
                reviewer_id="rev-x",
                language="xx",
                region_or_dialect="nowhere",
                years_of_literacy=5,
                identity_mode="named",
                consent_text_version="v1",
                compensation_rate="0",
                compensation_scope="none",
                compensation_method="none",
            )

    def test_compensation_must_be_agreed_before_review(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            register_reviewer(
                reviewer_id="rev-002",
                language="ee",
                region_or_dialect="Anlo",
                years_of_literacy=10,
                identity_mode="named",
                consent_text_version="v1",
                compensation_rate="",
                compensation_scope="",
                compensation_method="mobile money",
            )

    def test_public_projection_leaks_nothing_sensitive(self) -> None:
        public = _reviewer().to_public_dict()
        assert "compensation_rate" not in public
        assert "region_or_dialect" not in public


class TestItemReviewDecisions:
    def test_all_five_tasks_required(self) -> None:
        partial = {task: ("accept", "ok") for task in REVIEW_TASKS[:-1]}
        with pytest.raises(ReviewWorkflowError):
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=partial,
            )

    def test_reason_strings_are_mandatory(self) -> None:
        checks = {task: ("accept", "") for task in REVIEW_TASKS}
        with pytest.raises(ReviewWorkflowError):
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=checks,
            )

    def test_accept_only_when_every_check_accepts(self) -> None:
        accepted = record_item_decision(
            item_id="tw-everyday-commerce-1",
            language="tw",
            reviewer_id="rev-001",
            check_inputs=_accepted_checks(),
        )
        assert decision_is_accept(accepted)
        mixed = dict(_accepted_checks())
        mixed["sensitivity"] = ("revise", "remove a sacred reference")
        assert not decision_is_accept(
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=mixed,
            )
        )


class TestAppendOnlyReviewLog:
    def test_log_is_append_only_and_roundtrips(self, tmp_path: Path) -> None:
        log = ReviewLog(tmp_path / "reviews" / "2026-12-tw.jsonl")
        first = record_item_decision(
            item_id="tw-everyday-commerce-1",
            language="tw",
            reviewer_id="rev-001",
            check_inputs=_accepted_checks(),
        )
        second = record_item_decision(
            item_id="tw-everyday-commerce-1",
            language="tw",
            reviewer_id="rev-002",
            check_inputs=_rejected_checks(),
            correction_of="rev-001",
        )
        log.append(first)
        log.append(second)
        entries = log.entries()
        assert [e.reviewer_id for e in entries] == ["rev-001", "rev-002"]
        assert entries[-1].correction_of == "rev-001"

    def test_public_repository_tree_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A directory that looks like the public GitHub clone (a .git
        # config with a github.com origin) must never host review content.
        repo = tmp_path / "lightworld-ai"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git" / "config").write_text(
            "[remote \"origin\"]\n"
            "\turl = https://github.com/christianagbotah/lightworld-ai.git\n"
        )
        with pytest.raises(ReviewWorkflowError):
            ReviewLog(repo / "reviews" / "2026-12-tw.jsonl")

    def test_non_git_path_is_allowed(self, tmp_path: Path) -> None:
        resolved = ensure_confidential_path(tmp_path / "conf" / "log.jsonl")
        assert str(resolved).startswith(str(tmp_path.resolve()))

    def test_stats_are_aggregate_only(self, tmp_path: Path) -> None:
        log = ReviewLog(tmp_path / "stats-tw.jsonl")
        log.append(
            record_item_decision(
                item_id="tw-civic-information-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=_accepted_checks(),
            )
        )
        log.append(
            record_item_decision(
                item_id="tw-civic-information-2",
                language="tw",
                reviewer_id="rev-002",
                check_inputs=_rejected_checks(),
            )
        )
        stats = log.stats()
        assert stats["entries"] == 2
        per_language = stats["per_language"]["tw"]
        assert per_language["decisions"] == 2
        assert per_language["accepted"] == 1


class TestReviewerAgreement:
    def test_two_reviewers_disagreement_needs_third_reviewer(self) -> None:
        decisions = [
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=_accepted_checks(),
            ),
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-002",
                check_inputs=_rejected_checks(),
            ),
        ]
        report = reviewer_agreement(decisions)
        assert report["tw-everyday-commerce-1"]["status"] == (
            "disagreement-needs-third-reviewer"
        )

    def test_single_reviewer_is_insufficient(self) -> None:
        decisions = [
            record_item_decision(
                item_id="tw-everyday-commerce-1",
                language="tw",
                reviewer_id="rev-001",
                check_inputs=_accepted_checks(),
            )
        ]
        report = reviewer_agreement(decisions)
        assert report["tw-everyday-commerce-1"]["status"] == (
            "insufficient_reviewers"
        )

    def test_agreement_when_both_accept(self) -> None:
        decisions = [
            record_item_decision(
                item_id="ee-conversational-1",
                language="ee",
                reviewer_id="rev-001",
                check_inputs=_accepted_checks(),
            ),
            record_item_decision(
                item_id="ee-conversational-1",
                language="ee",
                reviewer_id="rev-002",
                check_inputs=_accepted_checks(),
            ),
        ]
        report = reviewer_agreement(decisions)
        assert report["ee-conversational-1"]["status"] == "agreed-accepted"


def _native_item(language: str, item_id: str, **overrides: object):
    kwargs: dict[str, object] = {
        "item_id": item_id,
        "language": language,
        "category": "everyday-commerce",
        "difficulty": "suitable",
        "origin": ORIGIN_NATIVE_REVIEWED,
        "reviewer_id": "rev-001",
        "reviewed_at": "2026-12-01",
        "approved_uses": ("evaluation",),
    }
    kwargs.update(overrides)
    return build_corpus_item(**kwargs)


class TestCorpusItemConstruction:
    def test_stable_id_and_category_validated(self) -> None:
        item = _native_item("tw", "tw-everyday-commerce-1")
        assert item.category in COVERAGE_CATEGORIES
        assert item.difficulty == "suitable"

    def test_wrong_language_prefix_refused(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            _native_item("ee", "tw-everyday-commerce-1")

    def test_unknown_category_refused(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            _native_item("tw", "tw-poetry-1", category="poetry")

    def test_unknown_difficulty_refused(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            _native_item("tw", "tw-everyday-commerce-1", difficulty="hard")

    def test_sourced_items_require_full_rights_block(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            _native_item(
                "tw",
                "tw-civic-information-2",
                approved_uses=(),
                source_url="https://example.org/doc",
                source_publisher="Example",
            )

    def test_engineering_fixtures_cannot_claim_provenance(self) -> None:
        with pytest.raises(ReviewWorkflowError):
            build_corpus_item(
                item_id="tw-everyday-commerce-9",
                language="tw",
                category="everyday-commerce",
                difficulty="trivial",
                origin=ORIGIN_ENGINEERING,
                reviewer_id="",
                reviewed_at="",
                source_url="https://example.org/doc",
                source_license="CC-BY-4.0",
            )

    def test_rights_gate_unverified_items_are_unscoreable(self) -> None:
        unverified = _native_item("tw", "tw-civic-information-3", approved_uses=())
        verified = _native_item("tw", "tw-civic-information-4")
        assert not item_is_scoreable(unverified)
        assert item_is_scoreable(verified)

    def test_engineering_and_synthetic_never_scoreable(self) -> None:
        fixture = build_corpus_item(
            item_id="tw-everyday-commerce-5",
            language="tw",
            category="everyday-commerce",
            difficulty="trivial",
            origin=ORIGIN_ENGINEERING,
            reviewer_id="",
            reviewed_at="",
        )
        synthetic = build_corpus_item(
            item_id="tw-everyday-commerce-6",
            language="tw",
            category="everyday-commerce",
            difficulty="trivial",
            origin=ORIGIN_SYNTHETIC,
            reviewer_id="",
            reviewed_at="",
        )
        assert not item_is_scoreable(fixture)
        assert not item_is_scoreable(synthetic)


class TestWorkflowStatusRecordsGenuineBlockers:
    def test_no_reviewer_no_items_records_both_blockers(self) -> None:
        status = workflow_status_for_language(language_for("gaa"))
        blockers = {b.blocker for b in status.blockers}
        assert "reviewer-panel-not-recruited" in blockers
        assert "no-evaluation-items" in blockers
        assert status.to_dict()["capability_claimed"] is False

    def test_all_five_languages_have_recorded_blockers(self) -> None:
        from lightworld_ai.languages.review_workflow import PRIORITY_LANGUAGES

        for code in PRIORITY_LANGUAGES:
            status = workflow_status_for_language(language_for(code))
            assert status.blockers, f"{code} must record its genuine blockers"
            assert status.to_dict()["capability_claimed"] is False

    def test_engineering_fixture_items_do_not_unlock_capability(self) -> None:
        fixture = build_corpus_item(
            item_id="fat-everyday-commerce-1",
            language="fat",
            category="everyday-commerce",
            difficulty="trivial",
            origin=ORIGIN_ENGINEERING,
            reviewer_id="",
            reviewed_at="",
        )
        status = workflow_status_for_language(
            language_for("fat"), reviewers=[_reviewer("fat")], items=[fixture]
        )
        assert status.native_reviewed_items == 0
        assert status.scoreable_items == 0
        blockers = {b.blocker for b in status.blockers}
        assert "no-native-reviewed-items" in blockers

    def test_unresolved_disagreement_is_recorded(self) -> None:
        decisions = [
            record_item_decision(
                item_id="dag-civic-information-1",
                language="dag",
                reviewer_id="rev-001",
                check_inputs=_accepted_checks(),
            ),
            record_item_decision(
                item_id="dag-civic-information-1",
                language="dag",
                reviewer_id="rev-002",
                check_inputs=_rejected_checks(),
            ),
        ]
        status = workflow_status_for_language(
            language_for("dag"), decisions=decisions
        )
        blockers = {b.blocker for b in status.blockers}
        assert "review-disagreements-unresolved" in blockers

    def test_unverified_rights_block_scoring(self) -> None:
        items = [_native_item("tw", "tw-formal-register-1", approved_uses=())]
        status = workflow_status_for_language(
            language_for("tw"), reviewers=[_reviewer()], items=items
        )
        assert status.native_reviewed_items == 1
        assert status.scoreable_items == 0
        blockers = {b.blocker for b in status.blockers}
        assert "rights-not-verified" in blockers


class TestEvaluationStatusEndpoint:
    @pytest.mark.asyncio
    async def test_endpoint_reports_all_five_languages_with_blockers(
        self, client: object
    ) -> None:
        from httpx import AsyncClient
        from tests.conftest import register_and_login

        assert isinstance(client, AsyncClient)
        headers = await register_and_login(client, "lang-d011@example.com")
        response = await client.get(
            "/api/v1/languages/evaluation/status", headers=headers
        )
        assert response.status_code == 200
        body = response.json()
        assert body["capability_claimed"] is False
        languages = body["languages"]
        reported = {entry["language"] for entry in languages}
        assert reported == {"tw", "ee", "gaa", "fat", "dag"}
        for entry in languages:
            assert entry["capability_claimed"] is False
            assert entry["blockers"], (
                f"{entry['language']} must report its genuine blockers"
            )
            assert entry["native_reviewed_items"] == 0

    @pytest.mark.asyncio
    async def test_endpoint_requires_authentication(self, client: object) -> None:
        from httpx import AsyncClient

        assert isinstance(client, AsyncClient)
        response = await client.get("/api/v1/languages/evaluation/status")
        assert response.status_code in (401, 403)
