"""LumiBench-GH: Lightworld's Ghana-specific AI evaluation benchmark.

A modular benchmark framework with 19 domains, versioned and
provenance-tracked items, an explicit review workflow and deterministic,
evidence-relative scoring. See docs/LUMIBENCH.md for the full policy.
"""
from lightworld_ai.research.lumibench.domains import DOMAIN_BY_ID, DOMAINS
from lightworld_ai.research.lumibench.items import (
    SYNTHETIC_ITEM_BANK,
    bank_domains,
    bank_item_count,
)
from lightworld_ai.research.lumibench.runner import (
    LUMIBENCH_ID,
    LUMIBENCH_VERSION,
    run_benchmark,
)
from lightworld_ai.research.lumibench.scoring import aggregate_results, score_item

__all__ = [
    "DOMAINS",
    "DOMAIN_BY_ID",
    "LUMIBENCH_ID",
    "LUMIBENCH_VERSION",
    "SYNTHETIC_ITEM_BANK",
    "aggregate_results",
    "bank_domains",
    "bank_item_count",
    "run_benchmark",
    "score_item",
]
