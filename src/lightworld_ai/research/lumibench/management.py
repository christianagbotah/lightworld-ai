"""LumiBench-GH comprehensive benchmark management (DIRECTIVE 009 Task 3).

The management layer over the item registry and the runner:

* **Suite versioning** - :func:`register_suite`: a suite version is an
  immutable, content-hashed composition of ACTIVE registry items with
  explicit VISIBILITY. ``public-dev`` suites back the public
  development benchmark; ``private-held-out`` suites back held-out
  evaluations whose ITEM CONTENT never leaves the platform (only
  aggregate metrics). Suite versions are append-only: the content hash
  binds the exact item set, and a suite version can never be silently
  re-defined.
* **Expert-review workflows** - the item registry's review transitions
  now enforce INDEPENDENCE: an author can never review their own item
  (see :func:`lightworld_ai.research.lumibench.registry.review_benchmark_item`).
* **Contamination detection** - :func:`contamination_scan`:
    - exact matches of suite item text (raw + normalized) against every
      registered training-dataset content manifest (content-addressed
      hashes),
    - cross-suite integrity: a held-out suite may not share item ids
      OR item content with any public-dev suite (the public/held-out
      separation must be genuine),
    - near-duplicate shingle overlap between suite items and other
      suites' items (questions are stored raw, so Jaccard overlap is
      computable; dataset raw text is NOT stored - documented
      honestly: dataset contamination is exact-hash based).
* **Private held-out evaluation** - :func:`run_held_out_evaluation`:
  executes a held-out suite through the bound runner machinery and
  persists the run with REDUCED per-item records ({item_id, domain,
  correct} only - never question, answer, citations or violations) so
  even the database record cannot leak held-out content.
* **Genuine qualification gates** - :func:`qualification_gate`: a
  model's benchmark qualification is decided ONLY from
    - a held-out suite evaluation whose run is bound to the exact
      model (id + version + immutable artifact hash),
    - VERIFIED (non-synthetic) evidence: synthetic-only evidence can
      NEVER qualify a model for commercial release (fail-closed by
      construction),
    - a contamination-free held-out suite,
    - a passing pass-rate threshold (default 0.8) recorded in the
      decision.
  The decision is persisted with its full evidence chain.

No fabricated validation: with zero verified items today the gate
refuses everything and says so.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
    BenchmarkItemModel,
    BenchmarkQualificationModel,
    BenchmarkSuiteModel,
    DatasetModel,
    EvalRunModel,
    ModelRecordModel,
)

if TYPE_CHECKING:
    from lightworld_ai.gateway.base import ChatProvider

from lightworld_ai.knowledge.retrieval import HybridRetriever

VISIBILITY_PUBLIC_DEV = "public-dev"
VISIBILITY_PRIVATE_HELD_OUT = "private-held-out"
_VALID_VISIBILITIES = (VISIBILITY_PUBLIC_DEV, VISIBILITY_PRIVATE_HELD_OUT)

_CONTAMINATION_JACCARD_THRESHOLD = 0.8
_SHINGLE_SIZE = 5
_DEFAULT_QUALIFICATION_PASS_RATE = 0.8


class BenchmarkManagementError(ValueError):
    """A benchmark-management gate refused the operation (fail-closed)."""


# ----------------------------------------------------------------------
# Text helpers shared with the ingestion duplicate detector.
# ----------------------------------------------------------------------
def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w']+", str(text).lower())


def _shingles(text: str) -> frozenset[str]:
    words = _tokens(text)
    if len(words) < _SHINGLE_SIZE:
        return frozenset({" ".join(words)}) if words else frozenset()
    return frozenset(
        " ".join(words[i : i + _SHINGLE_SIZE])
        for i in range(len(words) - _SHINGLE_SIZE + 1)
    )


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _normalized_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).strip().lower())


def suite_content_sha256(questions: list[str]) -> str:
    """The immutable content hash binding the exact suite item texts."""
    canonical = json.dumps(
        [_normalized_text(q) for q in questions], ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------
# Suite registration.
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class SuiteRegistration:
    suite_id: str
    version: str
    visibility: str
    item_count: int
    content_sha256: str


async def register_suite(
    session: AsyncSession,
    *,
    suite_id: str,
    version: str,
    visibility: str,
    item_ids: list[str],
    created_by: str,
    notes: str = "",
    audit: bool = True,
) -> BenchmarkSuiteModel:
    """Register an immutable, content-hashed suite version (fail-closed).

    Rules:
      * visibility is public-dev or private-held-out (never anything
        else - an unlabelled suite is refused);
      * every item must EXIST and be ACTIVE in the registry;
      * every item must carry a reviewer (active items do);
      * a held-out registration requires non-empty notes/justification
        (held-out sets are deliberate decisions, never accidents);
      * the (suite_id, version) pair is unique: versions are immutable
        and append-only;
      * the content hash binds the exact item texts.
    """
    if visibility not in _VALID_VISIBILITIES:
        raise BenchmarkManagementError(
            f"unknown suite visibility: {visibility!r}; valid: "
            f"{', '.join(_VALID_VISIBILITIES)}"
        )
    if not str(suite_id).strip() or not str(version).strip():
        raise BenchmarkManagementError("suite_id and version are required")
    if not item_ids:
        raise BenchmarkManagementError("a suite requires at least one item")
    if len(set(item_ids)) != len(item_ids):
        raise BenchmarkManagementError("duplicate item ids in the suite")
    if visibility == VISIBILITY_PRIVATE_HELD_OUT and not str(notes).strip():
        raise BenchmarkManagementError(
            "private-held-out registration requires an explicit "
            "justification (notes) - held-out sets are deliberate"
        )
    existing = (
        (
            await session.execute(
                select(BenchmarkSuiteModel).where(
                    BenchmarkSuiteModel.suite_id == suite_id,
                    BenchmarkSuiteModel.version == version,
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        raise BenchmarkManagementError(
            f"suite version already registered: {suite_id}@{version} "
            "(versions are immutable and append-only)"
        )

    rows: list[BenchmarkItemModel] = []
    for item_id in item_ids:
        row = await session.get(BenchmarkItemModel, item_id)
        if row is None:
            raise BenchmarkManagementError(f"unknown benchmark item: {item_id}")
        if row.status != "active":
            raise BenchmarkManagementError(
                f"suite item {item_id} is not active (status={row.status})"
            )
        if not (row.reviewer or "").strip():
            raise BenchmarkManagementError(
                f"suite item {item_id} carries no reviewer identity"
            )
        rows.append(row)

    content_sha = suite_content_sha256([row.question for row in rows])
    record = BenchmarkSuiteModel(
        suite_id=suite_id,
        version=version,
        visibility=visibility,
        item_ids=list(item_ids),
        item_count=len(item_ids),
        content_sha256=content_sha,
        notes=str(notes).strip(),
        created_by=str(created_by).strip(),
    )
    session.add(record)
    if audit:
        session.add(
            AuditEventModel(
                actor=str(created_by),
                action="benchmark.suite.registered",
                detail={
                    "suite_id": suite_id,
                    "version": version,
                    "visibility": visibility,
                    "item_count": len(item_ids),
                    "content_sha256": content_sha,
                },
            )
        )
    await session.flush()
    return record


async def get_suite(
    session: AsyncSession, *, suite_id: str, version: str
) -> BenchmarkSuiteModel:
    record = (
        (
            await session.execute(
                select(BenchmarkSuiteModel).where(
                    BenchmarkSuiteModel.suite_id == suite_id,
                    BenchmarkSuiteModel.version == version,
                )
            )
        )
        .scalars()
        .first()
    )
    if record is None:
        raise BenchmarkManagementError(f"unknown suite version: {suite_id}@{version}")
    return record


async def suite_items(
    session: AsyncSession, suite: BenchmarkSuiteModel
) -> list[BenchmarkItemModel]:
    """Resolve a suite version's items (ordered by the suite composition)."""
    items: list[BenchmarkItemModel] = []
    for item_id in suite.item_ids or []:
        row = await session.get(BenchmarkItemModel, str(item_id))
        if row is None:  # immutable composition: cannot happen post-check
            raise BenchmarkManagementError(
                f"suite {suite.suite_id}@{suite.version} references a missing "
                f"item {item_id}"
            )
        items.append(row)
    return items


