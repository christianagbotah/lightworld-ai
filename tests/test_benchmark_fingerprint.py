"""Fingerprint must cover answer keys and scoring, not only questions."""
from dataclasses import replace

from lightworld_ai.research.binding import canonical_items, content_hash
from lightworld_ai.research.lumibench.spec import BenchmarkItem, Expected, ScoringCriterion


def test_benchmark_fingerprint_changes_on_scoring_and_expected_answers() -> None:
    item = BenchmarkItem(
        item_id="fingerprint-test",
        domain="education",
        difficulty=1,
        question="Synthetic question",
        expected=Expected("fixture", expected_keywords=("alpha",)),
        origin="synthetic",
    )
    original = content_hash(canonical_items([item]))
    for changed in (
        replace(item, expected=Expected("fixture", expected_keywords=("beta",))),
        replace(item, expected=Expected("fixture", forbidden_keywords=("alpha",))),
        replace(item, expected=Expected("fixture", expected_value="42")),
        replace(item, scoring=ScoringCriterion("grounded_source_match", 0.5)),
        replace(item, provenance={"source_id": "other"}),
        replace(item, reviewer="different reviewer"),
        replace(item, difficulty=3),
    ):
        assert content_hash(canonical_items([changed])) != original
