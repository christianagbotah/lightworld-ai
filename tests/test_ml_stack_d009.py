"""DIRECTIVE 009 Task 1: machine-learning dependency stack integrity.

The complete ML stack is pinned in ``requirements-ml.txt`` and audited
in CI (pip-audit, zero tolerated advisories). These guards keep the pin
file honest: every entry exactly pinned, every core component present,
and the CI actually installing + auditing the file.
"""
from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ML_REQUIREMENTS = _REPO_ROOT / "requirements-ml.txt"
_CI_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"

_REQUIRED_COMPONENTS = (
    "torch",
    "transformers",
    "peft",
    "accelerate",
    "tokenizers",
    "safetensors",
    "numpy",
)


def _pins() -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in _ML_REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s]+)$", stripped)
        assert match, f"unpinned or malformed requirements entry: {stripped!r}"
        pins[match.group(1).lower()] = match.group(2)
    return pins


def test_requirements_ml_exists_and_is_fully_pinned() -> None:
    pins = _pins()
    assert pins, "requirements-ml.txt carries no pins"
    for name in _REQUIRED_COMPONENTS:
        assert name in pins, f"core ML component missing from pins: {name}"


def test_qlora_bitsandbytes_is_deliberately_not_pinned() -> None:
    # bitsandbytes is CUDA-only (the QLoRA 4-bit backend); pinning it on
    # a CPU-hosted stack is meaningless and its availability is gated
    # fail-closed in the backend. The file documents the rationale.
    pins = _pins()
    assert "bitsandbytes" not in pins
    text = _ML_REQUIREMENTS.read_text(encoding="utf-8")
    assert "bitsandbytes" in text.lower()
    assert "CUDA" in text


def test_ci_installs_and_audits_the_pinned_stack() -> None:
    workflow = _CI_WORKFLOW.read_text(encoding="utf-8")
    assert "requirements-ml.txt" in workflow
    assert "pip-audit -r requirements-ml.txt" in workflow
    # The genuine suites run against the SAME pinned stack the audit
    # covers (one stack: pinned, audited, tested).
    assert "test_genuine_inference_d008.py" in workflow
    assert "test_genuine_training_d008.py" in workflow