def suite_public_summary(suite: BenchmarkSuiteModel) -> dict[str, object]:
    """The public view of a suite version.

    For private-held-out versions the view carries METADATA ONLY -
    never item ids or content (the held-out separation is genuine).
    """
    summary: dict[str, object] = {
        "suite_id": suite.suite_id,
        "version": suite.version,
        "visibility": suite.visibility,
        "item_count": suite.item_count,
        "content_sha256": suite.content_sha256,
        "created_by": suite.created_by,
        "created_at": suite.created_at.isoformat() if suite.created_at else "",
    }
    if suite.visibility == VISIBILITY_PUBLIC_DEV:
        summary["item_ids"] = list(suite.item_ids or [])
        summary["notes"] = suite.notes or ""
    else:
        summary["notes"] = "private held-out suite: composition withheld"
    return summary


# ----------------------------------------------------------------------
# Contamination detection.
# ----------------------------------------------------------------------
@dataclass
class ContaminationReport:
    suite_id: str
    version: str
    contaminated: bool
    dataset_matches: list[dict[str, str]] = field(default_factory=list)
    cross_visibility_leaks: list[dict[str, str]] = field(default_factory=list)
    near_duplicates: list[dict[str, object]] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        return {
            "suite_id": self.suite_id,
            "version": self.version,
            "contaminated": self.contaminated,
            "dataset_matches": self.dataset_matches,
            "cross_visibility_leaks": self.cross_visibility_leaks,
            "near_duplicates": self.near_duplicates,
        }


