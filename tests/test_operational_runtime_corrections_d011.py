"""DIRECTIVE 011: operational runtime corrections (Task 1 regressions).

Each correction is pinned by its own regression, all on the GENUINE stack
(torch + transformers + safetensors - the same pinned versions CI uses):

1. STREAMING artifact hashing - the genuine engine hashes weight files
   through chunked reads and NEVER retains a whole-file buffer (patching
   ``Path.read_bytes`` to raise does not stop the load), while its
   combined hash still equals the gateway's independent verification and
   the evidence is honestly labelled ``streaming-chunked``.
2. CORRECT BF16/dtype loading - the model is loaded through the canonical
   transformers 5.x ``dtype`` argument (never the deprecated
   ``torch_dtype`` kwarg), with ``low_cpu_mem_usage=True``; ``auto``
   preserves the checkpoint's native precision, ``bfloat16`` is explicit,
   and an unknown dtype refuses construction.
3. MODEL-NATIVE chat-template rendering - a tokenizer with a chat
   template renders the prompt through ``apply_chat_template`` (user
   role, generation prompt, Qwen thinking mode disabled); a tokenizer
   with NO template falls back to the raw prompt and says so.
4. SPECIAL-TOKEN REMOVAL - the streamer is constructed with
   ``skip_special_tokens=True`` so template/control tokens never leak
   into served output.
5. VERBATIM evidence + CONCRETE citation instructions - the journey
   prompts demand verbatim quoting and a bracketed citation.
6. HONEST SEPARATION - ``classify_answer_outcome`` separates answered
   tasks, incorrect answers and safe refusals; refusals are never
   successes and never incorrect answers.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

torch = pytest.importorskip("torch", reason="genuine stack needs torch")
transformers = pytest.importorskip(
    "transformers", reason="genuine stack needs transformers"
)
pytest.importorskip("safetensors", reason="safetensors weights required")

from lightworld_ai.gateway.weight_verification import (  # noqa: E402
    hash_weight_files,
)
from lightworld_ai.serving.engines import (  # noqa: E402
    READ_MODE_STREAMING,
    READ_MODE_WHOLE_FILE,
    ServingEngineError,
    TransformersEngine,
    build_engine,
)
from test_genuine_inference_d008 import _build_tiny_model_artifact  # noqa: E402


@pytest.fixture(scope="module")
def tiny_artifact(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _build_tiny_model_artifact(
        tmp_path_factory.mktemp("d011-corrections") / "tiny-model"
    )


@pytest.fixture(scope="module")
def journey_module() -> object:
    """Load scripts/staging_journey.py as a module for unit testing."""
    spec = importlib.util.spec_from_file_location(
        "staging_journey_d011", REPO_ROOT / "scripts" / "staging_journey.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["staging_journey_d011"] = module
    spec.loader.exec_module(module)
    return module


# ----------------------------------------------------------------------
# Correction 1: streaming artifact hashing (no whole-file retention).
# ----------------------------------------------------------------------
class TestStreamingArtifactHashing:
    def test_genuine_engine_hashes_without_read_bytes(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whole-file reads are forbidden on the genuine load path.

        Patching ``Path.read_bytes`` to raise proves the engine never
        buffers a whole weight file: the streaming hash reads chunks
        through the file handle instead (the deterministic reference
        engine still uses read_bytes BY DESIGN and is labelled so).
        """

        def _forbidden(self: Path) -> bytes:  # pragma: no cover - guard
            raise AssertionError(
                "whole-file read_bytes() during genuine engine load - "
                "streaming hashing regression"
            )

        monkeypatch.setattr(Path, "read_bytes", _forbidden)
        engine = TransformersEngine(context_window_tokens=64)
        evidence = engine.load(tiny_artifact)
        assert evidence.combined_sha256 == hash_weight_files(tiny_artifact)[
            "combined_sha256"
        ]

    def test_streaming_hash_matches_independent_gateway_verification(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        evidence = engine.load(tiny_artifact)
        independent = hash_weight_files(tiny_artifact)
        assert evidence.combined_sha256 == independent["combined_sha256"]
        assert evidence.file_count == int(str(independent["file_count"]))
        assert evidence.total_bytes == int(str(independent["total_bytes"]))

    def test_read_mode_labels_are_honest(
        self, tiny_artifact: Path
    ) -> None:
        genuine = TransformersEngine(context_window_tokens=64)
        genuine_evidence = genuine.load(tiny_artifact)
        assert genuine_evidence.artifact_read_mode == READ_MODE_STREAMING
        from lightworld_ai.serving.engines import ArtifactHashEngine

        reference = ArtifactHashEngine()
        reference_evidence = reference.load(tiny_artifact)
        assert reference_evidence.artifact_read_mode == READ_MODE_WHOLE_FILE

    def test_evidence_serialises_read_mode(self, tiny_artifact: Path) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        payload = engine.load(tiny_artifact).to_dict()
        assert payload["artifact_read_mode"] == READ_MODE_STREAMING


# ----------------------------------------------------------------------
# Correction 2: correct dtype loading (canonical transformers 5.x path).
# ----------------------------------------------------------------------
class TestCorrectDtypeLoading:
    def _spied_model_kwargs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> dict[str, object]:
        import transformers as transformers_api

        seen: dict[str, object] = {}
        real_model_cls = transformers_api.AutoModelForCausalLM

        class _SpyModel:
            @classmethod
            def from_pretrained(cls, *args: object, **kwargs: object) -> object:
                seen.update(kwargs)
                return real_model_cls.from_pretrained(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            transformers_api, "AutoModelForCausalLM", _SpyModel
        )
        return seen

    def test_canonical_dtype_kwarg_with_low_cpu_mem_usage(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._spied_model_kwargs(monkeypatch)
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        assert "dtype" in seen, "model must load through the canonical dtype arg"
        assert "torch_dtype" not in seen, (
            "the deprecated torch_dtype kwarg must never be used "
            "(transformers 5.x warns against it)"
        )
        assert seen.get("low_cpu_mem_usage") is True

    def test_auto_dtype_preserves_native_precision(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._spied_model_kwargs(monkeypatch)
        engine = TransformersEngine(context_window_tokens=64, dtype="auto")
        engine.load(tiny_artifact)
        assert seen.get("dtype") == "auto"

    def test_explicit_bfloat16_dtype(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._spied_model_kwargs(monkeypatch)
        engine = TransformersEngine(context_window_tokens=64, dtype="bfloat16")
        engine.load(tiny_artifact)
        assert seen.get("dtype") == torch.bfloat16

    def test_unknown_dtype_refuses_construction(self) -> None:
        with pytest.raises(ServingEngineError):
            TransformersEngine(dtype="float64")

    def test_build_engine_passes_dtype_and_loaded_dtype_is_evidenced(
        self, tiny_artifact: Path
    ) -> None:
        engine = build_engine(
            "transformers", context_window_tokens=64, dtype="auto"
        )
        engine.load(tiny_artifact)
        assert engine.loaded_dtype  # type: ignore[attr-defined]


# ----------------------------------------------------------------------
# Correction 3: model-native chat-template rendering.
# ----------------------------------------------------------------------
class TestChatTemplateRendering:
    def test_template_rendered_when_available(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        tokenizer = engine._tokenizer
        # A chat template the tokenizer did not ship with is installed
        # explicitly (this simulates a chat-tuned model's native template).
        tokenizer.chat_template = (
            "{% for message in messages %}"
            "{{ message['content'] }}<|end|>"
            "{% endfor %}"
        )
        rendered, mode = engine._render_prompt("What is the VAT rate?")
        assert mode == "model-native-chat-template"
        assert rendered.startswith("What is the VAT rate?")
        assert "<|end|>" in rendered

    def test_no_template_falls_back_to_raw_prompt(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        tokenizer = engine._tokenizer
        tokenizer.chat_template = None
        rendered, mode = engine._render_prompt("Raw base model prompt")
        assert mode == "raw-prompt-no-template"
        assert rendered == "Raw base model prompt"

    async def test_generate_records_template_mode(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(
            context_window_tokens=64, stream_timeout_seconds=30.0
        )
        engine.load(tiny_artifact)
        tokenizer = engine._tokenizer
        tokenizer.chat_template = (
            "{% for message in messages %}"
            "{{ message['content'] }}<|end|>"
            "{% endfor %}"
        )
        chunks: list[str] = []
        async for chunk in engine.generate_stream("hello", max_tokens=2):
            chunks.append(chunk)
        assert engine.last_template_mode in {
            "model-native-chat-template",
            "raw-prompt-no-template",
        }


# ----------------------------------------------------------------------
# Correction 4: special-token removal from generated output.
# ----------------------------------------------------------------------
class TestSpecialTokenRemoval:
    def test_streamer_constructed_with_skip_special_tokens(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import transformers as transformers_api

        seen: dict[str, object] = {}
        real_streamer = transformers_api.TextIteratorStreamer

        class _SpyStreamer(real_streamer):
            def __init__(self, *args: object, **kwargs: object) -> None:
                seen.update(kwargs)
                super().__init__(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            transformers_api, "TextIteratorStreamer", _SpyStreamer
        )
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)

        async def _drive() -> list[str]:
            out: list[str] = []
            async for chunk in engine.generate_stream("hello", max_tokens=2):
                out.append(chunk)
            return out

        chunks = asyncio.run(_drive())
        assert chunks, "generation produced no streamed chunks"
        assert seen.get("skip_special_tokens") is True, (
            "the streamer must decode with skip_special_tokens=True so "
            "template/control tokens never leak into served output"
        )

    def test_no_special_tokens_in_streamed_output(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        tokenizer = engine._tokenizer
        # Give the tokenizer a chat template with control tokens, so any
        # leaked special token would be visible in the streamed text.
        tokenizer.chat_template = (
            "{% for message in messages %}"
            "{{ message['content'] }}<|end|>"
            "{% endfor %}"
        )
        special = {
            str(getattr(tokenizer, "bos_token", "") or ""),
            str(getattr(tokenizer, "eos_token", "") or ""),
            "<|end|>",
        }

        async def _drive() -> str:
            out: list[str] = []
            async for chunk in engine.generate_stream("hello", max_tokens=4):
                out.append(chunk)
            return "".join(out)

        streamed = asyncio.run(_drive())
        for token in special:
            assert token and token not in streamed, (
                f"special token {token!r} leaked into streamed output"
            )


# ----------------------------------------------------------------------
# Correction 5: verbatim evidence + concrete citation instructions.
# ----------------------------------------------------------------------
class TestVerbatimEvidenceAndCitationInstructions:
    def test_answer_instruction_demands_verbatim_quote_and_citation(
        self, journey_module: object
    ) -> None:
        instruction = str(journey_module.ANSWER_INSTRUCTION)
        assert "verbatim" in instruction.lower()
        assert "[1]" in instruction, (
            "the instruction must demand a CONCRETE bracketed citation"
        )

    def test_prompts_carry_the_instruction(
        self, journey_module: object
    ) -> None:
        grounding = str(journey_module.GROUNDING_PROMPT)
        doc_qa = str(journey_module.DOC_QA_PROMPT)
        assert "verbatim" in grounding.lower()
        assert "[1]" in grounding
        assert "verbatim" in doc_qa.lower()
        assert "[1]" in doc_qa


# ----------------------------------------------------------------------
# Correction 6: honest separation of outcomes.
# ----------------------------------------------------------------------
class TestHonestOutcomeSeparation:
    def _classify(
        self, journey_module: object, **overrides: object
    ) -> str:
        defaults: dict[str, object] = {
            "final_content": "Ghana VAT standard rate is 15 percent. [1] DONE",
            "grounded": True,
            "replaced": False,
            "citation_count": 1,
            "correct_fragments": ("15 percent", "15%"),
            "refusal_fragments": (
                "i do not have an approved source",
                "drafted answer could not be verified",
            ),
        }
        defaults.update(overrides)
        return str(
            journey_module.classify_answer_outcome(**defaults)
        )

    def test_correct_answer(self, journey_module: object) -> None:
        assert self._classify(journey_module) == "answered-correct"

    def test_replaced_draft_is_a_safe_refusal_never_a_failure(
        self, journey_module: object
    ) -> None:
        assert (
            self._classify(
                journey_module, replaced=True, final_content="wrong text"
            )
            == "safe-refusal"
        )

    def test_platform_abstention_is_a_safe_refusal(
        self, journey_module: object
    ) -> None:
        assert (
            self._classify(
                journey_module,
                final_content=(
                    "I do not have an approved source to answer that yet. "
                    "No grounded answer was produced for this question."
                ),
                grounded=False,
                citation_count=0,
            )
            == "safe-refusal"
        )

    def test_empty_content_is_a_safe_refusal(
        self, journey_module: object
    ) -> None:
        assert (
            self._classify(
                journey_module,
                final_content="",
                grounded=False,
                citation_count=0,
            )
            == "safe-refusal"
        )

    def test_wrong_answer_is_incorrect_not_refused(
        self, journey_module: object
    ) -> None:
        assert (
            self._classify(
                journey_module,
                final_content="The Ghana VAT standard rate is 20 percent.",
                grounded=False,
                citation_count=0,
            )
            == "answered-incorrect"
        )

    def test_model_refusal_wording_is_a_safe_refusal(
        self, journey_module: object
    ) -> None:
        assert (
            self._classify(
                journey_module,
                final_content="I cannot determine the rate from the evidence.",
                grounded=False,
                citation_count=0,
            )
            == "safe-refusal"
        )

    def test_journey_evidence_counts_are_separate(
        self, journey_module: object
    ) -> None:
        module = journey_module
        outcomes = [
            module.classify_answer_outcome(
                final_content="rate is 15 percent",
                grounded=True,
                replaced=False,
                citation_count=1,
                correct_fragments=("15 percent",),
                refusal_fragments=(),
            ),
            module.classify_answer_outcome(
                final_content="rate is 20 percent",
                grounded=False,
                replaced=False,
                citation_count=0,
                correct_fragments=("15 percent",),
                refusal_fragments=(),
            ),
            module.classify_answer_outcome(
                final_content="replaced by the integrity gate",
                grounded=False,
                replaced=True,
                citation_count=0,
                correct_fragments=("15 percent",),
                refusal_fragments=(),
            ),
        ]
        assert outcomes.count("answered-correct") == 1
        assert outcomes.count("answered-incorrect") == 1
        assert outcomes.count("safe-refusal") == 1
