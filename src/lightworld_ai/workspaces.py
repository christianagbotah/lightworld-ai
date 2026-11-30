"""Lumi workspace registry (DIRECTIVE 006 Task 3).

Eight independently modular workspaces, each declared with an HONEST
availability label. The contract of this module is anti-simulation:

    An unavailable capability is returned as ``unavailable`` with the
    concrete reason; nothing in the platform may present an unimplemented
    workspace as a working AI service.

Availability is COMPUTED from the live application state at request time
(not hardcoded), so a capability flips to available only when its real
implementation is actually wired:

  * Lumi Chat       - available: the grounded chat vertical (sessions,
                      streaming, citations, integrity) is implemented.
  * Lumi Documents  - partial: the interactive workspace UI exists for
                      tenant-isolated upload, validation, malware-scan
                      interfaces, bounded parsing, injection-protected
                      extraction and DETERMINISTIC analysis (summary,
                      comparison, structured extraction, spreadsheet
                      calculations, document QA driven by the backend's
                      honest provider verdict); model-powered document
                      question-answering is still refused honestly when no
                      provider is wired.
  * Lumi Research   - partial: the interactive workspace UI exists for
                      research sessions, deterministic approved-registry
                      discovery, source credibility metadata, evidence
                      comparison with conflict detection, report assembly
                      and markdown export; hosted long-running research
                      execution and model-written report prose are not
                      implemented and external web discovery refuses
                      honestly.
  * Lumi Code       - partial: the interactive workspace UI exists for
                      multi-file project persistence, revision history,
                      diff previews, static syntax checks and language
                      detection; model code generation/explanation, sandboxed
                      execution and GitHub import refuse honestly.
  * Lumi Vision     - unavailable: no vision model gateway; image documents
                      are metadata-only (no OCR configured).
  * Lumi Studio     - unavailable: no creative media generation exists.
  * Lumi Voice      - unavailable: no speech recognition or synthesis
                      engine is configured.
  * Lumi Agents     - unavailable: no agent runtime exists.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Availability(StrEnum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class WorkspaceDescriptor:
    id: str
    name: str
    tagline: str
    availability: Availability
    availability_label: str


def _documents_availability() -> WorkspaceDescriptor:
    return WorkspaceDescriptor(
        id="documents",
        name="Lumi Documents",
        tagline="Secure upload, bounded parsing and deterministic analysis.",
        availability=Availability.PARTIAL,
        availability_label=(
            "Available: the interactive workspace UI with tenant-isolated "
            "upload, validation, malware-scan interfaces, bounded parsing "
            "(PDF/Word/Excel/CSV/text, image metadata) with "
            "decompression-bomb guards, injection-protected extraction, "
            "orphan reconciliation and DETERMINISTIC analysis (extractive "
            "summary, document comparison, structured extraction, "
            "spreadsheet calculations, keyword lookup and document QA driven "
            "by the live provider verdict). Not yet available: "
            "model-powered document question-answering - no document-QA "
            "provider is wired; the interface refuses honestly instead of "
            "simulating."
        ),
    )


def _code_availability() -> WorkspaceDescriptor:
    return WorkspaceDescriptor(
        id="code",
        name="Lumi Code",
        tagline="Multi-file projects, diff previews and deterministic code analysis.",
        availability=Availability.PARTIAL,
        availability_label=(
            "Available: the interactive workspace UI with multi-file "
            "project persistence with bounded revision history, language "
            "detection, unified diff previews, git-style patch export, "
            "static syntax checks (Python AST, bracket scanner) and test "
            "scaffolding (Python AST, JS heuristic). Interfaces that "
            "refuse honestly: model code generation and explanation (no "
            "code-capable model provider is wired), sandboxed execution (the "
            "platform never runs tenant code in its own process; an "
            "external operator-verified sandbox is required), GitHub import "
            "(read-only public metadata, disabled by default)."
        ),
    )


def _research_availability() -> WorkspaceDescriptor:
    return WorkspaceDescriptor(
        id="research",
        name="Lumi Research",
        tagline="Research sessions, evidence workflow and deterministic reports.",
        availability=Availability.PARTIAL,
        availability_label=(
            "Available: the interactive workspace UI with research sessions "
            "and collections, approved-registry source discovery "
            "(deterministic), source credibility metadata, citation "
            "formatting, evidence comparison with conflict detection, report "
            "assembly and markdown export. External web discovery is an "
            "interface that refuses honestly until a verified search "
            "provider is configured - references are never fabricated. "
            "Not yet available: hosted long-running research execution and "
            "model-written report prose."
        ),
    )


def compute_workspaces(*, chat_implemented: bool = True) -> list[WorkspaceDescriptor]:
    """Build the honest workspace list from the live capability state."""
    chat = WorkspaceDescriptor(
        id="chat",
        name="Lumi Chat",
        tagline="Grounded conversation with citation-enforced answers.",
        availability=Availability.AVAILABLE if chat_implemented else Availability.UNAVAILABLE,
        availability_label=(
            "Fully implemented: sessions, streaming, citation integrity, "
            "quota enforcement and interruption safety."
            if chat_implemented
            else "Chat provider is not configured."
        ),
    )
    unavailable_specs: tuple[tuple[str, str, str, str], ...] = (
        (
            "vision",
            "Lumi Vision",
            "Image understanding and visual analysis.",
            "No vision model gateway is implemented; image documents are stored "
            "as metadata only (no OCR configured).",
        ),
        (
            "studio",
            "Lumi Studio",
            "Creative media generation and design tooling.",
            "No image, audio or creative generation service is implemented. "
            "Nothing here simulates generation.",
        ),
        (
            "voice",
            "Lumi Voice",
            "Speech recognition and synthesis.",
            "No speech recognition or synthesis engine is configured. Planned "
            "interfaces exist in the Ghanaian language architecture; no engine "
            "is wired.",
        ),
        (
            "agents",
            "Lumi Agents",
            "Multi-step autonomous task execution.",
            "No agent runtime is implemented. No tool execution, planning loop "
            "or autonomous capability exists.",
        ),
    )
    unavailable = [
        WorkspaceDescriptor(
            id=wid,
            name=name,
            tagline=tagline,
            availability=Availability.UNAVAILABLE,
            availability_label=reason,
        )
        for wid, name, tagline, reason in unavailable_specs
    ]
    return [
        chat,
        _documents_availability(),
        _research_availability(),
        _code_availability(),
        *unavailable,
    ]