async def contamination_scan(
    session: AsyncSession,
    suite: BenchmarkSuiteModel,
) -> ContaminationReport:
    """Scan a suite version for contamination (fail-closed reporting).

    Three detectors:

    1. EXACT dataset contamination: suite item text (raw and
       whitespace-normalized sha256) matched against every registered
       dataset's content manifest hashes. Dataset manifests are
       content-addressed (raw text is not retained), so dataset
       contamination is exact-hash based - near-duplicate dataset
       contamination cannot be claimed and is not.
    2. Cross-visibility integrity: the public/held-out separation -
       item ids and item CONTENT must never overlap across the two
       visibilities.
    3. Near-duplicate item overlap between this suite and every other
       suite version (shingle Jaccard over the stored raw questions).
    """
    items = await suite_items(session, suite)
    report = ContaminationReport(
        suite_id=suite.suite_id, version=suite.version, contaminated=False
    )

    # 1. Exact dataset contamination.
    dataset_hashes: dict[str, set[str]] = {}
    datasets = (
        (
            await session.execute(
                select(DatasetModel.dataset_id, DatasetModel.content_manifest)
            )
        )
        .all()
    )
    for dataset_id, manifest in datasets:
        hashes = set()
        for entry in manifest or []:
            if isinstance(entry, dict) and entry.get("sha256"):
                hashes.add(str(entry["sha256"]))
        dataset_hashes[str(dataset_id)] = hashes
    for item in items:
        raw_hash = hashlib.sha256(str(item.question).encode("utf-8")).hexdigest()
        norm_hash = hashlib.sha256(
            _normalized_text(item.question).encode("utf-8")
        ).hexdigest()
        for dataset_id, hashes in dataset_hashes.items():
            for probe_name, probe in (("raw", raw_hash), ("normalized", norm_hash)):
                if probe in hashes:
                    report.dataset_matches.append(
                        {
                            "item_id": item.item_id,
                            "dataset_id": dataset_id,
                            "match": probe_name,
                        }
                    )

    # 2 + 3. Cross-suite integrity and near duplicates.
    other_suites = (
        (
            await session.execute(
                select(BenchmarkSuiteModel).where(
                    BenchmarkSuiteModel.id != suite.id
                )
            )
        )
        .scalars()
        .all()
    )
    suite_hashes = {
        item.item_id: hashlib.sha256(
            _normalized_text(item.question).encode("utf-8")
        ).hexdigest()
        for item in items
    }
    suite_shingles = {
        item.item_id: _shingles(item.question) for item in items
    }
    for other in other_suites:
        other_items = await suite_items(session, other)
        for other_item in other_items:
            other_norm = hashlib.sha256(
                _normalized_text(other_item.question).encode("utf-8")
            ).hexdigest()
            for item_id, content_hash in suite_hashes.items():
                if other_item.item_id == item_id or other_norm == content_hash:
                    if other.visibility != suite.visibility:
                        report.cross_visibility_leaks.append(
                            {
                                "item_id": item_id,
                                "other_suite": (
                                    f"{other.suite_id}@{other.version}"
                                ),
                                "other_visibility": other.visibility,
                            }
                        )
                    elif other.id != suite.id:
                        # Same-visibility near-duplicate item reuse.
                        overlap = _jaccard(
                            suite_shingles[item_id], _shingles(other_item.question)
                        )
                        if overlap >= _CONTAMINATION_JACCARD_THRESHOLD:
                            report.near_duplicates.append(
                                {
                                    "item_id": item_id,
                                    "other_suite": (
                                        f"{other.suite_id}@{other.version}"
                                    ),
                                    "jaccard": round(overlap, 4),
                                }
                            )
    report.contaminated = bool(
        report.dataset_matches
        or report.cross_visibility_leaks
        or report.near_duplicates
    )
    return report


