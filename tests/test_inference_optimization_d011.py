"""Unit tests for the measured inference-optimization protocol.

No network, no model, no llama.cpp binary: everything here tests the
HONESTY GATES of the protocol - what it refuses, and what it accepts.
The real measurement runs through verify_optimization.py and its
artifacts land in docs/research/evidence/LUMI-CPU-OPTIM-001/.
"""
from __future__ import annotations

import json

import pytest
from research.lumi_lab.v1.inference_optimization.protocol import (
    OptimizationError,
    ResourceControls,
    WeightIdentity,
    parse_perf_output,
)
from research.lumi_lab.v1.inference_optimization.tokenizer_probe import (
    PROBE_SET,
    probe_sha256,
    verify_tokenizer_identity,
)

REPO = "Qwen/Qwen3-0.6B"
REVISION = "1cfa9a7208912126459214e8b04321603b3df60c"


def _identity(**overrides: object) -> WeightIdentity:
    fields: dict[str, object] = {
        "base_repo": REPO,
        "base_revision": REVISION,
        "source_file_shas": {"model.safetensors": "a" * 64},
        "gguf_sha256": "b" * 64,
        "llama_commit": "c" * 40,
        "llama_build_sha256": "d" * 64,
    }
    fields.update(overrides)
    return WeightIdentity(**fields)  # type: ignore[arg-type]


def _controls(**overrides: object) -> ResourceControls:
    fields: dict[str, object] = {"threads": 4, "cpu_budget_cores": 8}
    fields.update(overrides)
    return ResourceControls(**fields)  # type: ignore[arg-type]


PERF_OUTPUT = (
    "llama_perf_context_print: prompt eval time     =  120.50 ms /    32 "
    "tokens (    3.77 ms per token,  265.56 tokens per second)\n"
    "llama_perf_context_print:        eval time     =  480.25 ms /    64 "
    "tokens (    7.50 ms per token,  133.27 tokens per second)\n"
    "llama_perf_context_print: total time        =   600.75 ms /    96 tokens\n"
)


# ------------------------------------------------------- weight identity
def test_weight_identity_refuses_missing_fields() -> None:
    with pytest.raises(OptimizationError, match="source repo"):
        _identity(base_repo="").validate()
    with pytest.raises(OptimizationError, match="per-file sha256"):
        _identity(source_file_shas={}).validate()
    with pytest.raises(OptimizationError, match="GGUF blob"):
        _identity(gguf_sha256="short").validate()
    with pytest.raises(OptimizationError, match=r"llama\.cpp commit"):
        _identity(llama_commit="unpinned").validate()
    with pytest.raises(OptimizationError, match="built runtime binary"):
        _identity(llama_build_sha256="e" * 63).validate()
    _identity().validate()  # the complete identity passes


def test_resource_controls_pin_the_cpu_budget() -> None:
    with pytest.raises(OptimizationError, match="pinned CPU budget"):
        _controls(threads=0).validate()
    with pytest.raises(OptimizationError, match="pinned CPU budget"):
        _controls(threads=9).validate()
    with pytest.raises(OptimizationError, match="context too small"):
        _controls(context_size=64).validate()
    _controls().validate()


# ------------------------------------------------------- perf parsing
def test_parse_perf_produces_only_measured_numbers() -> None:
    result = parse_perf_output(
        PERF_OUTPUT,
        weight_identity=_identity(),
        controls=_controls(),
        tokenizer_verified=True,
        peak_rss_mb=512.25,
    )
    assert result.tokens_per_second == pytest.approx(133.27, rel=1e-3)
    assert result.prompt_tokens == 32
    assert result.generated_tokens == 64
    assert result.eval_ms == 480.25
    assert result.peak_rss_mb == 512.2  # recorded at 0.1 MB precision
    record = result.as_dict()
    assert record["measured"] is True


def test_parse_perf_refuses_non_perf_output() -> None:
    with pytest.raises(OptimizationError, match="perf output not found"):
        parse_perf_output(
            "some random process output",
            weight_identity=_identity(),
            controls=_controls(),
            tokenizer_verified=True,
            peak_rss_mb=512.0,
        )


def test_parse_perf_refuses_zero_generation() -> None:
    bad = PERF_OUTPUT.replace(
        "eval time     =  480.25 ms /    64 tokens",
        "eval time     =    0.00 ms /     0 tokens",
    )
    with pytest.raises(OptimizationError, match="no generated tokens"):
        parse_perf_output(
            bad,
            weight_identity=_identity(),
            controls=_controls(),
            tokenizer_verified=True,
            peak_rss_mb=512.0,
        )


def test_parse_perf_refuses_missing_peak_rss() -> None:
    with pytest.raises(OptimizationError, match="peak RSS was not captured"):
        parse_perf_output(
            PERF_OUTPUT,
            weight_identity=_identity(),
            controls=_controls(),
            tokenizer_verified=True,
            peak_rss_mb=0.0,
        )


# ------------------------------------------------------ evidence gates
def test_evidence_gate_refuses_unverified_tokenizer(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = parse_perf_output(
        PERF_OUTPUT,
        weight_identity=_identity(),
        controls=_controls(),
        tokenizer_verified=False,
        peak_rss_mb=512.0,
    )
    with pytest.raises(OptimizationError, match="tokenizer identity"):
        result.to_json(tmp_path / "result.json")
    assert not (tmp_path / "result.json").exists()


def test_evidence_gate_refuses_open_server(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = parse_perf_output(
        PERF_OUTPUT,
        weight_identity=_identity(),
        controls=_controls(),
        tokenizer_verified=True,
        peak_rss_mb=512.0,
        server_auth_refused_unauthenticated=False,
    )
    with pytest.raises(OptimizationError, match="authenticated-serving"):
        result.to_json(tmp_path / "result.json")
    assert not (tmp_path / "result.json").exists()


def test_evidence_gate_publishes_verified_results(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = parse_perf_output(
        PERF_OUTPUT,
        weight_identity=_identity(),
        controls=_controls(),
        tokenizer_verified=True,
        peak_rss_mb=512.0,
        server_auth_refused_unauthenticated=True,
        accuracy_guard={"suite": "frozen-24", "exact_match": "23/24"},
    )
    target = tmp_path / "result.json"
    result.to_json(target)
    record = json.loads(target.read_text(encoding="utf-8"))
    assert record["measured"] is True
    assert record["accuracy_guard"]["exact_match"] == "23/24"
    assert record["weight_identity"]["gguf_sha256"] == "b" * 64


# ------------------------------------------------- tokenizer identity
def test_tokenizer_probe_covers_ghanaian_languages() -> None:
    """The frozen probe set exercises the language-relevant surface."""
    joined = "\n".join(PROBE_SET)
    for marker in ("Akwaaba", "Medaase", "Miawoe", "yili", "Decimal"):
        assert marker in joined, f"probe set misses {marker}"
    assert probe_sha256()  # stable identity hash exists


def test_tokenizer_identity_requires_exact_id_match() -> None:
    reference = {text: [ord(c) for c in text] for text in PROBE_SET}
    assert verify_tokenizer_identity(reference, dict(reference)) is True
    mutated = dict(reference)
    mutated[PROBE_SET[0]] = [0, 1, 2]
    assert verify_tokenizer_identity(reference, mutated) is False
    incomplete = {
        key: value for key, value in reference.items() if key != PROBE_SET[1]
    }
    assert verify_tokenizer_identity(reference, incomplete) is False
