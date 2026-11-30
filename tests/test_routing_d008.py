"""DIRECTIVE 008 Task 2: Lumi intelligence routing regressions.

Covers the complete routing contract:
  * deterministic classification for all seven capabilities;
  * the verified calculation tool (dual-method agreement, percentage
    phrasing, operator precedence, right-associative powers, honest
    refusals for non-arithmetic content, division/modulo by zero,
    oversized inputs);
  * the capability router (availability matrix, calculation delegation,
    honest refusals for code generation and Ghanaian translation);
  * the /routing/analyze and /routing/calculate endpoints
    (authenticated; unauthenticated refused);
  * chat integration: the route SSE frame, calculator-delegated answers
    persisted with tool provenance, honest capability-refusal answers,
    and the general path unchanged (deterministic provider + citation
    guard).
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest

from lightworld_ai.routing.calculations import (
    CalculationError,
    calculate,
    try_calculate,
)
from lightworld_ai.routing.capabilities import Capability, classify
from lightworld_ai.routing.router import (
    ROUTER_PROVIDER_NAME,
    LumiRouter,
    build_router,
)


# ----------------------------------------------------------------------
# Deterministic classification
# ----------------------------------------------------------------------
class TestClassification:
    def test_general_conversation_default(self) -> None:
        result = classify("hello there, how are you today?")
        assert result.capability is Capability.GENERAL_CONVERSATION

    def test_pure_arithmetic(self) -> None:
        result = classify("12 * 8")
        assert result.capability is Capability.MATHEMATICAL_REASONING
        assert "pure-arithmetic" in result.signals

    def test_math_request_with_digits(self) -> None:
        result = classify("what is 15% of 240")
        assert result.capability is Capability.MATHEMATICAL_REASONING

    def test_code_generation(self) -> None:
        result = classify("write a python function to reverse a list")
        assert result.capability is Capability.CODE_GENERATION
        assert set(result.signals) >= {"code-request-verb", "code-language"}

    def test_translation(self) -> None:
        result = classify("translate this sentence to Twi")
        assert result.capability is Capability.GHANAIAN_TRANSLATION

    def test_translation_without_ghanaian_language_not_routed(self) -> None:
        result = classify("translate this to French")
        assert result.capability is not Capability.GHANAIAN_TRANSLATION

    def test_document_analysis(self) -> None:
        result = classify("summarize the attached report for me")
        assert result.capability is Capability.DOCUMENT_ANALYSIS

    def test_structured_data_analysis(self) -> None:
        result = classify("analyze this spreadsheet and compute the total column")
        assert result.capability is Capability.STRUCTURED_DATA_ANALYSIS

    def test_evidence_research(self) -> None:
        result = classify(
            "find the evidence and cite the sources for this claim"
        )
        assert result.capability is Capability.EVIDENCE_RESEARCH

    def test_attachment_kinds_upgrade_document(self) -> None:
        result = classify("what are the key points?", attachment_kinds=["pdf"])
        assert result.capability is Capability.DOCUMENT_ANALYSIS
        assert any(s.startswith("attachment:") for s in result.signals)

    def test_classification_is_deterministic(self) -> None:
        message = "calculate 5 * 5 for me"
        first = classify(message)
        for _ in range(3):
            assert classify(message) == first

    def test_ambiguous_code_mention_stays_general(self) -> None:
        # One signal alone (language mention without a request verb) is
        # not enough to claim the code capability.
        result = classify("I read about python today")
        assert result.capability is Capability.GENERAL_CONVERSATION


# ----------------------------------------------------------------------
# Verified calculation tool
# ----------------------------------------------------------------------
class TestVerifiedCalculator:
    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("12 * 8", "96"),
            ("what is 15% of 240", "36"),
            ("(2+3)^2 / 5", "5"),
            ("2.5 + 1.75", "4.25"),
            ("144 ÷ 12", "12"),
            ("7 × 6 - 2", "40"),
            ("10 - 4", "6"),
            ("2^3^2", "512"),
            ("-5 + 3", "-2"),
            ("(1+2)*(3+4)", "21"),
            ("100 % 7", "2"),
            ("0.1 + 0.2", "0.3"),
        ],
    )
    def test_verified_results(self, expression: str, expected: str) -> None:
        result = calculate(expression)
        assert result.result == expected
        assert result.verified is True
        assert set(result.methods) == {
            "decimal-recursive-descent",
            "exact-rational-arithmetic",
        }

    def test_non_terminating_result_rounded_with_note(self) -> None:
        result = calculate("100 / 7")
        assert result.result == "14.285714285714"
        assert "rounded to 12 decimal places" in result.notes[0]

    def test_provenance_fields(self) -> None:
        result = calculate("6 * 7")
        assert result.expression == "6 * 7"
        assert result.normalized == "6 * 7"
        assert result.tool == "verified-calculator-v1"

    @pytest.mark.parametrize(
        "expression",
        [
            "import os",
            "what is the meaning of life",
            "2 ^^ 3",
            "1/0",
            "10 % 0",
            "5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 5 + 1",
        ],
    )
    def test_refusals(self, expression: str) -> None:
        with pytest.raises(CalculationError):
            calculate(expression)

    def test_try_calculate_returns_none_for_non_arithmetic(self) -> None:
        assert try_calculate("tell me about Ghana") is None
        assert try_calculate("2 + 2") is not None

    def test_extremely_long_expression_refused(self) -> None:
        with pytest.raises(CalculationError):
            calculate("1 + " * 200 + "1")


# ----------------------------------------------------------------------
# Capability router
# ----------------------------------------------------------------------
class TestLumiRouter:
    def setup_method(self) -> None:
        self.router = LumiRouter()

    def test_availability_matrix_is_honest(self) -> None:
        status = self.router.status()
        assert status["code-generation"]["available"] is False
        assert "refusal_reason" in status["code-generation"]
        assert status["ghanaian-translation"]["available"] is False
        assert "refusal_reason" in status["ghanaian-translation"]
        assert status["general-conversation"]["available"] is True
        assert status["mathematical-reasoning"]["available"] is True

    def test_arithmetic_routes_to_verified_tool(self) -> None:
        decision = self.router.route("what is 15% of 240")
        assert decision.capability is Capability.MATHEMATICAL_REASONING
        assert decision.delegated_to_tool is True
        assert decision.tool == "verified-calculator-v1"
        assert decision.calculation is not None
        assert decision.calculation.result == "36"

    def test_general_math_reasoning_stays_on_chat(self) -> None:
        decision = self.router.route(
            "how do I think about compound interest growth?"
        )
        assert decision.handler == "grounded-chat"
        assert decision.delegated_to_tool is False

    def test_code_generation_refuses_honestly(self) -> None:
        decision = self.router.route(
            "write a javascript function to fetch data"
        )
        assert decision.available is False
        assert decision.delegated_to_tool is False
        assert "no code-capable model provider is wired" in decision.refusal_reason

    def test_translation_refuses_honestly(self) -> None:
        decision = self.router.route("translate this to Ewe")
        assert decision.available is False
        assert "no translation engine" in decision.refusal_reason

    def test_general_message_routes_to_chat(self) -> None:
        decision = self.router.route("hello, how are you?")
        assert decision.capability is Capability.GENERAL_CONVERSATION
        assert decision.handler == "grounded-chat"
        assert decision.available is True

    def test_document_analysis_routes_to_chat_in_chat_flow(self) -> None:
        decision = self.router.route("summarize the attached contract")
        assert decision.available is True
        assert decision.handler == "grounded-chat"
        assert "document-context-via-documents-api" in decision.signals

    def test_research_routes_to_grounded_chat(self) -> None:
        decision = self.router.route(
            "cite the sources for the cocoa production figures"
        )
        assert decision.capability is Capability.EVIDENCE_RESEARCH
        assert decision.handler == "grounded-chat"

    async def test_calculation_stream_produces_events(self) -> None:
        from lightworld_ai.gateway.base import DeltaEvent, DoneEvent

        decision = self.router.route("12 * 8")
        events = [event async for event in self.router.calculation_stream(decision)]
        assert any(isinstance(event, DeltaEvent) for event in events)
        done = [event for event in events if isinstance(event, DoneEvent)][0]
        assert done.provider == "verified-calculator-v1"
        assert done.grounded is False
        assert "= 96" in done.content
        assert "two independent methods agree" in done.content

    async def test_refusal_stream_produces_events(self) -> None:
        from lightworld_ai.gateway.base import DoneEvent

        decision = self.router.route("write a python function to sort numbers")
        assert decision.available is False
        events = [event async for event in self.router.refusal_stream(decision)]
        done = [event for event in events if isinstance(event, DoneEvent)][0]
        assert done.provider == ROUTER_PROVIDER_NAME
        assert "not yet available" in done.content

    def test_build_router_honors_provider_registration(self) -> None:
        class _State:
            code_capable_provider = object()
            translation_provider = object()

        enabled = build_router(_State())
        status = enabled.status()
        assert status["code-generation"]["available"] is True
        assert status["ghanaian-translation"]["available"] is True

    def test_build_router_default_is_unavailable(self) -> None:
        class _EmptyState:
            pass

        router = build_router(_EmptyState())
        assert router.status()["code-generation"]["available"] is False


# ----------------------------------------------------------------------
# Routing API endpoints
# ----------------------------------------------------------------------
class TestRoutingEndpoints:
    async def test_analyze_requires_auth(self, client) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/routing/analyze", json={"message": "2 + 2"}
        )
        assert response.status_code == 401

    async def test_analyze_reports_decision_and_matrix(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/routing/analyze",
            json={"message": "what is 15% of 240"},
            headers=auth_headers,
        )
        assert response.status_code == 200
        payload = response.json()
        decision = payload["decision"]
        assert decision["capability"] == "mathematical-reasoning"
        assert decision["delegated_to_tool"] is True
        assert decision["calculation"]["result"] == "36"
        assert "capabilities" in payload
        assert payload["capabilities"]["code-generation"]["available"] is False

    async def test_analyze_general_message(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/routing/analyze",
            json={"message": "hello there"},
            headers=auth_headers,
        )
        decision = response.json()["decision"]
        assert decision["capability"] == "general-conversation"
        assert decision["handler"] == "grounded-chat"

    async def test_calculate_endpoint_verified(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/routing/calculate",
            json={"expression": "144 / 12"},
            headers=auth_headers,
        )
        assert response.status_code == 200
        result = response.json()["result"]
        assert result["result"] == "12"
        assert result["verified"] is True

    async def test_calculate_endpoint_refuses_non_arithmetic(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        response = await client.post(
            "/api/v1/routing/calculate",
            json={"expression": "import os"},
            headers=auth_headers,
        )
        assert response.status_code == 422
        assert "non-arithmetic" in response.json()["detail"]

    async def test_calculate_endpoint_requires_auth(self, client) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/routing/calculate", json={"expression": "1 + 1"}
        )
        assert response.status_code == 401


# ----------------------------------------------------------------------
# Chat integration (SSE)
# ----------------------------------------------------------------------
async def _parse_sse(stream: AsyncIterator[bytes]) -> list[tuple[str, dict]]:
    buffer = ""
    frames: list[tuple[str, dict]] = []
    async for chunk in stream:
        buffer += chunk.decode("utf-8")
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            event_name = ""
            data = ""
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    event_name = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    data = line.removeprefix("data: ")
            if event_name:
                frames.append((event_name, json.loads(data) if data else {}))
    return frames


class TestChatRoutingIntegration:
    async def test_route_frame_present_on_general_messages(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        session_id = (
            (
                await client.post(
                    "/api/v1/sessions", json={}, headers=auth_headers
                )
            )
            .json()["session_id"]
        )
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={
                "session_id": session_id,
                "message": "What does the fixture say about cocoa throughput?",
            },
            headers=auth_headers,
        ) as response:
            frames = await _parse_sse(response.aiter_bytes())
        names = [name for name, _ in frames]
        assert names[0] == "route"
        route = frames[0][1]
        assert route["capability"] in {
            "general-conversation",
            "evidence-research",
        }
        # The grounded answer still flows through the provider + guard.
        done = [data for name, data in frames if name == "done"][0]
        assert done["provider"] == "deterministic-v1"

    async def test_arithmetic_message_routes_to_verified_calculator(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        session_id = (
            (
                await client.post(
                    "/api/v1/sessions", json={}, headers=auth_headers
                )
            )
            .json()["session_id"]
        )
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={"session_id": session_id, "message": "what is 15% of 240"},
            headers=auth_headers,
        ) as response:
            frames = await _parse_sse(response.aiter_bytes())
        route = frames[0][1]
        assert route["capability"] == "mathematical-reasoning"
        assert route["delegated_to_tool"] is True
        done = [data for name, data in frames if name == "done"][0]
        assert done["provider"] == "verified-calculator-v1"
        assert "= 36" in done["content"]
        assert done["grounded"] is False
        assert done["replaced"] is False
        assert done["citations"] == []

        # The persisted assistant message carries the tool provenance.
        session_detail = (
            await client.get(
                f"/api/v1/sessions/{session_id}", headers=auth_headers
            )
        ).json()
        assistant = [m for m in session_detail["messages"] if m["role"] == "assistant"][0]
        assert assistant["provider"] == "verified-calculator-v1"
        assert assistant["grounded"] is False

    async def test_code_generation_request_answers_with_honest_refusal(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        session_id = (
            (
                await client.post(
                    "/api/v1/sessions", json={}, headers=auth_headers
                )
            )
            .json()["session_id"]
        )
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={
                "session_id": session_id,
                "message": "write a python function to check prime numbers",
            },
            headers=auth_headers,
        ) as response:
            frames = await _parse_sse(response.aiter_bytes())
        route = frames[0][1]
        assert route["capability"] == "code-generation"
        assert route["available"] is False
        done = [data for name, data in frames if name == "done"][0]
        assert done["provider"] == ROUTER_PROVIDER_NAME
        assert "not yet available" in done["content"]
        assert done["grounded"] is False

    async def test_translation_request_answers_with_honest_refusal(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        session_id = (
            (
                await client.post(
                    "/api/v1/sessions", json={}, headers=auth_headers
                )
            )
            .json()["session_id"]
        )
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={"session_id": session_id, "message": "translate this to Twi"},
            headers=auth_headers,
        ) as response:
            frames = await _parse_sse(response.aiter_bytes())
        route = frames[0][1]
        assert route["capability"] == "ghanaian-translation"
        assert route["available"] is False
        done = [data for name, data in frames if name == "done"][0]
        assert "no translation engine" in done["content"]

    async def test_general_question_unaffected_by_routing(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        session_id = (
            (
                await client.post(
                    "/api/v1/sessions", json={}, headers=auth_headers
                )
            )
            .json()["session_id"]
        )
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={
                "session_id": session_id,
                "message": "What does the fixture say about cocoa throughput?",
            },
            headers=auth_headers,
        ) as response:
            frames = await _parse_sse(response.aiter_bytes())
        names = [name for name, _ in frames]
        assert "delta" in names
        done = [data for name, data in frames if name == "done"][0]
        assert done["provider"] == "deterministic-v1"
        assert done["grounded"] is True
        assert done["citations"]


class TestCapabilitiesEndpoint:
    """DIRECTIVE 008 Task 6 addendum: the honest selector surface."""

    async def test_capabilities_endpoint_returns_matrix_and_models(
        self, client, auth_headers, app  # type: ignore[no-untyped-def]
    ) -> None:
        from lightworld_ai.research.baseline_ingest import (
            QWEN_BASELINE,
            SMOLLM_BASELINE,
            ingest_hosted_baseline_result,
        )

        response = await client.get(
            "/api/v1/routing/capabilities", headers=auth_headers
        )
        assert response.status_code == 200
        payload = response.json()
        capabilities = payload["capabilities"]
        assert set(capabilities) == {
            "general-conversation",
            "mathematical-reasoning",
            "code-generation",
            "document-analysis",
            "evidence-research",
            "ghanaian-translation",
            "structured-data-analysis",
        }
        assert capabilities["general-conversation"]["available"] is True
        assert capabilities["code-generation"]["available"] is False
        assert capabilities["ghanaian-translation"]["refusal_reason"]
        serving = payload["serving"]
        assert serving["provider"] == "deterministic-grounded"
        assert "No neural model" in serving["note"] or "no neural" in serving["note"].lower()

        # Registered models surface with their honest qualification notes
        # when the baselines have been ingested into this app's registry.
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=SMOLLM_BASELINE
            )
            await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN_BASELINE
            )
            await session.commit()
        response = await client.get(
            "/api/v1/routing/capabilities", headers=auth_headers
        )
        models = response.json()["models"]
        by_id = {m["model_id"]: m for m in models}
        assert "smollm2-135m-instruct" in by_id
        assert "qwen3-0-6b" in by_id
        assert "FAILED" in by_id["smollm2-135m-instruct"]["qualification"]
        assert "FAILED" in by_id["qwen3-0-6b"]["qualification"]

    async def test_capabilities_endpoint_requires_auth(self, client  # type: ignore[no-untyped-def]
    ) -> None:
        response = await client.get("/api/v1/routing/capabilities")
        assert response.status_code in (401, 403)