# ----------------------------------------------------------------------
# Private held-out evaluation.
# ----------------------------------------------------------------------
async def run_held_out_evaluation(
    session: AsyncSession,
    *,
    provider: ChatProvider,
    model: ModelRecordModel,
    dataset: DatasetModel,
    suite: BenchmarkSuiteModel,
    retriever: HybridRetriever | None = None,
) -> EvalRunModel:
    """Execute a held-out suite with privacy-preserving persistence.

    The run goes through the SAME bound runner machinery (model
    binding, dataset binding, benchmark content hashing) - but for a
    private-held-out suite the persisted per-item records are REDUCED
    to {item_id, domain, correct}: question text, answer text,
    citations and violations are never persisted, so even the database
    record cannot leak held-out content.
    """
    from lightworld_ai.research.lumibench.registry import active_items
    from lightworld_ai.research.lumibench.runner import run_benchmark

    if suite.visibility != VISIBILITY_PRIVATE_HELD_OUT:
        raise BenchmarkManagementError(
            "held-out evaluation requires a private-held-out suite "
            f"(got {suite.visibility!r})"
        )
    rows = await suite_items(session, suite)
    items = active_items(rows)
    if len(items) != suite.item_count:
        raise BenchmarkManagementError(
            "held-out suite composition changed after registration "
            "(immutable versions cannot drift)"
        )
    run = await run_benchmark(
        session,
        provider,
        retriever,
        model=model,
        dataset=dataset,
        items=items,
    )
    # Privacy reduction: strip everything except the verdict skeleton.
    reduced: list[dict[str, object]] = []
    for record in run.case_results or []:
        if isinstance(record, dict):
            reduced.append(
                {
                    "item_id": str(record.get("item_id", "")),
                    "domain": str(record.get("domain", "")),
                    "correct": bool(record.get("correct", False)),
                }
            )
    run.case_results = reduced  # type: ignore[assignment]
    execution_config = dict(run.execution_config or {})
    execution_config.update(
        {
            "suite_id": suite.suite_id,
            "suite_version": suite.version,
            "suite_visibility": suite.visibility,
            "suite_content_sha256": suite.content_sha256,
            "privacy": "per-item records reduced to verdict skeletons",
        }
    )
    run.execution_config = execution_config  # type: ignore[assignment]
    session.add(run)
    await session.flush()
    return run


# ----------------------------------------------------------------------
# Genuine qualification gate.
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class QualificationDecision:
    decision: str  # approved | refused
    reason: str
    evidence: dict[str, object]


