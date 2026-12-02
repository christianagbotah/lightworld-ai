"""DIRECTIVE 013 correction 10: the LUMI-EVID-002 suite freeze guard.

The frozen evidence evaluation suite must never be edited after freeze,
and no measurement result may be produced by Lightworld sessions (the
suite exists for INDEPENDENT measurement). These tests fail on any
post-freeze modification of cases.json or the runner, or on any
premature measurement artifact.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SUITE_DIR = REPO / "research" / "lumi_lab" / "evidence_v2"
EVIDENCE_DIR = REPO / "docs" / "research" / "evidence" / "LUMI-EVID-002"

# Frozen at preregistration 2026-12-02 (see the evidence README).
FROZEN_DIGESTS = {
    "cases.json": "34981c78097cb1e177e80c151e297cbf8e63843a52940c9cc1476d05f636c1f3",
    "run.py": "0786b0ed7dd0c39813e86f2d4800c8eafa09104142b20a6c3d1938d6ff09ecff",
}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_frozen_suite_files_match_their_preregistration_digests() -> None:
    for name, expected in FROZEN_DIGESTS.items():
        path = SUITE_DIR / name
        assert path.is_file(), f"frozen suite file missing: {name}"
        actual = _digest(path)
        assert actual == expected, (
            f"{name} was modified after freeze (digest {actual} != frozen "
            f"{expected}); a changed suite requires a NEW experiment id "
            "(LUMI-EVID-003), never an in-place edit"
        )


def test_frozen_suite_remains_unmeasured() -> None:
    """No Lightworld session may measure the frozen suite: only the
    independent reviewer's measurement may produce a result record."""
    assert EVIDENCE_DIR.is_dir()
    for entry in EVIDENCE_DIR.iterdir():
        assert not entry.name.startswith("result"), (
            f"premature measurement artifact: {entry.name} — the suite is "
            "frozen for INDEPENDENT measurement and must not be executed "
            "by Lightworld sessions"
        )


def test_frozen_suite_declares_ten_preregistered_scenarios() -> None:
    import json

    cases = json.loads((SUITE_DIR / "cases.json").read_text())
    assert cases["experiment"] == "LUMI-EVID-002"
    assert cases["frozen_before_measurement"] is True
    assert cases["status_at_freeze"] == (
        "PREREGISTERED, NOT YET MEASURED — frozen for independent measurement"
    )
    scenarios = cases["scenarios"]
    assert len(scenarios) == 10
    modes = {s["mode"] for s in scenarios}
    assert modes == {"pipeline", "decision"}
    # every scenario states its expectation BEFORE measurement
    for scenario in scenarios:
        assert scenario["expected"], scenario["id"]
