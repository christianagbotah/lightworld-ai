"""DIRECTIVE 009 Task 1: dataset split binding + contamination tests.

The approved dataset split assignment is bound to an IMMUTABLE hash
(canonical form over the train/validation/test assignment), and
duplicate / near-duplicate examples CROSSING training and evaluation
boundaries are detected fail-closed before any training executes.

These tests are stdlib-only (no torch): the executor submission gate is
exercised with a stub genuine-kind backend, and the begin()-time
verification path (which needs the real backend) is covered in
``test_genuine_training_d008.py``.
"""
from __future__ import annotations

import pytest

from lightworld_ai.research.training.execution import (
    TORCH_PEFT,
    TrainingExecutionError,
    TrainingExecutor,
)
from lightworld_ai.research.training.integrity import (
    ContaminationRecord,
    DatasetIntegrityError,
    detect_split_contamination,
    splits_binding_sha256,
    validate_split_partition,
    verify_dataset_integrity,
)

# A clean corpus with distinct topics per item (no cross-split overlap).
_CLEAN_ITEMS = [
    "Ghana cocoa production estimates for the season",
    "The VAT rate applied to imported goods",
    "Public school enrollment statistics by region",
    "Court procedure for small claims filings",
    "Mobile money settlement timing for merchants",
    "Bridge inspection schedules in the north",
    "Hospital referral protocol for emergencies",
    "Business registration steps for sole proprietors",
]
_CLEAN_SPLITS = {
    "train": [0, 2, 4, 6],
    "validation": [1, 3],
    "test": [5, 7],
}


class _StubGenuineBackend:
    """Minimal backend standing in for the torch-peft kind (no torch)."""

    kind = TORCH_PEFT

    def available(self) -> tuple[bool, str]:
        return True, "stub genuine backend for gate tests"


# ----------------------------------------------------------------------
# Split partition validation.
# ----------------------------------------------------------------------
class TestSplitPartitionValidation:
    def test_valid_partition_passes(self) -> None:
        ordinals = validate_split_partition(_CLEAN_ITEMS, _CLEAN_SPLITS)
        assert ordinals["train"] == [0, 2, 4, 6]
        assert sorted(
            i for values in ordinals.values() for i in values
        ) == list(range(len(_CLEAN_ITEMS)))

    def test_missing_split_refused(self) -> None:
        splits = {k: list(v) for k, v in _CLEAN_SPLITS.items()}
        del splits["test"]
        with pytest.raises(DatasetIntegrityError, match="split 'test'"):
            validate_split_partition(_CLEAN_ITEMS, splits)

    def test_empty_split_refused(self) -> None:
        splits = {k: list(v) for k, v in _CLEAN_SPLITS.items()}
        splits["validation"] = []
        with pytest.raises(DatasetIntegrityError, match="split 'validation'"):
            validate_split_partition(_CLEAN_ITEMS, splits)

    def test_out_of_range_ordinal_refused(self) -> None:
        splits = {k: list(v) for k, v in _CLEAN_SPLITS.items()}
        splits["train"].append(99)
        with pytest.raises(DatasetIntegrityError, match="valid item ordinals"):
            validate_split_partition(_CLEAN_ITEMS, splits)

    def test_overlapping_splits_refused(self) -> None:
        splits = {k: list(v) for k, v in _CLEAN_SPLITS.items()}
        splits["test"] = list(splits["train"])
        with pytest.raises(DatasetIntegrityError, match="partition"):
            validate_split_partition(_CLEAN_ITEMS, splits)


# ----------------------------------------------------------------------
# Immutable split binding.
# ----------------------------------------------------------------------
class TestSplitsBinding:
    def test_binding_is_order_insensitive_within_a_split(self) -> None:
        reordered = {k: list(reversed(v)) for k, v in _CLEAN_SPLITS.items()}
        assert (
            splits_binding_sha256(reordered)
            == splits_binding_sha256(_CLEAN_SPLITS)
        )

    def test_binding_changes_when_assignment_changes(self) -> None:
        swapped = {k: list(v) for k, v in _CLEAN_SPLITS.items()}
        swapped["train"] = [0, 2, 4, 5]
        swapped["test"] = [6, 7]
        assert (
            splits_binding_sha256(swapped)
            != splits_binding_sha256(_CLEAN_SPLITS)
        )

    def test_binding_is_sixty_four_hex(self) -> None:
        binding = splits_binding_sha256(_CLEAN_SPLITS)
        assert len(binding) == 64
        assert all(ch in "0123456789abcdef" for ch in binding)


