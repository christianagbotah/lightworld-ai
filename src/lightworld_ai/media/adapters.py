"""Local open-weight runtime adapters for media capabilities (DIRECTIVE 008 Task 5).

Implements the researched candidates (docs/MULTIMODAL_MODEL_RESEARCH.md)
as LOCAL, operator-provisioned runtime adapters with the same fail-closed
discipline as the model-serving and training runtimes:

  * every adapter REFUSES to construct without its engine libraries -
    no silent substitution, no fabricated capability;
  * every adapter binds to a LOCAL model directory provisioned by the
    operator (no auto-download; nothing lands on the shared production
    VPS implicitly); the directory's combined sha256 is recorded into job
    provenance so outputs are traceable to the exact weights;
  * the media provider REGISTRY stays EMPTY by default: adapters are only
    registered through explicit operator configuration, and job
    submission keeps refusing honestly until then.

Engine kinds and honesty:
  * ``tesseract`` - the classic offline OCR engine (Apache-2.0).
  * ``transformers`` - HF transformers pipelines (SmolVLM/Qwen2.5-VL for
    vision+OCR+image-understanding, Whisper for ASR, MADLAD-400 for
    translation) driven from local weights.
  * ``diffusers`` - FLUX.1-schnell (Apache-2.0) image generation from
    local weights.
  * ``kokoro`` - Kokoro 82M TTS (Apache-2.0) from local weights.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from lightworld_ai.media.providers import MediaProvider


# ----------------------------------------------------------------------
# The researched candidate catalog (research-only, nothing activated)
# ----------------------------------------------------------------------
class ModelCandidate:
    """One researched open-weight candidate (license-verified, research-only)."""

    def __init__(
        self,
        *,
        upstream_id: str,
        license: str,
        commercial: bool,
        size_class: str,
        notes: str = "",
        excluded: bool = False,
    ) -> None:
        self.upstream_id = upstream_id
        self.license = license
        self.commercial = commercial
        self.size_class = size_class
        self.notes = notes
        self.excluded = excluded

    def to_dict(self) -> dict[str, object]:
        return {
            "upstream_id": self.upstream_id,
            "license": self.license,
            "commercial_use": self.commercial,
            "size_class": self.size_class,
            "excluded": self.excluded,
            "notes": self.notes,
        }


MODEL_CATALOG: dict[str, list[ModelCandidate]] = {
    "ocr": [
        ModelCandidate(
            upstream_id="PaddleOCR/PP-OCRv6",
            license="Apache-2.0",
            commercial=True,
            size_class="1.5M-34.5M",
        ),
        ModelCandidate(
            upstream_id="tesseract-ocr (engine)",
            license="Apache-2.0",
            commercial=True,
            size_class="engine+langs",
        ),
        ModelCandidate(
            upstream_id="Qwen/Qwen2.5-VL-3B-Instruct",
            license="Apache-2.0",
            commercial=True,
            size_class="3B",
            notes="VLM with strong document OCR; heavier than engine OCR",
        ),
    ],
    "image-understanding": [
        ModelCandidate(
            upstream_id="HuggingFaceTB/SmolVLM2-2.2B-Instruct",
            license="Apache-2.0",
            commercial=True,
            size_class="2.2B",
        ),
        ModelCandidate(
            upstream_id="HuggingFaceTB/SmolVLM2-500M-Instruct",
            license="Apache-2.0",
            commercial=True,
            size_class="500M",
        ),
        ModelCandidate(
            upstream_id="Qwen/Qwen2.5-VL-3B-Instruct",
            license="Apache-2.0",
            commercial=True,
            size_class="3B",
        ),
    ],
    "image-editing": [
        ModelCandidate(
            upstream_id="black-forest-labs/FLUX.1-schnell + instruction pipeline",
            license="Apache-2.0 (schnell)",
            commercial=True,
            size_class="12B",
            notes="schnell variant only; dev variant is non-commercial",
        ),
    ],
    "text-to-image": [
        ModelCandidate(
            upstream_id="black-forest-labs/FLUX.1-schnell",
            license="Apache-2.0",
            commercial=True,
            size_class="12B",
        ),
        ModelCandidate(
            upstream_id="EXCLUDED black-forest-labs/FLUX.1-dev",
            license="FLUX.1-dev Non-Commercial License",
            commercial=False,
            size_class="12B",
            excluded=True,
            notes="non-commercial license; recorded as excluded",
        ),
        ModelCandidate(
            upstream_id="stabilityai/stable-diffusion-xl (OpenRAIL++-M)",
            license="OpenRAIL++-M (use-restriction)",
            commercial=True,
            size_class="3.5B",
            notes="commercial use allowed under Acceptable Use Policy terms",
        ),
    ],
    "speech-recognition": [
        ModelCandidate(
            upstream_id="openai/whisper-large-v3",
            license="MIT (weights) / Apache-2.0 (large-v3)",
            commercial=True,
            size_class="1.5B",
        ),
        ModelCandidate(
            upstream_id="SYSTRAN/faster-whisper-large-v3",
            license="MIT",
            commercial=True,
            size_class="1.5B",
        ),
        ModelCandidate(
            upstream_id="moonshine (current models)",
            license="MIT",
            commercial=True,
            size_class="1M-61M",
            notes="very low latency; legacy non-English models excluded (community license)",
        ),
        ModelCandidate(
            upstream_id="Qwen/Qwen3-ASR-1.7B",
            license="Apache-2.0",
            commercial=True,
            size_class="1.7B",
            notes="52 languages/dialects",
        ),
    ],
    "text-to-speech": [
        ModelCandidate(
            upstream_id="kokoro 82M",
            license="Apache-2.0 (weights + library)",
            commercial=True,
            size_class="82M",
        ),
        ModelCandidate(
            upstream_id="hexgrad/Kokoro-82M",
            license="Apache-2.0",
            commercial=True,
            size_class="82M",
        ),
        ModelCandidate(
            upstream_id="rhasspy/piper",
            license="MIT (code); per-voice licenses vary",
            commercial=True,
            size_class="small",
            notes="license must be re-verified per voice before activation",
        ),
    ],
    "speech-translation": [
        ModelCandidate(
            upstream_id="google/madlad400-3b-mt",
            license="Apache-2.0",
            commercial=True,
            size_class="3B",
            notes="T5-based; 400+ languages",
        ),
        ModelCandidate(
            upstream_id="google/madlad400-10b-mt",
            license="Apache-2.0",
            commercial=True,
            size_class="10B",
        ),
        ModelCandidate(
            upstream_id="facebook/m2m100_418M",
            license="MIT",
            commercial=True,
            size_class="418M",
        ),
        ModelCandidate(
            upstream_id="Helsinki-NLP/opus-mt (per pair)",
            license="CC-BY 4.0",
            commercial=True,
            size_class="per-pair",
            notes="commercial use with attribution",
        ),
        ModelCandidate(
            upstream_id="EXCLUDED facebook/nllb-200-distilled-600M",
            license="CC-BY-NC 4.0",
            commercial=False,
            size_class="600M",
            excluded=True,
            notes="non-commercial license; recorded as excluded",
        ),
    ],
}


def catalog_payload() -> dict[str, list[dict[str, object]]]:
    """The researched catalog for the capability matrix endpoint."""
    return {
        capability: [candidate.to_dict() for candidate in candidates]
        for capability, candidates in MODEL_CATALOG.items()
    }


# ----------------------------------------------------------------------
# Local artifact binding shared by all adapters
# ----------------------------------------------------------------------
class AdapterUnavailable(RuntimeError):
    """The adapter refused to construct (fail-closed)."""


def bind_local_artifact(model_dir: Path | str) -> dict[str, object]:
    """Hash an operator-provisioned local model directory for provenance.

    The adapter records the combined sha256 of the artifact files (sorted
    relative paths) so every job result is traceable to the exact local
    weights that produced it. The directory must exist and contain at
    least one file.
    """
    directory = Path(model_dir)
    if not directory.is_dir():
        raise AdapterUnavailable(
            f"local model directory not found: {directory} (adapters bind "
            "operator-provisioned weights; nothing auto-downloads)"
        )
    records: list[tuple[str, int, str]] = []
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise AdapterUnavailable("model directories with symlinks are refused")
        if not path.is_file():
            continue
        data = path.read_bytes()
        records.append(
            (
                str(path.relative_to(directory)),
                len(data),
                hashlib.sha256(data).hexdigest(),
            )
        )
    if not records:
        raise AdapterUnavailable(f"local model directory is empty: {directory}")
    combined = hashlib.sha256()
    for relative_path, size, digest in records:
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    return {
        "model_dir": str(directory),
        "combined_sha256": combined.hexdigest(),
        "file_count": len(records),
        "total_bytes": sum(size for _p, size, _d in records),
    }


class LocalOpenWeightMediaAdapter(MediaProvider):
    """Base adapter: local weights + lazy engine import + honest provenance."""

    capability: str = ""
    engine: str = "unknown"

    def __init__(self, model_dir: Path | str) -> None:
        self._binding = bind_local_artifact(model_dir)
        self._engine_object: Any = None
        # Plain writable attribute (the provider protocol declares a
        # settable ``name``); derived from engine + capability.
        self.name = f"{self.engine}-{self.capability}"

    def binding_payload(self) -> dict[str, object]:
        return dict(self._binding)

    def _require_engine(self) -> Any:
        if self._engine_object is None:
            raise AdapterUnavailable(
                f"engine {self.engine!r} is not initialized; the adapter "
                "refuses to run (fail-closed)"
            )
        return self._engine_object


def _try_imports(*modules: str) -> None:
    """Fail-closed import gate for adapter construction."""
    import builtins

    for module in modules:
        try:
            builtins.__import__(module)
        except ImportError as exc:
            raise AdapterUnavailable(
                f"engine library {module!r} is not installed; the "
                f"{engine_name_for(modules)} adapter refuses to construct "
                "(no substitution, no simulated capability)"
            ) from exc


def engine_name_for(modules: tuple[str, ...] | list[str]) -> str:
    return "+".join(modules)


# ----------------------------------------------------------------------
# Concrete adapters (engines lazy; all require local weights)
# ----------------------------------------------------------------------
class TransformersVisionAdapter(LocalOpenWeightMediaAdapter):
    """Image understanding + OCR through a local VLM (SmolVLM / Qwen2.5-VL)."""

    capability = "image-understanding"
    engine = "transformers"

    def __init__(self, model_dir: Path | str, *, ocr_mode: bool = False) -> None:
        _try_imports("torch", "transformers")
        super().__init__(model_dir)
        import transformers

        self._transformers = transformers
        if ocr_mode:
            self.capability = "ocr"

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        from PIL import Image

        image_path = str(params.get("image_path", ""))
        prompt = str(params.get("prompt", "Describe this image."))
        if not image_path:
            raise AdapterUnavailable("params.image_path is required")
        image = Image.open(image_path)
        processor = self._transformers.AutoProcessor.from_pretrained(
            self._binding["model_dir"]
        )
        # transformers 5.x renamed AutoModelForVision2Seq to
        # AutoModelForImageTextToText; resolve whichever exists so the
        # adapter works across both generations.
        transformers_api: Any = self._transformers
        vision_cls = getattr(
            transformers_api, "AutoModelForImageTextToText", None
        ) or getattr(transformers_api, "AutoModelForVision2Seq", None)
        if vision_cls is None:
            raise AdapterUnavailable(
                "no vision-language model class in this transformers build"
            )
        model = vision_cls.from_pretrained(self._binding["model_dir"])
        inputs = processor(images=image, text=prompt, return_tensors="pt")
        outputs = model.generate(
            **inputs, max_new_tokens=int(params.get("max_new_tokens", 128))
        )
        text = processor.batch_decode(outputs, skip_special_tokens=True)[0]
        return {
            "text": text,
            "engine": self.engine,
            "binding": self.binding_payload(),
        }


class TesseractOcrAdapter(LocalOpenWeightMediaAdapter):
    """OCR through the classic offline Tesseract engine."""

    capability = "ocr"
    engine = "tesseract"

    def __init__(self, model_dir: Path | str, *, language: str = "eng") -> None:
        # Tesseract ships language data with the OS package; the model_dir
        # records any additional traineddata files the operator provisions.
        _try_imports("pytesseract")
        super().__init__(model_dir)
        import pytesseract

        # The ENGINE BINARY must be present too (the library alone proves
        # nothing); a missing binary refuses construction fail-closed.
        try:
            pytesseract.get_tesseract_version()
        except Exception as exc:  # pragma: no cover - binary absent
            raise AdapterUnavailable(
                "the tesseract engine binary is not available on this "
                "host; the OCR adapter refuses to construct"
            ) from exc
        self._pytesseract = pytesseract
        self._language = language

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        image_path = str(params.get("image_path", ""))
        if not image_path:
            raise AdapterUnavailable("params.image_path is required")
        text = self._pytesseract.image_to_string(
            image_path, lang=str(params.get("language", self._language))
        )
        return {"text": text, "engine": self.engine, "binding": self.binding_payload()}


class DiffusersImageAdapter(LocalOpenWeightMediaAdapter):
    """Text-to-image / image-editing through local FLUX.1-schnell weights."""

    capability = "text-to-image"
    engine = "diffusers"

    def __init__(self, model_dir: Path | str, *, steps: int = 4) -> None:
        _try_imports("torch", "diffusers")
        super().__init__(model_dir)
        import diffusers

        self._diffusers = diffusers
        self._steps = steps

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        prompt = str(params.get("prompt", ""))
        if not prompt:
            raise AdapterUnavailable("params.prompt is required")
        import asyncio

        pipeline = self._diffusers.FluxPipeline.from_pretrained(
            str(self._binding["model_dir"])
        )
        steps = int(params.get("num_inference_steps", self._steps))
        output_path = str(params.get("output_path", ""))

        def _generate() -> str:
            image = pipeline(prompt=prompt, num_inference_steps=steps).images[0]
            if output_path:
                image.save(output_path)
            return output_path

        saved_to = await asyncio.to_thread(_generate)
        return {
            "prompt": prompt,
            "num_inference_steps": steps,
            "engine": self.engine,
            "binding": self.binding_payload(),
            "output_path": saved_to,
        }


class WhisperAsrAdapter(LocalOpenWeightMediaAdapter):
    """Speech recognition through local Whisper weights (transformers)."""

    capability = "speech-recognition"
    engine = "transformers"

    def __init__(self, model_dir: Path | str) -> None:
        _try_imports("torch", "transformers")
        super().__init__(model_dir)
        import transformers

        self._transformers = transformers

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        audio_path = str(params.get("audio_path", ""))
        if not audio_path:
            raise AdapterUnavailable("params.audio_path is required")
        recognizer = self._transformers.pipeline(
            "automatic-speech-recognition",
            model=str(self._binding["model_dir"]),
        )
        result = recognizer(audio_path)
        # transformers types pipeline output as a list; a single string
        # input returns one dict at runtime (5.x typing mismatch).
        if isinstance(result, list):
            text = str(result[0].get("text", "")) if result else ""
        else:
            text = str(result.get("text", ""))
        return {
            "text": text,
            "engine": self.engine,
            "binding": self.binding_payload(),
        }


class KokoroTtsAdapter(LocalOpenWeightMediaAdapter):
    """Speech synthesis through local Kokoro 82M weights."""

    capability = "text-to-speech"
    engine = "kokoro"

    def __init__(self, model_dir: Path | str, *, voice: str = "af_heart") -> None:
        _try_imports("kokoro")
        super().__init__(model_dir)
        import kokoro

        self._kokoro = kokoro
        self._voice = voice

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        text = str(params.get("text", ""))
        if not text:
            raise AdapterUnavailable("params.text is required")
        pipeline = self._kokoro.KPipeline(lang_code=str(params.get("lang_code", "a")))
        audio, _info = pipeline(
            text, voice=str(params.get("voice", self._voice)), speed=1.0
        )
        return {
            "audio_samples": len(audio),
            "engine": self.engine,
            "binding": self.binding_payload(),
        }


class MadladTranslationAdapter(LocalOpenWeightMediaAdapter):
    """Text translation through local MADLAD-400 weights (transformers T5)."""

    capability = "speech-translation"
    engine = "transformers"

    def __init__(self, model_dir: Path | str) -> None:
        _try_imports("torch", "transformers")
        super().__init__(model_dir)
        import transformers

        self._transformers = transformers

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        text = str(params.get("text", ""))
        source = str(params.get("source_language", "en"))
        target = str(params.get("target_language", "ak"))
        if not text:
            raise AdapterUnavailable("params.text is required")
        tokenizer = self._transformers.AutoTokenizer.from_pretrained(
            str(self._binding["model_dir"]), src_lang=source
        )
        model = self._transformers.AutoModelForSeq2SeqLM.from_pretrained(
            str(self._binding["model_dir"])
        )
        tokens = tokenizer(f"<2{target}> {text}", return_tensors="pt")
        outputs = model.generate(**tokens, max_new_tokens=int(params.get("max_new_tokens", 256)))
        translated = tokenizer.decode(outputs[0], skip_special_tokens=True)
        return {
            "text": translated,
            "source_language": source,
            "target_language": target,
            "engine": self.engine,
            "binding": self.binding_payload(),
        }


def build_researched_adapters(
    *, capability: str, model_dir: Path | str, **options: object
) -> LocalOpenWeightMediaAdapter:
    """Construct an adapter for a researched capability from LOCAL weights.

    Fail-closed: unknown capability or missing engine libraries raise
    :class:`AdapterUnavailable` (never a silent substitution). Activation
    into the provider registry is a separate, explicit operator step.
    """
    builders: dict[str, type[LocalOpenWeightMediaAdapter]] = {
        "ocr": TesseractOcrAdapter,
        "image-understanding": TransformersVisionAdapter,
        "text-to-image": DiffusersImageAdapter,
        "image-editing": DiffusersImageAdapter,
        "speech-recognition": WhisperAsrAdapter,
        "text-to-speech": KokoroTtsAdapter,
        "speech-translation": MadladTranslationAdapter,
    }
    builder = builders.get(capability)
    if builder is None:
        raise AdapterUnavailable(
            f"no researched local adapter for capability {capability!r}"
        )
    if builder is TesseractOcrAdapter:
        return builder(model_dir, language=str(options.get("language", "eng")))
    if builder is TransformersVisionAdapter:
        return builder(model_dir, ocr_mode=bool(options.get("ocr_mode", False)))
    return builder(model_dir)


__all__ = [
    "MODEL_CATALOG",
    "AdapterUnavailable",
    "DiffusersImageAdapter",
    "KokoroTtsAdapter",
    "LocalOpenWeightMediaAdapter",
    "MadladTranslationAdapter",
    "ModelCandidate",
    "TesseractOcrAdapter",
    "TransformersVisionAdapter",
    "WhisperAsrAdapter",
    "bind_local_artifact",
    "build_researched_adapters",
    "catalog_payload",
]
