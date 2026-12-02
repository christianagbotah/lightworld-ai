

# ----------------------------------------------------------------------
# D013 Task 3: code-switching detection (routing signal, no fluency claim)
# ----------------------------------------------------------------------

from lightworld_ai.languages.multilingual import detect_code_switching


def test_twi_english_code_switching_is_detected() -> None:
    signal = detect_code_switching(
        "Please medaase, ɛte sɛn? I want to know about the levy rate"
    )
    assert signal.detected is True
    assert signal.primary_ghanaian == "tw"
    assert signal.mixed_with_english is True
    assert "not a fluency claim" in signal.note
    payload = signal.to_dict()
    assert payload["detected"] is True
    assert payload["primary_ghanaian"] == "tw"


def test_pure_english_is_not_code_switching() -> None:
    signal = detect_code_switching("What is the levy rate in Ghana today")
    assert signal.detected is False
    assert signal.primary_ghanaian == ""
    assert signal.mixed_with_english is False


def test_single_marker_alone_is_not_detection() -> None:
    # conservative: one Ghanaian word alone is not code-switching evidence
    signal = detect_code_switching("Tell me about akwaaba customs")
    assert signal.detected is False


def test_pure_ghanaian_turn_detects_without_english() -> None:
    signal = detect_code_switching("Medaase akwaaba, ɛte sɛn?")
    assert signal.detected is True
    assert signal.mixed_with_english is False


def test_empty_message_is_safe() -> None:
    signal = detect_code_switching("   ")
    assert signal.detected is False
    assert signal.note == "empty message"