# ----------------------------------------------------------------------
# Cross-boundary contamination detection.
# ----------------------------------------------------------------------
class TestContaminationDetection:
    def test_clean_corpus_has_no_contamination(self) -> None:
        records = detect_split_contamination(_CLEAN_ITEMS, _CLEAN_SPLITS)
        assert records == []

    def test_exact_duplicate_crossing_boundaries_detected(self) -> None:
        items = list(_CLEAN_ITEMS)
        # Exact duplicate of a validation item placed in the train split.
        items.append(items[1])
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        records = detect_split_contamination(items, splits)
        kinds = [r.kind for r in records]
        assert "exact-duplicate" in kinds
        exact = next(r for r in records if r.kind == "exact-duplicate")
        assert exact.source_split != exact.target_split
        assert {exact.source_split, exact.target_split} == {
            "train",
            "validation",
        }
        assert exact.similarity == 1.0

    def test_near_duplicate_crossing_boundaries_detected(self) -> None:
        items = list(_CLEAN_ITEMS)
        # A test item lightly extended (one appended word) and placed in
        # the train split: combined word-set/shingle similarity must
        # catch this near-duplicate across the boundary.
        reworded = items[5] + " today"
        items.append(reworded)
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        records = detect_split_contamination(items, splits)
        near = [r for r in records if r.kind == "near-duplicate"]
        assert near, "one-word rewording across boundaries must be detected"
        assert all(
            0.8 <= r.similarity < 1.0 for r in near
        )
        cross = all(
            {rec.source_split, rec.target_split} == {"train", "test"}
            for rec in near
        )
        assert cross

    def test_normalization_only_variant_detected(self) -> None:
        items = list(_CLEAN_ITEMS)
        # Case + punctuation variant of a validation item in train.
        items.append("The VAT RATE, applied to imported goods!")
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        records = detect_split_contamination(items, splits)
        assert any(r.similarity == 1.0 for r in records)

    def test_same_split_duplicates_are_not_contamination(self) -> None:
        items = list(_CLEAN_ITEMS)
        # Duplicate INSIDE the training split: repetition, not leakage.
        items.append(items[0])
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        assert detect_split_contamination(items, splits) == []

    def test_records_carry_actionable_previews(self) -> None:
        items = list(_CLEAN_ITEMS)
        items.append(items[1])
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        records = detect_split_contamination(items, splits)
        payload = records[0].to_dict()
        assert "source_preview" in payload and "target_preview" in payload
        assert isinstance(records[0], ContaminationRecord)


# ----------------------------------------------------------------------
# The fail-closed verification entry point.
# ----------------------------------------------------------------------
class TestVerifyDatasetIntegrity:
    def test_clean_dataset_with_correct_binding_verifies(self) -> None:
        binding = splits_binding_sha256(_CLEAN_SPLITS)
        computed = verify_dataset_integrity(
            _CLEAN_ITEMS,
            _CLEAN_SPLITS,
            expected_splits_sha256=binding,
        )
        assert computed == binding

    def test_missing_binding_refused(self) -> None:
        with pytest.raises(
            DatasetIntegrityError, match="missing the dataset splits binding"
        ):
            verify_dataset_integrity(
                _CLEAN_ITEMS, _CLEAN_SPLITS, expected_splits_sha256=""
            )

    def test_mismatched_binding_refused(self) -> None:
        other = splits_binding_sha256(
            {
                "train": [0, 1, 2, 3],
                "validation": [4, 5],
                "test": [6, 7],
            }
        )
        with pytest.raises(DatasetIntegrityError, match="splits binding mismatch"):
            verify_dataset_integrity(
                _CLEAN_ITEMS,
                _CLEAN_SPLITS,
                expected_splits_sha256=other,
            )

    def test_contamination_refused_with_records(self) -> None:
        items = list(_CLEAN_ITEMS)
        items.append(items[7])
        splits = {
            "train": _CLEAN_SPLITS["train"] + [len(items) - 1],
            "validation": _CLEAN_SPLITS["validation"],
            "test": _CLEAN_SPLITS["test"],
        }
        binding = splits_binding_sha256(splits)
        with pytest.raises(
            DatasetIntegrityError, match="cross-split contamination"
        ):
            verify_dataset_integrity(
                items, splits, expected_splits_sha256=binding
            )


# ----------------------------------------------------------------------
# Executor submission gate (genuine-kind backend, stdlib stub).
# ----------------------------------------------------------------------
def _genuine_manifest() -> dict[str, object]:
    return {
        "job_name": "genuine-sft",
        "base_model_id": "tiny-base",
        "dataset_id": "genuine-dataset",
        "dataset_version": "v1",
        "dataset_artifact_sha256": "a" * 64,
        "base_model_artifact_sha256": "b" * 64,
        "max_steps": 4,
        "authorization": {
            "authorized_by": "operator@lightworld.local",
            "scope": "adapter-training:tiny-base:genuine-dataset",
        },
    }


def _manifest_sha(manifest: dict[str, object]) -> str:
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class TestSubmissionSplitsBindingGate:
    def _executor(self, tmp_path: object) -> TrainingExecutor:
        return TrainingExecutor(
            backend=_StubGenuineBackend(), workdir=str(tmp_path)  # type: ignore[arg-type]
        )

    def test_missing_splits_binding_refused(self, tmp_path: object) -> None:
        manifest = _genuine_manifest()
        executor = self._executor(tmp_path)
        with pytest.raises(
            TrainingExecutionError, match="dataset splits binding hash"
        ):
            executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    def test_malformed_splits_binding_refused(self, tmp_path: object) -> None:
        manifest = _genuine_manifest()
        manifest["dataset_splits_sha256"] = "zz" * 8
        executor = self._executor(tmp_path)
        with pytest.raises(
            TrainingExecutionError, match="well-formed sha256"
        ):
            executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    def test_well_formed_binding_accepted_for_genuine_kind(
        self, tmp_path: object
    ) -> None:
        manifest = _genuine_manifest()
        manifest["dataset_splits_sha256"] = "c" * 64
        executor = self._executor(tmp_path)
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        assert job.backend_kind == TORCH_PEFT
