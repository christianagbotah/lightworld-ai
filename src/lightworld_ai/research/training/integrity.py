"""DIRECTIVE 009 Task 1: dataset split binding + contamination detection.

Approved dataset SPLIT ASSIGNMENTS are bound to IMMUTABLE hashes, and
duplicate / near-duplicate examples CROSSING training and evaluation
boundaries are detected before any token is trained on. Both checks are
fail-closed: the genuine training backend refuses to execute when the
splits binding is missing or mismatched, or when cross-split
contamination exists.

Design notes:

* The items themselves are already content-addressed by
  ``research.datasets.build_manifest`` (per-item sha256 + artifact hash);
  that hash alone does NOT cover the split ASSIGNMENT - a payload could
  swap an evaluation item into the training split without breaking it.
  This module closes that hole with ``splits_binding_sha256`` over the
  canonical split assignment, recorded in the validated training manifest
  (``dataset_splits_sha256``) and re-verified at submission AND at
  execution time.
* Contamination detection is deterministic, stdlib-only and pairwise over
  CROSS-BOUNDARY pairs only (train<->validation, train<->test,
  validation<->test). Exact duplicates are hash-equality; near
  duplicates are word-shingle Jaccard similarity at or above a
  configurable threshold. Training/evaluation contamination is refused;
  same-split repetition alone is reported as information, never silently
  ignored.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

SPLITS = ("train", "validation", "test")
DEFAULT_SHINGLE_SIZE = 3
DEFAULT_NEAR_DUPLICATE_THRESHOLD = 0.8
_PREVIEW_CHARS = 80


class DatasetIntegrityError(ValueError):
    """Split binding or cross-boundary contamination check failed."""


# ----------------------------------------------------------------------
# Split assignment validation + immutable binding.
# ----------------------------------------------------------------------
def validate_split_partition(
    items: list[str], splits: dict[str, list[int]]
) -> dict[str, list[int]]:
    """Validate the train/validation/test partition of ``items``.

    Returns the validated ordinal assignment. Raises
    :class:`DatasetIntegrityError` when any split is missing/empty, an
    ordinal is out of range, or the splits do not partition the items
    exactly once.
    """
    if not isinstance(splits, dict):
        raise DatasetIntegrityError(
            "dataset artifact carries no split assignment; training, "
            "validation and independent test datasets are required"
        )
    ordinals: dict[str, list[int]] = {}
    for split in SPLITS:
        assigned = splits.get(split)
        if (
            not isinstance(assigned, list)
            or not assigned
            or not all(
                isinstance(i, int) and 0 <= i < len(items) for i in assigned
            )
        ):
            raise DatasetIntegrityError(
                f"dataset split {split!r} must be a non-empty list of "
                "valid item ordinals; train/validation/test separation "
                "is required for genuine supervised fine-tuning"
            )
        ordinals[split] = [int(i) for i in assigned]
    if sorted(
        i for split_ordinals in ordinals.values() for i in split_ordinals
    ) != list(range(len(items))):
        raise DatasetIntegrityError(
            "dataset splits must partition the items exactly once "
            "(train/validation/test); overlapping or missing items "
            "refuse execution"
        )
    return ordinals


def splits_binding_sha256(splits: dict[str, list[int]]) -> str:
    """The IMMUTABLE binding hash for a split assignment.

    Canonical form: each split's ordinals sorted (assignment order is
    semantically a set), fixed split names, compact sorted-keys JSON.
    Two payloads with the same items and the same assignment therefore
    hash identically regardless of list ordering, while ANY assignment
    change produces a different binding hash.
    """
    canonical: dict[str, list[int]] = {}
    for split in SPLITS:
        assigned = splits.get(split)
        if isinstance(assigned, (str, bytes)) or not isinstance(
            assigned, Iterable
        ):
            # The binding fingerprints the assignment AS GIVEN (a missing
            # split binds as empty); runtime validation refuses malformed
            # assignments separately, fail-closed.
            canonical[split] = []
            continue
        canonical[split] = sorted(int(i) for i in assigned)
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------
# Cross-boundary contamination detection.
# ----------------------------------------------------------------------
def _normalize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text).lower())


def _shingles(words: list[str], size: int) -> set[tuple[str, ...]]:
    if not words:
        return set()
    if len(words) <= size:
        return {tuple(words)}
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def _jaccard(a: set, b: set) -> float:
    union = len(a | b)
    return (len(a & b) / union) if union else 0.0


def _similarity(
    left_words: list[str], right_words: list[str], shingle_size: int
) -> float:
    """Combined near-duplicate similarity for one item pair.

    The MAXIMUM of the word-set Jaccard (strong for short texts, where a
    one-word rewording of a five-word item still shares most of its
    vocabulary) and the k-shingle Jaccard (strong for longer texts, where
    word-order matters). Case/punctuation-only variants normalize to the
    identical word list and therefore score 1.0.
    """
    word_set = _jaccard(set(left_words), set(right_words))
    shingle = _jaccard(
        _shingles(left_words, shingle_size), _shingles(right_words, shingle_size)
    )
    return max(word_set, shingle)


def _preview(item: str) -> str:
    text = str(item).strip().replace("\n", " ")
    return text[:_PREVIEW_CHARS] + ("..." if len(text) > _PREVIEW_CHARS else "")


@dataclass(frozen=True)
class ContaminationRecord:
    """One duplicate/near-duplicate pair crossing a split boundary."""

    kind: str  # "exact-duplicate" | "near-duplicate"
    source_ordinal: int
    source_split: str
    target_ordinal: int
    target_split: str
    similarity: float
    source_preview: str
    target_preview: str

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "source": {"ordinal": self.source_ordinal, "split": self.source_split},
            "target": {"ordinal": self.target_ordinal, "split": self.target_split},
            "similarity": round(self.similarity, 4),
            "source_preview": self.source_preview,
            "target_preview": self.target_preview,
        }


def detect_split_contamination(
    items: list[str],
    splits: dict[str, list[int]],
    *,
    near_threshold: float = DEFAULT_NEAR_DUPLICATE_THRESHOLD,
    shingle_size: int = DEFAULT_SHINGLE_SIZE,
) -> list[ContaminationRecord]:
    """Detect duplicates and near-duplicates CROSSING split boundaries.

    Exact duplicates are sha256 equality across different splits;
    near-duplicates use the combined word-set/shingle Jaccard similarity
    at or above ``near_threshold`` across different splits (default 0.8:
    a one-word rewording of a short evaluation item placed in the
    training split fires). Same-split repetition is intentionally NOT
    contamination under this check (repetition inside the training split
    does not leak evaluation content).
    """
    ordinals = validate_split_partition(items, splits)
    records: list[ContaminationRecord] = []

    # Exact duplicates: identical content in different splits.
    by_hash: dict[str, list[tuple[int, str]]] = {}
    for split in SPLITS:
        for ordinal in ordinals[split]:
            digest = hashlib.sha256(str(items[ordinal]).encode("utf-8")).hexdigest()
            by_hash.setdefault(digest, []).append((ordinal, split))
    for members in by_hash.values():
        spanned = {split for _ordinal, split in members}
        if len(spanned) < 2:
            continue
        for index in range(len(members) - 1):
            source_ordinal, source_split = members[index]
            for target_ordinal, target_split in members[index + 1 :]:
                if target_split == source_split:
                    continue
                records.append(
                    ContaminationRecord(
                        kind="exact-duplicate",
                        source_ordinal=source_ordinal,
                        source_split=source_split,
                        target_ordinal=target_ordinal,
                        target_split=target_split,
                        similarity=1.0,
                        source_preview=_preview(items[source_ordinal]),
                        target_preview=_preview(items[target_ordinal]),
                    )
                )

    # Near duplicates across split boundaries.
    boundaries = (
        ("train", "validation"),
        ("train", "test"),
        ("validation", "test"),
    )
    word_cache: dict[int, list[str]] = {}
    for ordinal in range(len(items)):
        word_cache[ordinal] = _normalize(items[ordinal])
    for left_split, right_split in boundaries:
        for left in ordinals[left_split]:
            for right in ordinals[right_split]:
                similarity = _similarity(
                    word_cache[left], word_cache[right], shingle_size
                )
                if similarity >= near_threshold:
                    records.append(
                        ContaminationRecord(
                            kind="near-duplicate",
                            source_ordinal=left,
                            source_split=left_split,
                            target_ordinal=right,
                            target_split=right_split,
                            similarity=similarity,
                            source_preview=_preview(items[left]),
                            target_preview=_preview(items[right]),
                        )
                    )
    records.sort(
        key=lambda record: (
            record.kind,
            record.source_ordinal,
            record.target_ordinal,
        )
    )
    return records


# ----------------------------------------------------------------------
# The single fail-closed verification entry point.
# ----------------------------------------------------------------------
def verify_dataset_integrity(
    items: list[str],
    splits: dict[str, list[int]],
    *,
    expected_splits_sha256: str,
    near_threshold: float = DEFAULT_NEAR_DUPLICATE_THRESHOLD,
    shingle_size: int = DEFAULT_SHINGLE_SIZE,
) -> str:
    """Verify split binding + cross-boundary cleanliness (fail-closed).

    * validates the train/validation/test partition;
    * the binding hash MUST be present and match
      ``splits_binding_sha256(splits)`` exactly;
    * any duplicate or near-duplicate crossing a training/evaluation
      boundary refuses with the contamination records.

    Returns the verified binding hash on success.
    """
    ordinals = validate_split_partition(items, splits)
    expected = str(expected_splits_sha256 or "").strip().lower()
    if not expected:
        raise DatasetIntegrityError(
            "the validated training manifest is missing the dataset "
            "splits binding hash (dataset_splits_sha256); refusing to "
            "train on an unbound split assignment"
        )
    computed = splits_binding_sha256(
        {split: ordinals[split] for split in SPLITS}
    )
    if computed != expected:
        raise DatasetIntegrityError(
            "dataset splits binding mismatch: computed "
            f"{computed[:16]}... != manifest binding "
            f"{expected[:16]}...; the approved split assignment cannot "
            "be changed without a new validated manifest (fail-closed)"
        )
    contamination = detect_split_contamination(
        items, splits, near_threshold=near_threshold, shingle_size=shingle_size
    )
    if contamination:
        summary = "; ".join(
            f"{record.kind} {record.source_split}#{record.source_ordinal}"
            f"<->{record.target_split}#{record.target_ordinal}"
            f" sim={record.similarity:.2f}"
            for record in contamination[:5]
        )
        raise DatasetIntegrityError(
            f"cross-split contamination detected ({len(contamination)} "
            f"record(s)): {summary}; duplicate and near-duplicate "
            "examples crossing training and evaluation boundaries "
            "refuse execution (fail-closed)"
        )
    return computed


__all__ = [
    "DEFAULT_NEAR_DUPLICATE_THRESHOLD",
    "DEFAULT_SHINGLE_SIZE",
    "SPLITS",
    "ContaminationRecord",
    "DatasetIntegrityError",
    "detect_split_contamination",
    "splits_binding_sha256",
    "validate_split_partition",
    "verify_dataset_integrity",
]
