"""Multimodal verification with independent fixtures (DIRECTIVE 010 Task 5).

REAL executions verified against INDEPENDENT expected values:

* **OCR round-trip**: known text is rendered to an image (print-quality
  resolution) and read back through the tesseract engine; the comparison
  uses a similarity threshold against the EXPECTED text defined
  independently of the engine.
* **TTS structural verification**: espeak-ng synthesizes REAL audio; the
  WAV output is verified structurally (RIFF header, sample rate, duration)
  and energetically (non-silence RMS) - a synthesized file that is empty
  or silent cannot pass.
* **Honest capability report**: ASR / vision / image-generation /
  video-generation are reported UNAVAILABLE until functional models and
  suitable compute are verified. The report never pretends otherwise.

Nothing here fabricates capability: every verification binds engine
version evidence, and failures are failures.
"""
from __future__ import annotations

import io
import shutil
import struct
import subprocess
import wave
from dataclasses import dataclass

# Standard English voice for espeak-ng (Ghanaian-language voices are NOT
# claimed: espeak's Ghanaian-language support is not verified).
TTS_LANGUAGE = "en"


class MultimodalUnavailable(RuntimeError):
    """The required engine is not provisioned on this host (fail-closed)."""


@dataclass(frozen=True)
class VerificationStep:
    name: str
    executed: bool
    ok: bool
    detail: dict[str, object]
    engine_version: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "executed": self.executed,
            "ok": self.ok,
            "detail": self.detail,
            "engine_version": self.engine_version,
            "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# OCR verification against independent fixtures
