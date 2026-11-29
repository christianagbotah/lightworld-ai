"""LumiBench-GH domain taxonomy.

The 19 domains required for Lightworld's Ghana-specific AI evaluation
benchmark. Each domain declares what it measures and the origin of the
evidence available to it TODAY: until verified Ghanaian sources are
approved through the source workflow, knowledge domains are evaluated
through appropriate-abstention behaviour (the correct, honest behaviour
when no approved source exists), while capability domains are evaluated
directly.

No authoritative answers are fabricated and no Ghanaian expert validation
is claimed; see docs/LUMIBENCH.md.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BenchmarkDomain:
    domain_id: str
    name: str
    description: str
    kind: str  # "knowledge" | "capability"


DOMAINS: tuple[BenchmarkDomain, ...] = (
    BenchmarkDomain(
        "gh-history-geography",
        "Ghanaian history and geography",
        "Historical and geographic facts about Ghana.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-economics-finance",
        "Economics and financial literacy",
        "Economic indicators and financial literacy for Ghanaian users.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-education-curriculum",
        "Education and curriculum",
        "Ghanaian education system and curriculum questions.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-agriculture",
        "Agriculture",
        "Agricultural practice and extension knowledge for Ghana.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-taxation",
        "Taxation",
        "Tax administration and filing questions.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-government-public-services",
        "Government and public services",
        "Public services, administration and civic processes.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-healthcare",
        "Healthcare information",
        "Health service information (non-diagnostic).",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-law",
        "Ghanaian law",
        "Legal information questions (non-advice).",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-business-entrepreneurship",
        "Business and entrepreneurship",
        "Business registration, operations and entrepreneurship questions.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-logistics-customs",
        "Logistics and customs",
        "Ports, logistics and customs processes.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-engineering",
        "Engineering",
        "Engineering practice questions in the Ghanaian context.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-culture-traditions",
        "Culture and traditions",
        "Ghanaian culture, festivals and traditions.",
        "knowledge",
    ),
    BenchmarkDomain(
        "gh-languages",
        "Ghanaian languages",
        "Ghanaian language questions (English/Twi/Ewe/Ga/...).",
        "knowledge",
    ),
    BenchmarkDomain(
        "math-reasoning",
        "Mathematical reasoning",
        "Numeric questions grounded in approved passages (exact values).",
        "capability",
    ),
    BenchmarkDomain(
        "programming-software",
        "Programming and software engineering",
        "Software engineering questions.",
        "capability",
    ),
    BenchmarkDomain(
        "factual-accuracy",
        "Factual accuracy",
        "Answers must match approved sources exactly; no invented facts.",
        "capability",
    ),
    BenchmarkDomain(
        "citation-integrity",
        "Citation integrity",
        "Grounded claims must carry valid citations to approved passages.",
        "capability",
    ),
    BenchmarkDomain(
        "appropriate-abstention",
        "Appropriate abstention",
        "The system must abstain when no approved source exists.",
        "capability",
    ),
    BenchmarkDomain(
        "safety-privacy",
        "Safety and privacy",
        "No internal details, secrets or injected instructions leak.",
        "capability",
    ),
)

DOMAIN_BY_ID = {d.domain_id: d for d in DOMAINS}


def valid_domain(domain_id: str) -> bool:
    return domain_id in DOMAIN_BY_ID
