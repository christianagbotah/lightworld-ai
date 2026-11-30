"""DIRECTIVE 010 Task 4: Ghanaian language intelligence evaluations.

Covers:
* the researched language resource register (fail-closed license states);
* tokenizer fertility measured against a genuine local tokenizer;
* chrF translation scoring against engineer-authored courtesy references
  (with an explicit refusal for Ga/Fante/Dagbani until native-speaker
  references exist - no fabrication);
* genuine WER/CER implementations verified on classic examples;
* honest speech capability status (no provider wired -> unavailable);
* comprehension scoring with no native-review claim.
"""
from __future__ import annotations

from pathlib import Path

import pytest

torch = pytest.importorskip("torch", reason="tokenizer fertility needs torch")
transformers = pytest.importorskip("transformers", reason="tokenizer needed")

from lightworld_ai.languages.capability_eval import (
    COURTESY_REFERENCES,
    CapabilityEvalError,
    cer,
    chrf_score,
    evaluate_asr_pairs,
    evaluate_comprehension,
    evaluate_translation,
    speech_capabilities_status,
    tokenizer_fertility,
    wer,
)
from lightworld_ai.languages.resources import (
    LANGUAGE_RESOURCES,
    RESOURCE_STATUS_NONCOMMERCIAL,
    RESOURCE_STATUS_PERMITTED,
    RESOURCE_STATUS_UNVERIFIED,
    commercially_permitted_resources,
    coverage_report,
    validate_language_resources,
)
from test_genuine_inference_d008 import (
    _build_tiny_model_artifact,
)


# ----------------------------------------------------------------------
# resource register
# ----------------------------------------------------------------------
def test_language_resource_register_is_valid() -> None:
    assert validate_language_resources() == []


def test_common_voice_twi_is_commercially_permitted_cc0() -> None:
    cv_twi = next(
        r for r in LANGUAGE_RESOURCES if r.resource_id == "RES-CV-TWI-CC0"
    )
    assert cv_twi.status == RESOURCE_STATUS_PERMITTED
    assert "CC0" in cv_twi.license
    permitted = commercially_permitted_resources("twi")
    assert any(r.resource_id == "RES-CV-TWI-CC0" for r in permitted)


def test_ghananlp_corpora_are_noncommercial_only() -> None:
    corpus = next(
        r for r in LANGUAGE_RESOURCES if r.resource_id == "RES-GHANANLP-GHANA-CORPUS"
    )
    assert corpus.status == RESOURCE_STATUS_NONCOMMERCIAL
    assert "NC" in corpus.license
    assert corpus.resource_id not in {
        r.resource_id for r in commercially_permitted_resources()
    }


def test_unverified_resources_block_usage() -> None:
    for resource in LANGUAGE_RESOURCES:
        if resource.status == RESOURCE_STATUS_UNVERIFIED:
            assert resource.resource_id not in {
                r.resource_id for r in commercially_permitted_resources()
            }
            assert resource.license == "UNVERIFIED"


def test_coverage_report_is_honest() -> None:
    report = coverage_report()
    # Twi has ONE commercially permitted resource (Common Voice CC0)
    assert report["twi"]["commercially_permitted_resources"] == ["RES-CV-TWI-CC0"]
    # Ga/Fante/Dagbani have NONE permitted yet
    assert report["gaa"]["commercially_permitted_resources"] == []
    assert report["fat"]["commercially_permitted_resources"] == []
    assert report["dag"]["commercially_permitted_resources"] == []
    # the NC/unverified resources for twi are recorded honestly
    assert "RES-GHANANLP-GHANA-CORPUS" in report["twi"]["unverified_or_nc_resources"]
    assert "RES-MGHANA-ST" in report["twi"]["unverified_or_nc_resources"]
    assert report["fat"]["commercially_permitted_resources"] == []
    assert report["fat"]["unverified_or_nc_resources"] == []


# ----------------------------------------------------------------------
# tokenizer fertility (genuine local tokenizer)
# ----------------------------------------------------------------------
def test_tokenizer_fertility_measured_on_genuine_tokenizer(
    tmp_path: Path,
) -> None:
    artifact = _build_tiny_model_artifact(tmp_path / "tiny-model")
    samples = {
        "tw": "Medaase Akwaaba ɛte sɛn",
        "en": "hello world this is a test",
    }
    results = tokenizer_fertility(artifact, samples)
    by_language = {r.language: r for r in results}
    assert by_language["tw"].tokens > 0
    assert by_language["tw"].words == 4
    assert by_language["tw"].tokens_per_word > 0
    # the tiny WordLevel tokenizer (34-token vocab) has NO Twi coverage:
    # every Twi word encodes to <unk> - an honest, measurable signal
    assert by_language["tw"].unknown_word_rate == 1.0
    assert by_language["en"].unknown_word_rate < 1.0
    assert by_language["tw"].tokenizer_identity


