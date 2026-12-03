"""DIRECTIVE 013 Task 5: LUMI-MATH-002 freeze guard and bridge regressions.

The LUMI-MATH-002 suite must stay frozen (digest-pinned) and unmeasured
until hosted compute is restored; the operand-role verifier is regression
tested here (it is offline and needs no model).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SUITE = REPO / "research" / "lumi_math" / "v2"
EVIDENCE = REPO / "docs" / "research" / "evidence" / "LUMI-MATH-002"

sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(SUITE))

FROZEN_DIGESTS = {
    "cases.json": "a7e69c0279e52fdadcf6cd568b23562f01d93c3752606f32a06a83b3234adba1",
    "run.py": "2268575f8c63f3ad9f112b0f1c750e03e9ef0e850ffbad7d9d4d9a3c5611cf93",
    "bridge.py": "c5764487e55c6c0740c0055dce008d5532a8d640b6408a39c951772438c8e580",
    "PREREGISTRATION.md": (
        "7d8beb7d053dfc1045c57939361d5bf2d1398f69980cf34784d56dd2f87a8a02"
    ),
}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_frozen_math_suite_files_match_preregistration_digests() -> None:
    for name, expected in FROZEN_DIGESTS.items():
        path = SUITE / name
        assert path.is_file(), f"frozen suite file missing: {name}"
        assert _digest(path) == expected, (
            f"{name} was modified after freeze; a changed protocol "
            "requires a NEW experiment id, never an in-place edit"
        )


def test_frozen_math_suite_remains_unmeasured() -> None:
    """No hosted run may occur while hosted compute is blocked; only the
    restored-CI hosted runner may produce the measurement record."""
    assert EVIDENCE.is_dir()
    for entry in EVIDENCE.iterdir():
        assert not entry.name.startswith("result"), (
            f"premature measurement artifact: {entry.name}"
        )


def test_thirty_new_cases_cover_the_directive_categories() -> None:
    cases = json.loads((SUITE / "cases.json").read_text())
    assert len(cases) == 30
    answerable = [c for c in cases if c["expected"] != "UNKNOWN"]
    missing = [c for c in cases if c["expected"] == "UNKNOWN"]
    assert len(answerable) == 24 and len(missing) == 6
    categories = {c["category"] for c in answerable}
    assert categories == {
        "operand_role_discount", "operand_role_surcharge", "percent_stack",
        "unit_multistep", "demonstration",
    }


# ----------------------------------------------------------------------
# Operand-role verifier regressions (offline, no model needed)
# ----------------------------------------------------------------------

# The v2 bridge is loaded under a UNIQUE module name (importlib): several
# suites ship a ``bridge.py`` and plain imports collide in ``sys.modules``
# across test files (the D014 full-suite run caught the v1/v2 collision).
import importlib.util  # noqa: E402

_v2_spec = importlib.util.spec_from_file_location(
    "lumi_math_v2_bridge", SUITE / "bridge.py"
)
_v2_bridge = importlib.util.module_from_spec(_v2_spec)
_v2_spec.loader.exec_module(_v2_bridge)
execute = _v2_bridge.execute
verify_operand_roles = _v2_bridge.verify_operand_roles

from lightworld_ai.routing.math_planning import parse_plan  # noqa: E402


def _case(case_id: str) -> dict:
    cases = json.loads((SUITE / "cases.json").read_text())
    return next(c for c in cases if c["id"] == case_id)


def test_discount_added_is_a_named_operand_role_conflict() -> None:
    # the LUMI-TOOL-001 measured failure mode, now caught gold-free
    result = execute(
        "1: percent_increase(180, 25)\nANSWER @1", _case("MATH-002-01")
    )
    assert result["operand_roles_ok"] is False
    assert "operand role conflict" in result["role_reasons"][0]
    assert "discount" in result["role_reasons"][0]


def test_surcharge_decreased_is_a_named_operand_role_conflict() -> None:
    result = execute(
        "1: percent_decrease(220, 5)\nANSWER @1", _case("MATH-002-07")
    )
    assert result["operand_roles_ok"] is False


def test_correct_discount_passes_roles_and_executes() -> None:
    result = execute(
        "1: percent_decrease(180, 25)\nANSWER @1", _case("MATH-002-01")
    )
    assert result["operand_roles_ok"] is True
    assert result["status"] == "correct"
    assert result["answer"] == "135"


def test_multi_direction_question_is_judged_by_skeleton_not_roles() -> None:
    plan = parse_plan("1: percent_increase(500, 20)\n2: percent_decrease(@1, 10)\nANSWER @2")
    assert plan is not None
    ok, reasons = verify_operand_roles(_case("MATH-002-11")["prompt"], plan)
    assert ok is True and reasons == ()


def test_demonstration_case_replication_executes_correctly() -> None:
    result = execute(
        "1: percent_decrease(210, 30)\nANSWER @1", _case("MATH-002-19")
    )
    assert result["status"] == "correct"
    assert result["answer"] == "147"


def test_missing_information_refusal_matches() -> None:
    result = execute("UNKNOWN", _case("MATH-002-25"))
    assert result["expected_match"] is True