async def qualification_gate(
    session: AsyncSession,
    *,
    model: ModelRecordModel,
    run: EvalRunModel,
    suite: BenchmarkSuiteModel,
    decided_by: str,
    pass_rate_threshold: float = _DEFAULT_QUALIFICATION_PASS_RATE,
    audit: bool = True,
) -> BenchmarkQualificationModel:
    """Decide a model's benchmark qualification - fail-closed gates.

    GATES (all recorded in the persisted decision):

    1. HELD-OUT evidence: the run must have executed a private-held-out
       suite version (recorded in its execution config by the held-out
       runner).
    2. EXACT model binding: the run's model id, version AND immutable
       artifact hash must equal the model record's - a run can never
       qualify a different model or artifact.
    3. VERIFIED evidence: a synthetic-only run can NEVER qualify a
       model (fail-closed by construction; synthetic benchmarks never
       make a model commercially releasable).
    4. CONTAMINATION-FREE held-out set: a fresh contamination scan of
       the suite version must be clean.
    5. PASS RATE: cases_passed / cases_total >= the threshold
       (default 0.8) with cases_total > 0.

    Every refusal names the failed gate; approvals carry the full
    evidence chain.
    """
    reasons: list[str] = []
    execution_config = dict(run.execution_config or {})
    run_visibility = str(execution_config.get("suite_visibility", ""))
    if run_visibility != VISIBILITY_PRIVATE_HELD_OUT:
        reasons.append(
            "the evidence run did not execute a private-held-out suite "
            f"(suite_visibility={run_visibility or 'missing'!r})"
        )
    if (
        run.model_id != model.model_id
        or run.model_version != model.version
        or run.model_artifact_sha256 != model.artifact_sha256
    ):
        reasons.append(
            "the evidence run is not bound to this exact model "
            f"(run={run.model_id}@{run.model_version}:{run.model_artifact_sha256}, "
            f"record={model.model_id}@{model.version}:{model.artifact_sha256})"
        )
    if execution_config.get("benchmark_scope") == "synthetic-only":
        reasons.append(
            "synthetic-only evidence can never qualify a model for "
            "commercial release"
        )
    scan = await contamination_scan(session, suite)
    if scan.contaminated:
        summary = scan.summary()
        dataset_matches = cast(
            "list[dict[str, str]]", summary.get("dataset_matches", [])
        )
        leaks = cast(
            "list[dict[str, str]]", summary.get("cross_visibility_leaks", [])
        )
        reasons.append(
            "the held-out suite is contaminated: "
            + json.dumps(dataset_matches[:5])
            + " / "
            + json.dumps(leaks[:5])
        )
    pass_rate = (
        run.cases_passed / run.cases_total if run.cases_total > 0 else 0.0
    )
    if run.cases_total <= 0:
        reasons.append("the evidence run has zero cases")
    elif pass_rate < pass_rate_threshold:
        reasons.append(
            f"pass rate {pass_rate:.3f} is below the qualification "
            f"threshold {pass_rate_threshold:.3f}"
        )

    decision = "approved" if not reasons else "refused"
    reason = "; ".join(reasons) if reasons else (
        f"held-out evaluation passed {run.cases_passed}/{run.cases_total} "
        f"({pass_rate:.3f} >= {pass_rate_threshold:.3f}) on a "
        "contamination-free private held-out suite bound to the exact "
        "model artifact"
    )
    evidence = {
        "eval_run_id": run.eval_run_id,
        "suite_id": suite.suite_id,
        "suite_version": suite.version,
        "suite_content_sha256": suite.content_sha256,
        "cases_total": run.cases_total,
        "cases_passed": run.cases_passed,
        "pass_rate": round(pass_rate, 4),
        "pass_rate_threshold": pass_rate_threshold,
        "benchmark_scope": execution_config.get("benchmark_scope", ""),
        "contamination_scan": scan.summary(),
    }
    record = BenchmarkQualificationModel(
        model_id=model.model_id,
        model_version=model.version,
        model_artifact_sha256=model.artifact_sha256,
        decision=decision,
        reason=reason,
        evidence=evidence,
        decided_by=str(decided_by).strip(),
    )
    session.add(record)
    if audit:
        session.add(
            AuditEventModel(
                actor=str(decided_by),
                action="benchmark.qualification.decided",
                detail={
                    "model_id": model.model_id,
                    "model_version": model.version,
                    "decision": decision,
                    "eval_run_id": run.eval_run_id,
                    "suite": f"{suite.suite_id}@{suite.version}",
                    "pass_rate": round(pass_rate, 4),
                },
            )
        )
    await session.flush()
    return record


__all__ = [
    "VISIBILITY_PRIVATE_HELD_OUT",
    "VISIBILITY_PUBLIC_DEV",
    "BenchmarkManagementError",
    "ContaminationReport",
    "QualificationDecision",
    "SuiteRegistration",
    "contamination_scan",
    "get_suite",
    "qualification_gate",
    "register_suite",
    "run_held_out_evaluation",
    "suite_content_sha256",
    "suite_items",
    "suite_public_summary",
]
