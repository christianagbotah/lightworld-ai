"""The Lumi capability router (DIRECTIVE 008 Task 2).

Routes each request to the capability's REAL handler and refuses
honestly when a capability is not actually available on the deployment:

  * ``general-conversation``    -> the verified grounded chat stack
    (default; always available through the provider gateway).
  * ``mathematical-reasoning``  -> the Verified Calculator for pure
    deterministic arithmetic ("Route deterministic calculations to
    verified calculation tools where appropriate"); general math
    reasoning falls back to the grounded chat stack.
  * ``code-generation``         -> honestly UNAVAILABLE until a
    code-capable model provider is wired (the Lumi Code workspace tools
    - scaffolds, static checks, sandboxed execution - remain available
    through their own endpoints).
  * ``document-analysis``       -> the documents intelligence stack
    (summary/compare/extract/QA); in CHAT it requires a document
    context the chat message does not carry, so the router reports the
    capability and routes to the grounded chat stack.
  * ``evidence-research``      -> the grounded chat stack with citation
    validation plus the research workflow endpoints.
  * ``ghanaian-translation``   -> honestly UNAVAILABLE: no translation
    engine exists on this deployment (speech providers are
    NoSpeechProvider stubs; corpus work for Twi/Ewe/Ga is pending).
  * ``structured-data-analysis`` -> spreadsheet calculations and
    structured extraction through the documents endpoints (requires a
    spreadsheet attachment there).

Every decision carries: capability, confidence, signals, the handler
id, availability and - when unavailable - the honest refusal reason.
Nothing is ever "simulated as available".
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import uuid4

from lightworld_ai.gateway.base import CitationEvent, DeltaEvent, DoneEvent
from lightworld_ai.routing.calculations import (
    TOOL_NAME,
    CalculationResult,
    try_calculate,
)
from lightworld_ai.routing.capabilities import (
    CAPABILITY_LABELS,
    Capability,
    classify,
)

ROUTER_PROVIDER_NAME = "capability-router-v1"
CALCULATION_HANDLER = "verified-calculator"
CHAT_HANDLER = "grounded-chat"


@dataclass(frozen=True)
class RoutingDecision:
    """The deterministic outcome of routing one message."""

    capability: Capability
    handler: str
    available: bool
    confidence: float
    signals: tuple[str, ...]
    refusal_reason: str = ""
    delegated_to_tool: bool = False
    tool: str | None = None
    calculation: CalculationResult | None = None

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "capability": str(self.capability),
            "label": CAPABILITY_LABELS[str(self.capability)],
            "handler": self.handler,
            "available": self.available,
            "confidence": round(self.confidence, 3),
            "signals": list(self.signals),
        }
        if self.refusal_reason:
            payload["refusal_reason"] = self.refusal_reason
        if self.delegated_to_tool:
            payload["delegated_to_tool"] = True
            payload["tool"] = self.tool
            if self.calculation is not None:
                payload["calculation"] = self.calculation.to_dict()
        return payload


@dataclass(frozen=True)
class CapabilityStatus:
    """Availability of one capability on THIS deployment."""

    capability: Capability
    available: bool
    handler: str
    refusal_reason: str = ""


DEFAULT_STATUS: dict[Capability, CapabilityStatus] = {
    Capability.GENERAL_CONVERSATION: CapabilityStatus(
        Capability.GENERAL_CONVERSATION,
        available=True,
        handler=CHAT_HANDLER,
    ),
    Capability.MATHEMATICAL_REASONING: CapabilityStatus(
        Capability.MATHEMATICAL_REASONING,
        available=True,
        handler=CALCULATION_HANDLER,
    ),
    Capability.CODE_GENERATION: CapabilityStatus(
        Capability.CODE_GENERATION,
        available=False,
        handler="lumi-code-model",
        refusal_reason=(
            "Code generation is not yet available on this deployment: no "
            "code-capable model provider is wired. The Lumi Code workspace "
            "tools (project scaffolds, static checks and sandboxed execution) "
            "remain available through the Lumi Code endpoints."
        ),
    ),
    Capability.DOCUMENT_ANALYSIS: CapabilityStatus(
        Capability.DOCUMENT_ANALYSIS,
        available=True,
        handler="documents-intelligence",
    ),
    Capability.EVIDENCE_RESEARCH: CapabilityStatus(
        Capability.EVIDENCE_RESEARCH,
        available=True,
        handler=CHAT_HANDLER,
    ),
    Capability.GHANAIAN_TRANSLATION: CapabilityStatus(
        Capability.GHANAIAN_TRANSLATION,
        available=False,
        handler="translation-engine",
        refusal_reason=(
            "Ghanaian language translation is not yet available on this "
            "deployment: no translation engine is implemented (speech "
            "providers are honest no-op stubs and the Twi/Ewe/Ga corpus "
            "work is pending). Translation requests are refused rather "
            "than approximated."
        ),
    ),
    Capability.STRUCTURED_DATA_ANALYSIS: CapabilityStatus(
        Capability.STRUCTURED_DATA_ANALYSIS,
        available=True,
        handler="documents-spreadsheet",
    ),
}


class LumiRouter:
    """Deterministic capability router over the availability registry."""

    def __init__(
        self,
        status: dict[Capability, CapabilityStatus] | None = None,
        *,
        code_generation_available: bool = False,
        translation_available: bool = False,
    ) -> None:
        merged = dict(DEFAULT_STATUS)
        if code_generation_available:
            merged[Capability.CODE_GENERATION] = CapabilityStatus(
                Capability.CODE_GENERATION,
                available=True,
                handler="lumi-code-model",
            )
        if translation_available:
            merged[Capability.GHANAIAN_TRANSLATION] = CapabilityStatus(
                Capability.GHANAIAN_TRANSLATION,
                available=True,
                handler="translation-engine",
            )
        if status is not None:
            merged.update(status)
        self._status = merged

    def status(self) -> dict[str, object]:
        """The capability matrix (for the analyze endpoint / clients)."""
        return {
            str(entry.capability): {
                "label": CAPABILITY_LABELS[str(entry.capability)],
                "available": entry.available,
                "handler": entry.handler,
                **({"refusal_reason": entry.refusal_reason} if entry.refusal_reason else {}),
            }
            for entry in self._status.values()
        }

    def route(
        self,
        message: str,
        *,
        attachment_kinds: list[str] | None = None,
    ) -> RoutingDecision:
        """Route one message deterministically.

        Deterministic calculations (pure arithmetic, or percentage
        phrasing) delegate to the Verified Calculator when the
        mathematical-reasoning capability is the classification. An
        UNAVAILABLE specialized capability routes to an honest refusal
        (the chat stack still answers general questions; the refusal
        fires only for confident specialized requests).
        """
        classification = classify(message, attachment_kinds=attachment_kinds)
        entry = self._status[classification.capability]
        signals = list(classification.signals)

        if classification.capability is Capability.MATHEMATICAL_REASONING:
            calculation = try_calculate(message)
            if calculation is not None:
                return RoutingDecision(
                    capability=classification.capability,
                    handler=CALCULATION_HANDLER,
                    available=True,
                    confidence=classification.confidence,
                    signals=tuple([*signals, "dual-method-verified"]),
                    delegated_to_tool=True,
                    tool=TOOL_NAME,
                    calculation=calculation,
                )
            # General math reasoning without a computable expression stays
            # on the grounded chat stack (honest: the calculator only
            # covers deterministic arithmetic).
            return RoutingDecision(
                capability=classification.capability,
                handler=CHAT_HANDLER,
                available=True,
                confidence=classification.confidence,
                signals=tuple([*signals, "no-computable-expression"]),
            )

        if not entry.available:
            return RoutingDecision(
                capability=classification.capability,
                handler=entry.handler,
                available=False,
                confidence=classification.confidence,
                signals=tuple(signals),
                refusal_reason=entry.refusal_reason,
            )

        # Document analysis / structured data in CHAT flow to the grounded
        # chat stack (the document-aware endpoints carry the real analysis;
        # chat messages do not carry document context today).
        handler = entry.handler
        if classification.capability in (
            Capability.DOCUMENT_ANALYSIS,
            Capability.STRUCTURED_DATA_ANALYSIS,
        ):
            handler = CHAT_HANDLER
            signals = [*signals, "document-context-via-documents-api"]

        return RoutingDecision(
            capability=classification.capability,
            handler=handler,
            available=True,
            confidence=classification.confidence,
            signals=tuple(signals),
        )

    # ------------------------------------------------------------------
    # Tool answer streams (platform-authored, deterministic)
    # ------------------------------------------------------------------
    async def calculation_stream(
        self, decision: RoutingDecision
    ) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
        """Stream the verified-calculation answer for a chat turn."""
        calculation = decision.calculation
        assert calculation is not None  # routed by the router itself
        notes = "; ".join(calculation.notes) if calculation.notes else "none"
        content = (
            f"Calculated by the verified calculation tool ({TOOL_NAME}): "
            f"{calculation.normalized} = {calculation.result}. "
            f"Verification: two independent methods agree "
            f"({', '.join(calculation.methods)}). Notes: {notes}."
        )
        for chunk in _chunks(content):
            yield DeltaEvent(content=chunk)
        yield DoneEvent(
            message_id=f"calc-{uuid4()}",
            content=content,
            grounded=False,  # tool-computed, not evidence-grounded (honest)
            provider=TOOL_NAME,
            citations=[],
        )

    async def refusal_stream(
        self, decision: RoutingDecision
    ) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
        """Stream the honest capability refusal for a chat turn."""
        content = (
            f"{CAPABILITY_LABELS[str(decision.capability)]} is not yet "
            f"available on this deployment. {decision.refusal_reason}"
        )
        for chunk in _chunks(content):
            yield DeltaEvent(content=chunk)
        yield DoneEvent(
            message_id=f"route-{uuid4()}",
            content=content,
            grounded=False,
            provider=ROUTER_PROVIDER_NAME,
            citations=[],
        )


def _chunks(text: str, size: int = 48) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


def build_router(app_state: object) -> LumiRouter:
    """Build the router for an application state.

    Honesty by construction: code generation and translation stay
    unavailable until a real provider is registered in the application
    state (``code_capable_provider`` / ``translation_provider`` attributes
    - not yet present on any deployment).
    """
    code_capable = getattr(app_state, "code_capable_provider", None) is not None
    translation = getattr(app_state, "translation_provider", None) is not None
    return LumiRouter(
        code_generation_available=code_capable,
        translation_available=translation,
    )


__all__ = [
    "CALCULATION_HANDLER",
    "CHAT_HANDLER",
    "ROUTER_PROVIDER_NAME",
    "TOOL_NAME",
    "CapabilityStatus",
    "LumiRouter",
    "RoutingDecision",
    "build_router",
]
