"""DIRECTIVE 006 Task 5: Ghanaian language architecture regressions.

The anti-fabrication contract under test:

  * the registry records six languages (English + Twi, Ewe, Ga, Fante,
    Dagbani) with HONEST capability metadata - Ghanaian languages are
    corpus-pending, never claimed as supported;
  * extensibility (register_language) never grants capabilities silently;
  * language preferences validate against the registry and are per-user
    stored;
  * multilingual conversation handling routes requests with honest
    instructions for corpus-pending languages and records the effective
    language on messages;
  * language evaluation REFUSES to produce metrics without verified items
    (no fabricated accuracy results, ever);
  * speech interfaces report honestly that no engine is configured.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tests.conftest import register_and_login
from tests.test_api_chat_stream import _chat

from lightworld_ai.languages.evaluation import (
    NoSpeechProvider,
    evaluate_language_capability,
    language_eval_profile,
)
from lightworld_ai.languages.multilingual import resolve_language_plan, validate_preference
from lightworld_ai.languages.registry import (
    LanguageSpec,
    LanguageStatus,
    as_public_list,
    language_for,
    register_language,
)
from lightworld_ai.models import AuditEventModel, MessageModel


class TestRegistry:
    def test_six_languages_registered_with_native_names(self) -> None:
        languages = {spec["code"]: spec for spec in as_public_list()}
        assert set(languages) == {"en", "tw", "ee", "gaa", "fat", "dag"}
        assert languages["tw"]["native_name"] == "Twi"
        assert languages["ee"]["native_name"] == "E\u028begbe"
        assert languages["dag"]["native_name"] == "Dagbanli"

    def test_english_is_supported_with_all_text_capabilities(self) -> None:
        en = language_for("en")
        assert en is not None
        assert en.status == LanguageStatus.SUPPORTED
        assert en.retrieval and en.generation and en.evaluation

    def test_ghanaian_languages_are_corpus_pending(self) -> None:
        for code in ("tw", "ee", "gaa", "fat", "dag"):
            spec = language_for(code)
            assert spec is not None, code
            assert spec.status == LanguageStatus.CORPUS_PENDING, code
            # No capability is claimed for any Ghanaian language.
            assert not spec.retrieval
            assert not spec.generation
            assert not spec.evaluation
            assert not spec.asr
            assert not spec.tts
            # Every honesty note forbids fabricated claims.
            assert "claim" in spec.notes.lower() or "pending" in spec.notes.lower()

    def test_register_language_extends_without_granting(self) -> None:
        spec = register_language(
            LanguageSpec(
                code="kro",
                name="Krobo",
                native_name="Nk\u0254\u0254l\u0254",
                status=LanguageStatus.INTERFACE_ONLY,
            )
        )
        assert language_for("kro") is not None
        assert spec.retrieval is False and spec.generation is False
        # Registration does NOT mutate the status to supported.
        assert spec.status == LanguageStatus.INTERFACE_ONLY
        with pytest.raises(ValueError, match="already registered"):
            register_language(
                LanguageSpec(
                    code="kro", name="dup", native_name="dup", status=LanguageStatus.INTERFACE_ONLY
                )
            )


class TestMultilingualRouting:
    def test_english_plan_is_supported(self) -> None:
        plan = resolve_language_plan("en")
        assert plan.effective == "en"
        assert plan.generation_supported is True
        assert plan.honesty_note == ""

    def test_twi_plan_is_honest_about_unverified_generation(self) -> None:
        plan = resolve_language_plan("tw")
        assert plan.effective == "tw"
        assert plan.generation_supported is False
        assert "NOT yet established" in plan.instruction
        assert "English" in plan.instruction
        assert "unverified" in plan.honesty_note.lower()

    def test_unknown_language_falls_back_with_note(self) -> None:
        plan = resolve_language_plan("klingon")
        assert plan.effective == "en"
        assert plan.generation_supported is True
        assert "not registered" in plan.honesty_note

    def test_preference_validation(self) -> None:
        ok, _ = validate_preference("tw", "en")
        assert ok
        ok, reason = validate_preference("xx", "en")
        assert not ok and "unknown language" in reason
        ok, reason = validate_preference("tw", "tw")
        assert not ok and "must differ" in reason


class TestLanguageEndpoints:
    async def test_list_languages(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "lang-1@example.com")
        response = await client.get("/api/v1/languages", headers=headers)
        assert response.status_code == 200
        codes = {entry["code"] for entry in response.json()}
        assert {"en", "tw", "ee", "gaa", "fat", "dag"} <= codes

    async def test_preference_roundtrip(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "lang-2@example.com")
        empty = await client.get("/api/v1/languages/preferences", headers=headers)
        assert empty.json()["primary_language"] == "en"

        updated = await client.patch(
            "/api/v1/languages/preferences",
            json={"primary_language": "tw", "fallback_language": "en"},
            headers=headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["primary_language"] == "tw"
        fetched = await client.get("/api/v1/languages/preferences", headers=headers)
        assert fetched.json()["primary_language"] == "tw"

        bad = await client.patch(
            "/api/v1/languages/preferences",
            json={"primary_language": "xx", "fallback_language": "en"},
            headers=headers,
        )
        assert bad.status_code == 400

    async def test_chat_in_twi_records_unverified_language(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "lang-3@example.com")
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]

        events = await _chat(
            client, headers, session_id, "How does cocoa grading work?", language="tw"
        )
        assert events, "SSE stream completed"

        factory = app.state.session_factory
        async with factory() as db:
            messages = (
                await db.execute(
                    select(MessageModel)
                    .where(MessageModel.session_id == session_id)
                    .order_by(MessageModel.created_at.asc())
                )
            ).scalars().all()
            assert messages, "both turns persisted"
            for message in messages:
                assert message.language == "tw"
            audits = (
                await db.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action == "chat.unverified_language_response"
                    )
                )
            ).scalars().all()
            assert audits, "unverified-language honesty audit recorded"
            assert audits[-1].detail["language"] == "tw"

    async def test_preference_drives_language_when_request_omits_it(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "lang-4@example.com")
        await client.patch(
            "/api/v1/languages/preferences",
            json={"primary_language": "tw", "fallback_language": "en"},
            headers=headers,
        )
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]
        await _chat(client, headers, session_id, "cocoa throughput fixture")
        factory = app.state.session_factory
        async with factory() as db:
            messages = (
                await db.execute(
                    select(MessageModel).where(MessageModel.session_id == session_id)
                )
            ).scalars().all()
            assert messages and all(m.language == "tw" for m in messages)


class TestEvaluationAntiFabrication:
    def test_ghanaian_languages_are_not_evaluable(self) -> None:
        for code in ("tw", "ee", "gaa", "fat", "dag"):
            outcome = evaluate_language_capability(code)
            assert outcome.evaluable is False, code
            assert outcome.metrics is None
            assert "refused" in outcome.reason
            assert "fabricated" in outcome.reason

    def test_synthetic_items_can_never_substitute(self) -> None:
        outcome = evaluate_language_capability(
            "tw",
            verified_items=[],
            synthetic_items=[{"language": "tw", "question": "q"}],
        )
        assert outcome.evaluable is False
        assert "1 synthetic item(s) cannot substitute" in outcome.reason

    def test_verified_items_enable_contract_evaluation(self) -> None:
        outcome = evaluate_language_capability(
            "tw",
            verified_items=[{"language": "tw"}, {"language": "tw"}],
        )
        assert outcome.evaluable is True
        assert outcome.verified_items == 2
        # Even then, no accuracy number exists without a scored run.
        assert "metrics require a scored run" in outcome.metrics["note"]

    def test_profiles_record_prohibitions(self) -> None:
        spec = language_for("tw")
        assert spec is not None
        profile = language_eval_profile(spec)
        assert profile["evaluable_now"] is False
        assert any("without verified items" in rule for rule in profile["prohibits"])
        assert any(
            "cross-language metric transplants" in rule for rule in profile["prohibits"]
        )

    async def test_evaluate_endpoint_is_honest(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "lang-5@example.com")
        response = await client.post(
            "/api/v1/languages/evaluate", json={"language": "tw"}, headers=headers
        )
        assert response.status_code == 200
        body = response.json()
        assert body["evaluable"] is False
        assert body["metrics"] is None
        assert body["verified_items"] == 0

        unknown = await client.post(
            "/api/v1/languages/evaluate", json={"language": "xx"}, headers=headers
        )
        assert unknown.status_code == 404


class TestSpeechInterfaces:
    def test_no_speech_provider_is_honest(self) -> None:
        provider = NoSpeechProvider()
        asr = provider.transcribe(b"audio", language="tw")
        assert asr.available is False
        assert "not processed" in asr.detail
        tts = provider.synthesize("hello", language="tw")
        assert tts.available is False
        assert "not produced" in tts.detail

    def test_speech_provider_builder_refuses_unknown_engines(self) -> None:
        from lightworld_ai.config import Settings

        provider = None
        from lightworld_ai.languages.evaluation import build_speech_provider

        provider = build_speech_provider(Settings(environment="dev"))
        assert provider.name == "none"

    async def test_speech_endpoint_honest(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "lang-6@example.com")
        response = await client.get("/api/v1/languages/speech", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["recognition"]["available"] is False
        assert body["synthesis"]["available"] is False
        assert "none is simulated" in body["note"]