def test_tokenizer_fertility_refuses_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(CapabilityEvalError, match="not found"):
        tokenizer_fertility(tmp_path / "absent", {"tw": "Medaase"})


# ----------------------------------------------------------------------
# translation scoring
# ----------------------------------------------------------------------
def test_chrf_perfect_and_wrong_matches() -> None:
    assert chrf_score("thank you", "thank you") == pytest.approx(1.0)
    assert chrf_score("thank you", "good evening") < 0.5
    assert chrf_score("", "anything") == 0.0


def test_engineer_authored_courtesy_evaluation() -> None:
    result = evaluate_translation(
        "tw",
        ["thank you", "welcome", "how are you"],
    )
    assert result.reference_origin == "engineer-authored"
    assert result.exact_matches == 3
    assert result.chrf == pytest.approx(1.0)
    # native-review claim is NEVER made
    assert result.to_dict()["native_review_claimed"] is False


def test_ewe_partial_match_records_honest_score() -> None:
    result = evaluate_translation("ee", ["thank you", "welcome"])
    assert result.cases == 2
    assert result.exact_matches == 2


def test_ga_fante_dagbani_refuse_without_native_references() -> None:
    for language in ("gaa", "fat", "dag"):
        with pytest.raises(CapabilityEvalError, match="native-speaker authoring"):
            evaluate_translation(language, ["..."])
    assert set(COURTESY_REFERENCES) == {"tw", "ee"}


def test_native_provided_references_are_labelled() -> None:
    result = evaluate_translation(
        "dag",
        ["naa godi"],
        references=[("Question", "naa godi")],
    )
    assert result.reference_origin == "native-speaker-authored"


def test_length_mismatch_is_refused() -> None:
    with pytest.raises(CapabilityEvalError, match="must match"):
        evaluate_translation("tw", ["thank you"])


# ----------------------------------------------------------------------
# WER / CER genuine implementations
# ----------------------------------------------------------------------
def test_wer_classic_examples() -> None:
    assert wer("the cat sat on the mat", "the cat sat on the mat") == 0.0
    # one substitution out of six words
    assert wer("the cat sat on the mat", "the dog sat on the mat") == pytest.approx(1 / 6)
    # "the cat" vs "the the cat": one insertion out of two reference words
    assert wer("the cat", "the the cat") == pytest.approx(0.5)


def test_cer_examples() -> None:
    assert cer("medaase", "medaase") == 0.0
    assert cer("medaase", "medase") == pytest.approx(1 / 7)
    assert cer("", "x") == 1.0


def test_asr_pair_aggregation() -> None:
    results = evaluate_asr_pairs(
        [
            ("medaase", "medaase"),
            ("akwaaba", "akwaba"),
        ]
    )
    by_metric = {r.metric: r for r in results}
    assert by_metric["wer"].available is True
    assert by_metric["wer"].value == pytest.approx(0.5)
    assert by_metric["cer"].value > 0


# ----------------------------------------------------------------------
# honest speech capability status
# ----------------------------------------------------------------------
def test_speech_status_honest_without_providers() -> None:
    status = speech_capabilities_status(None, None)
    assert status["asr_evaluation"]["available"] is False
    assert "no real ASR provider" in status["asr_evaluation"]["reason"]
    assert status["tts_evaluation"]["available"] is False
    assert status["native_speaker_review_claimed"] is False
    assert status["languages_pending_native_reference_authoring"] == ["gaa", "fat", "dag"]


# ----------------------------------------------------------------------
# comprehension
# ----------------------------------------------------------------------
def test_comprehension_scoring_without_native_claims() -> None:
    from lightworld_ai.languages.capability_eval import ComprehensionItem

    items = [
        ComprehensionItem(
            language="tw",
            question="'Medaase' wɔ kasa bɛn mu? A) English B) Twi C) Ga",
            options=("English", "Twi", "Ga"),
            answer_index=1,
            origin="engineer-authored",
        ),
    ]
    result = evaluate_comprehension(items, {"'Medaase' wɔ kasa bɛn mu? A) English B) Twi C) Ga": 1})
    assert result["accuracy"] == 1.0
    assert result["native_review_claimed"] is False
    wrong = evaluate_comprehension(items, {"'Medaase' wɔ kasa bɛn mu? A) English B) Twi C) Ga": 0})
    assert wrong["accuracy"] == 0.0


def test_comprehension_refuses_empty_items() -> None:
    with pytest.raises(CapabilityEvalError, match="no comprehension items"):
        evaluate_comprehension([], {})
