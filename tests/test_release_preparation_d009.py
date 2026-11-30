"""DIRECTIVE 009 Task 7: release-preparation tooling tests.

The resource sizing model is executable, versioned and honest: every
disabled capability contributes zero and is listed as disabled; the
safety margin is stated explicitly; the JSON report carries the model
version so deployment records can cite it. The UAT driver is verified
structurally (bash syntax + evidence contract) - its end-to-end
execution belongs to the staging rehearsal, not the unit suite.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SIZING_PATH = REPO_ROOT / "scripts" / "resource_sizing.py"


def _load_sizing():
    spec = importlib.util.spec_from_file_location("resource_sizing", SIZING_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["resource_sizing"] = module
    spec.loader.exec_module(module)
    return module


class TestResourceSizing:
    def test_default_configuration_sizes_the_full_stack(self) -> None:
        sizing = _load_sizing()
        report = sizing.size_stack(
            weights_gib=3.4, training_workers=1, media_adapter_count=0
        )
        assert report["sizing_model_version"] == "sizing-2026-11-30"
        components = {
            c["component"]: c for c in report["components"]
        }
        assert components["local-open-weight-inference"]["enabled"] is True
        # Weights + runtime headroom: 3.4 + 2.0
        assert components["local-open-weight-inference"]["ram_gib"] == 5.4
        # Disabled adapters cost NOTHING and are listed as disabled.
        assert components["media-adapter-runtimes"]["enabled"] is False
        assert components["media-adapter-runtimes"]["ram_gib"] == 0.0
        assert report["disabled_capabilities"] == ["media-adapter-runtimes"]
        # The safety margin is explicit, never silent.
        totals = report["totals"]
        assert totals["safety_margin"] == 0.30
        assert totals["ram_gib_recommended"] > totals["ram_gib_minimum"]
        assert totals["cpu_threads_recommended"] > totals["cpu_threads_minimum"]

    def test_deterministic_provider_disables_inference_sizing(self) -> None:
        sizing = _load_sizing()
        report = sizing.size_stack(
            weights_gib=0, training_workers=0, media_adapter_count=0
        )
        components = {c["component"]: c for c in report["components"]}
        assert components["local-open-weight-inference"]["enabled"] is False
        assert components["training-workers"]["enabled"] is False
        # Only the always-on baseline stack remains.
        assert report["totals"]["ram_gib_minimum"] == 3.0
        assert set(report["disabled_capabilities"]) == {
            "local-open-weight-inference",
            "training-workers",
            "media-adapter-runtimes",
        }

    def test_cli_emits_json_report(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SIZING_PATH), "--json", "--weights-gib", "0"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        report = json.loads(result.stdout)
        assert report["sizing_model_version"]
        assert report["totals"]["ram_gib_recommended"] > 0
        assert report["disabled_capabilities"]

    def test_cli_table_output_mentions_disabled_capabilities(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SIZING_PATH), "--weights-gib", "0"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        assert "DISABLED (not sized - never claimed)" in result.stdout
        assert "RECOMMENDED (+30% margin)" in result.stdout


class TestUatDriver:
    def test_uat_script_is_valid_bash(self) -> None:
        result = subprocess.run(
            ["/bin/bash", "-n", str(REPO_ROOT / "scripts" / "uat.sh")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr

    def test_uat_script_is_executable(self) -> None:
        assert (REPO_ROOT / "scripts" / "uat.sh").stat().st_mode & 0o111

    def test_release_docs_exist(self) -> None:
        for doc in (
            REPO_ROOT / "docs" / "UAT.md",
            REPO_ROOT / "docs" / "RESOURCE_SIZING.md",
            REPO_ROOT / "docs" / "PRODUCTION_READINESS.md",
            REPO_ROOT / "docs" / "STAGING_REHEARSAL.md",
        ):
            assert doc.is_file(), f"missing release doc: {doc}"
        uat_doc = (REPO_ROOT / "docs" / "UAT.md").read_text(encoding="utf-8")
        assert "scripts/uat.sh" in uat_doc
        assert "browser suite" in uat_doc
        sizing_doc = (
            REPO_ROOT / "docs" / "RESOURCE_SIZING.md"
        ).read_text(encoding="utf-8")
        assert "scripts/resource_sizing.py" in sizing_doc
        assert "sizing-2026-11-30" in sizing_doc
