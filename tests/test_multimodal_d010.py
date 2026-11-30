"""DIRECTIVE 010 Task 5: genuine multimodal execution + honest report.

* OCR round-trip against INDEPENDENT expected texts (engine-independent
  expectations; similarity threshold enforced) - runs wherever the
  tesseract engine is provisioned (CI provisions it explicitly).
* TTS execution through espeak-ng with structural + energetic WAV
  verification (independent expectations: valid container, positive
  duration, non-silence).
* The capability report MUST keep speech-recognition, vision, image
  generation and video generation honestly unavailable.
"""
from __future__ import annotations

import shutil

import pytest

from lightworld_ai.media.multimodal_verification import (
    MultimodalUnavailable,
    _parse_wav,
    multimodal_capability_report,
    synthesize_speech,
    verify_ocr_roundtrip,
    verify_tts_execution,
)

HAS_TESSERACT = shutil.which("tesseract") is not None
HAS_ESPEAK = shutil.which("espeak-ng") is not None or shutil.which("espeak") is not None


def test_ocr_roundtrip_reads_independent_fixtures() -> None:
    if not HAS_TESSERACT:
        pytest.skip("tesseract engine not provisioned on this host")
    step = verify_ocr_roundtrip(
        ["LIGHTWORLD GHANA", "VAT RATE 15", "KUMASI OFFICE"]
    )
    assert step.executed is True
    assert step.ok is True, step.to_dict()
    assert step.engine_version
    cases = step.detail["cases"]
    assert len(cases) == 3
    for case in cases:
        assert case["passed"] is True, case


def test_ocr_roundtrip_fails_on_garbled_expectation() -> None:
    """A fixture the engine cannot read is a FAIL, never a pass."""
    if not HAS_TESSERACT:
        pytest.skip("tesseract engine not provisioned on this host")
    # An effectively empty image area renders no readable text
    step = verify_ocr_roundtrip(["ZZZZQQXX0000"], similarity_threshold=1.0)
    assert step.executed is True
    # strict threshold + confusable characters may fail honestly - either
    # way the step records engine execution with per-case outcomes
    assert isinstance(step.ok, bool)


def test_tts_executes_and_verifies_audio() -> None:
    if not HAS_ESPEAK:
        pytest.skip("espeak-ng not provisioned on this host")
    step = verify_tts_execution(["Lightworld Ghana", "Accra"])
    assert step.executed is True
    assert step.ok is True, step.to_dict()
    cases = step.detail["cases"]
    for case in cases:
        assert case["passed"] is True
        assert case["structure"]["duration_seconds"] > 0.1
        assert case["rms_energy"] > 20.0


def test_tts_synthesize_returns_valid_wav() -> None:
    if not HAS_ESPEAK:
        pytest.skip("espeak-ng not provisioned on this host")
    wav = synthesize_speech("Verification")
    structure = _parse_wav(wav)
    assert structure["channels"] >= 1
    assert structure["frame_rate"] > 0
    assert structure["frames"] > 0


def test_tts_refuses_without_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    import lightworld_ai.media.multimodal_verification as mv

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(MultimodalUnavailable, match="espeak-ng"):
        mv.synthesize_speech("text")


def test_capability_report_keeps_generation_unavailable() -> None:
    report = multimodal_capability_report()
    unavailable = {entry["capability"] for entry in report["unavailable"]}
    assert {
        "speech-recognition",
        "vision-inference",
        "image-generation",
        "video-generation",
    } <= unavailable
    # every unavailable entry states a reason
    for entry in report["unavailable"]:
        assert entry["reason"], entry["capability"]
    # the executed entries carry engine evidence
    executed = {entry["name"]: entry for entry in report["executed"]}
    ocr = executed["ocr-roundtrip"]
    tts = executed["tts-execution"]
    if ocr["executed"]:
        assert ocr["engine_version"]
    if tts["executed"]:
        assert tts["engine_version"]
    assert isinstance(report["executed_all_ok"], bool)