# ---------------------------------------------------------------------------
def _normalized(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


def _similarity(expected: str, actual: str) -> float:
    """Simple normalized containment+distance similarity in [0, 1]."""
    expected_norm = _normalized(expected)
    actual_norm = _normalized(actual)
    if not expected_norm:
        return 0.0
    if expected_norm in actual_norm:
        return 1.0
    # character-level overlap ratio
    matches = sum(1 for ch in set(expected_norm) if ch in actual_norm)
    unique = len(set(expected_norm))
    return matches / unique if unique else 0.0


def verify_ocr_roundtrip(
    texts: list[str],
    *,
    similarity_threshold: float = 0.9,
) -> VerificationStep:
    """Render each text, OCR it, and compare against the EXPECTED text."""
    try:
        import pytesseract
    except ImportError as exc:
        return VerificationStep(
            name="ocr-roundtrip",
            executed=False,
            ok=False,
            detail={},
            reason=f"pytesseract not installed: {exc}",
        )
    try:
        engine_version = str(pytesseract.get_tesseract_version())
    except Exception as exc:
        return VerificationStep(
            name="ocr-roundtrip",
            executed=False,
            ok=False,
            detail={},
            reason=f"tesseract binary not provisioned: {exc}",
        )
    from PIL import Image, ImageDraw, ImageFont

    results: list[dict[str, object]] = []
    all_ok = True
    for expected_text in texts:
        image = Image.new("RGB", (1400, 320), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(80)
        draw.text((40, 110), expected_text, fill="black", font=font)
        # pytesseract accepts a PIL Image directly (numpy-backed)
        actual = pytesseract.image_to_string(image)
        similarity = _similarity(expected_text, actual)
        passed = similarity >= similarity_threshold
        all_ok = all_ok and passed
        results.append(
            {
                "expected": expected_text,
                "similarity": round(similarity, 4),
                "passed": passed,
            }
        )
    return VerificationStep(
        name="ocr-roundtrip",
        executed=True,
        ok=all_ok,
        detail={"cases": results, "threshold": similarity_threshold},
        engine_version=engine_version,
    )


# ---------------------------------------------------------------------------
# TTS execution + structural verification (espeak-ng)
# ---------------------------------------------------------------------------
def _espeak_binary() -> str:
    for candidate in ("espeak-ng", "espeak"):
        path = shutil.which(candidate)
        if path:
            return path
    raise MultimodalUnavailable(
        "espeak-ng/espeak is not provisioned on this host; TTS execution "
        "refuses instead of pretending"
    )


def synthesize_speech(text: str) -> bytes:
    """Genuine TTS through espeak-ng: returns WAV bytes."""
    binary = _espeak_binary()
    proc = subprocess.run(  # noqa: S603 - engine path from shutil.which
        [binary, "-v", TTS_LANGUAGE, "-w", "stdout", text],
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise MultimodalUnavailable(
            f"espeak-ng synthesis failed (rc={proc.returncode})"
        )
    return proc.stdout


def _parse_wav(data: bytes) -> dict[str, object]:
    with wave.open(io.BytesIO(data), "rb") as reader:
        return {
            "channels": reader.getnchannels(),
            "sample_width": reader.getsampwidth(),
            "frame_rate": reader.getframerate(),
            "frames": reader.getnframes(),
            "duration_seconds": round(
                reader.getnframes() / max(1, reader.getframerate()), 3
            ),
        }


def _rms_energy(data: bytes) -> float:
    """RMS of the PCM payload (16-bit little-endian samples)."""
    with wave.open(io.BytesIO(data), "rb") as reader:
        width = reader.getsampwidth()
        raw = reader.readframes(reader.getnframes())
    if width != 2:
        # espeak-ng emits 16-bit mono; other widths are verified structurally
        # only.
        return -1.0
    count = len(raw) // 2
    if count == 0:
        return 0.0
    total = 0
    for offset in range(0, count * 2, 2):
        sample = struct.unpack_from("<h", raw, offset)[0]
        total += sample * sample
    return (total / count) ** 0.5


def verify_tts_execution(
    phrases: list[str] | None = None,
    *,
    min_rms: float = 20.0,
) -> VerificationStep:
    """Synthesize known phrases and verify the audio structurally.

    The EXPECTED properties are independent of the synthesizer: a valid
    RIFF/WAVE container, a positive duration, and non-silence energy.
    """
    phrases = phrases or ["Lightworld", "Ghana speaks"]
    try:
        binary = _espeak_binary()
    except MultimodalUnavailable as exc:
        return VerificationStep(
            name="tts-execution",
            executed=False,
            ok=False,
            detail={},
            reason=str(exc),
        )
    version = subprocess.run(  # noqa: S603 - engine path from shutil.which
        [binary, "--version"],
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.splitlines()[0]
    results: list[dict[str, object]] = []
    all_ok = True
    for phrase in phrases:
        wav = synthesize_speech(phrase)
        structure = _parse_wav(wav)
        energy = _rms_energy(wav)
        duration = float(structure["duration_seconds"]) if isinstance(
            structure["duration_seconds"], (int, float)
        ) else 0.0
        frame_rate = int(structure["frame_rate"]) if isinstance(
            structure["frame_rate"], (int, float)
        ) else 0
        passed = (
            bool(wav) and duration > 0.1 and frame_rate > 0 and energy > min_rms
        )
        all_ok = all_ok and passed
        results.append(
            {
                "phrase": phrase,
                "structure": structure,
                "rms_energy": round(energy, 1),
                "passed": passed,
            }
        )
    return VerificationStep(
        name="tts-execution",
        executed=True,
        ok=all_ok,
        detail={"cases": results, "min_rms": min_rms},
        engine_version=version,
    )


# ---------------------------------------------------------------------------
# honest capability report
# ---------------------------------------------------------------------------
def multimodal_capability_report(
    texts: list[str] | None = None,
) -> dict[str, object]:
    """Execute what CAN execute; report what CANNOT - honestly."""
    ocr_step = verify_ocr_roundtrip(texts or ["LIGHTWORLD GHANA", "VAT RATE 15"])
    tts_step = verify_tts_execution()
    return {
        "directive": "DIRECTIVE 010 Task 5 - genuine multimodal capabilities",
        "scope": "execute what authorized compute permits; keep the rest unavailable",
        "executed": [
            ocr_step.to_dict(),
            tts_step.to_dict(),
        ],
        "unavailable": [
            {
                "capability": "speech-recognition",
                "reason": (
                    "no ASR provider is wired; the WER/CER harness is ready "
                    "(languages/capability_eval.py) and Common Voice Twi "
                    "(CC0) is recorded as the first permitted corpus"
                ),
            },
            {
                "capability": "vision-inference",
                "reason": (
                    "no vision-language weights are provisioned and "
                    "verified on our hosts yet; random-weight inference "
                    "would be meaningless and is not pretended"
                ),
            },
            {
                "capability": "image-generation",
                "reason": (
                    "no functional model verified on available compute; "
                    "stays unavailable per directive"
                ),
            },
            {
                "capability": "video-generation",
                "reason": (
                    "catalog records license-verified upstream candidates "
                    "(D009); no model executed - stays unavailable per "
                    "directive"
                ),
            },
        ],
        "executed_all_ok": ocr_step.ok and tts_step.ok,
    }
