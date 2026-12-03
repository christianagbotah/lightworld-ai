"""Static release retention planner never mutates release directories."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "lumi_storage_plan", Path(__file__).resolve().parents[1] / "scripts/lumi_storage_plan.py"
)
assert SPEC is not None and SPEC.loader is not None
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

A = "a" * 40
B = "b" * 40
C = "c" * 40


def layout(root: Path, ids: tuple[str, ...]) -> None:
    for identity in ids:
        p = root / "releases" / identity
        p.mkdir(parents=True)
        (p / "source-commit.txt").write_text(identity + "\n")
    (root / "current").symlink_to("releases/" + ids[0])


def test_current_previous_protected(tmp_path: Path) -> None:
    layout(tmp_path, (A, B))
    result = module.inspect_release_set(tmp_path, A, B)
    assert result["within_retention"] is True
    assert result["release_count"] == 2


def test_extra_release_is_held_not_removed(tmp_path: Path) -> None:
    layout(tmp_path, (A, B, C))
    result = module.inspect_release_set(tmp_path, A, B)
    assert result["within_retention"] is False
    assert result["holds"][0]["release"] == C
    assert (tmp_path / "releases" / C).is_dir()


def test_first_release_without_fabricated_previous(tmp_path: Path) -> None:
    layout(tmp_path, (A,))
    assert module.inspect_release_set(tmp_path, A, None)["within_retention"]


def test_mismatched_pointer_refused(tmp_path: Path) -> None:
    layout(tmp_path, (A, B))
    with pytest.raises(RuntimeError, match="pointer mismatch"):
        module.inspect_release_set(tmp_path, B, A)


def test_invalid_identity_refused(tmp_path: Path) -> None:
    layout(tmp_path, (A,))
    with pytest.raises(RuntimeError, match="invalid release ID"):
        module.inspect_release_set(tmp_path, "../other", None)


def test_missing_previous_refused(tmp_path: Path) -> None:
    layout(tmp_path, (A,))
    with pytest.raises(RuntimeError, match="missing protected release"):
        module.inspect_release_set(tmp_path, A, B)


def test_changed_identity_refused(tmp_path: Path) -> None:
    layout(tmp_path, (A,))
    (tmp_path / "releases" / A / "source-commit.txt").write_text(B)
    with pytest.raises(RuntimeError, match="identity mismatch"):
        module.inspect_release_set(tmp_path, A, None)


def test_symlink_release_refused(tmp_path: Path) -> None:
    layout(tmp_path, (A,))
    (tmp_path / "releases" / B).symlink_to(tmp_path / "releases" / A)
    with pytest.raises(RuntimeError, match="missing protected release"):
        module.inspect_release_set(tmp_path, A, B)
