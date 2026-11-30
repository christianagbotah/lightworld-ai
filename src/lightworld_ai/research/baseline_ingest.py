"""Hosted-baseline evidence ingest gate (DIRECTIVE 008 Task 1 + addendum D).

Integrates ChatGPT's GENUINE PRETRAINED MODEL EVALUATIONS into the CENTRAL
model registry, following the same fail-closed discipline as the Lumi Lab
contribution gate (``research.contrib``). Four hosted baselines are
preserved (none is qualified; every result is recorded exactly as
executed, including the negative qualification outcomes):

* ``LUMI-BASELINE-001`` (PR #9, branch ``research/hosted-smollm-baseline``,
  hosted run 46319036595) - SmolLM2-135M-Instruct: 2/24 strict exact
  matches (8.33%), qualification FAILED;
* ``LUMI-BASELINE-002`` (PR #11, branch ``research/qwen3-small-baseline``,
  hosted run 46329044465) - Qwen3-0.6B: 5/24 strict exact matches
  (20.83%), qualification FAILED;
* ``LUMI-BASELINE-003`` (PR #14, branch ``research/qwen3-1p7b-baseline``,
  hosted run 46344189288) - Qwen3-1.7B: 14/24 strict exact matches
  (58.33%, genuine CPU inference on the verified pinned snapshot);
  still NOT production qualified;
* ``LUMI-BASELINE-004`` (PR #16, hosted run 46356733165) - Qwen3-4B:
  21/24 strict exact matches (87.5%, BF16 CPU), NOT production qualified.

For every baseline the evidence under ``docs/research/evidence/<TAG>/``
is verified against the IN-REPO hash chain before anything is persisted:
  - sha256(snapshot.json) MUST equal the ``snapshot_manifest_sha256``
    recorded inside result.json;
  - sha256(research/lumi_lab/v1/cases.jsonl) MUST equal the recorded
    ``benchmark_sha256`` (the exact public synthetic suite that ran);
  - sha256(<evidence>/runner.py) MUST equal the recorded ``runner_sha256``
    (the exact runner that executed, preserved per-baseline - the live
    research/lumi_lab/v1/baseline.py evolves, so the chain binds to the
    preserved copy, never to the mutable live file);
* the model artifact hash for the registry record is derived from the
  pinned upstream snapshot itself (file digests from snapshot.json +
  pinned sizes from the preserved fetch script) using the SAME canonical
  algorithm as ``gateway.weight_verification.hash_weight_files`` - so a
  future platform-bound re-evaluation of the same snapshot binds to the
  identical value;
* the result is recorded EXACTLY as executed. Every EvalRun is marked
  ``external_execution`` (evidence record only, never promotable) and
  carries the full hosted-run provenance.

No weights are committed or archived; no production promotion happens.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.weight_verification import WEIGHT_SUFFIXES
from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    EvalRunModel,
    ModelRecordModel,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_EVIDENCE_ROOT = _REPO_ROOT / "docs" / "research" / "evidence"
_LUMI_LAB = _REPO_ROOT / "research" / "lumi_lab" / "v1"
_BENCHMARK_FILE = _LUMI_LAB / "cases.jsonl"

_HEX64 = re.compile(r"^[0-9a-f]{64}$")

BASELINE_MODEL_ID = "smollm2-135m-instruct"
BASELINE_MODEL_NAME = "SmolLM2-135M-Instruct (HuggingFaceTB, Apache-2.0)"
BASELINE_DATASET_ID = "lumibaseline-public-synthetic-v1"
BASELINE_BENCHMARK = "lumi-baseline-001"
BASELINE_PROVIDER = "hosted-cpu-runner"
BASELINE_EVIDENCE_TAG = "LUMI-BASELINE-001"
QWEN_BASELINE_MODEL_ID = "qwen3-0-6b"
QWEN_BASELINE_BENCHMARK = "lumi-baseline-002"
QWEN_BASELINE_EVIDENCE_TAG = "LUMI-BASELINE-002"
QWEN17_BASELINE_MODEL_ID = "qwen3-1-7b"
QWEN17_BASELINE_BENCHMARK = "lumi-baseline-003"
QWEN17_BASELINE_EVIDENCE_TAG = "LUMI-BASELINE-003"


@dataclass(frozen=True)
class BaselineSpec:
    """One preserved hosted baseline: everything the gate binds to.

    Each field is part of the audit surface: the evidence directory, the
    preserved fetch script carrying the pinned publisher sizes, and the
    registry metadata recorded with the executed result. The runner is
    NOT a field - it is preserved inside the evidence directory itself
    (``runner.py``) and verified by hash, so the chain binds the exact
    executed code rather than any later version.
    """

    tag: str
    evidence_dir: Path
    fetch_script: Path
    model_id: str
    model_name: str
    family: str
    license_reference: str
    parameters_count: int
    benchmark: str
    external_run_ref: str
    external_environment: str
    ingested_from: str
    qualification_note: str
    notes: str


SMOLLM_BASELINE = BaselineSpec(
    tag=BASELINE_EVIDENCE_TAG,
    evidence_dir=_EVIDENCE_ROOT / "LUMI-BASELINE-001",
    fetch_script=_LUMI_LAB / "fetch_smollm.py",
    model_id=BASELINE_MODEL_ID,
    model_name=BASELINE_MODEL_NAME,
    family="SmolLM2",
    license_reference="Apache-2.0 (HuggingFaceTB upstream)",
    parameters_count=135_000_000,
    benchmark=BASELINE_BENCHMARK,
    external_run_ref="hosted CPU run 46319036595",
    external_environment=(
        "standard public GitHub-hosted CPU runner "
        "(run 46319036595, ubuntu-24.04)"
    ),
    ingested_from="research/hosted-smollm-baseline (PR #9)",
    qualification_note=(
        "FAILED - 2/24 strict exact matches on the public synthetic "
        "baseline (hosted CPU run 46319036595); experiment executed "
        "successfully, model NOT qualified"
    ),
    notes=(
        "First genuine pretrained model evaluation on standard public "
        "hosted CPU infrastructure. SmolLM2-135M-Instruct achieved only "
        "2/24 strict exact matches; qualification FAILED and is recorded "
        "exactly as executed. No weights committed or archived; no "
        "production promotion."
    ),
)

QWEN_BASELINE = BaselineSpec(
    tag=QWEN_BASELINE_EVIDENCE_TAG,
    evidence_dir=_EVIDENCE_ROOT / "LUMI-BASELINE-002",
    fetch_script=_LUMI_LAB / "fetch_qwen_small.py",
    model_id=QWEN_BASELINE_MODEL_ID,
    model_name="Qwen3-0.6B (Qwen, Apache-2.0)",
    family="Qwen3",
    license_reference="Apache-2.0 (Qwen upstream)",
    parameters_count=600_000_000,
    benchmark=QWEN_BASELINE_BENCHMARK,
    external_run_ref="hosted CPU run 46329044465",
    external_environment=(
        "standard public GitHub-hosted CPU runner "
        "(run 46329044465, ubuntu-24.04)"
    ),
    ingested_from="research/qwen3-small-baseline (PR #11)",
    qualification_note=(
        "FAILED - 5/24 strict exact matches on the public synthetic "
        "baseline (hosted CPU run 46329044465); experiment executed "
        "successfully, model NOT qualified"
    ),
    notes=(
        "LUMI-BASELINE-002 comparison run: Qwen3-0.6B (revision "
        "c1899de2, pinned Apache-2.0 snapshot) achieved 5/24 strict exact "
        "matches; qualification FAILED and is recorded exactly as executed. "
        "Compared with SmolLM2's 2/24 the small Qwen3 comparator is "
        "stronger on this frozen suite, but NEITHER model is approved for "
        "production. No weights committed or archived; no training; no "
        "paid compute."
    ),
)

QWEN17_BASELINE = BaselineSpec(
    tag=QWEN17_BASELINE_EVIDENCE_TAG,
    evidence_dir=_EVIDENCE_ROOT / "LUMI-BASELINE-003",
    fetch_script=_LUMI_LAB / "fetch_qwen_1p7b.py",
    model_id=QWEN17_BASELINE_MODEL_ID,
    model_name="Qwen3-1.7B (Qwen, Apache-2.0)",
    family="Qwen3",
    license_reference="Apache-2.0 (Qwen upstream)",
    parameters_count=1_700_000_000,
    benchmark=QWEN17_BASELINE_BENCHMARK,
    external_run_ref="hosted CPU run 46344189288",
    external_environment=(
        "standard public GitHub-hosted CPU runner "
        "(run 46344189288, ubuntu-24.04)"
    ),
    ingested_from="research/qwen3-1p7b-baseline (PR #14)",
    qualification_note=(
        "FAILED - 14/24 strict exact matches on the public synthetic "
        "baseline (hosted CPU run 46344189288); experiment executed "
        "successfully on genuine CPU inference with verified pretrained "
        "weight artifacts, model NOT qualified (best comparator to "
        "date, still below the qualification bar)"
    ),
    notes=(
        "LUMI-BASELINE-003 comparison run: Qwen3-1.7B (revision "
        "70d244cc, pinned Apache-2.0 snapshot with verified file "
        "digests) achieved 14/24 strict exact matches (58.33%) on "
        "genuine CPU inference; recorded exactly as executed. Strongest "
        "hosted comparator to date on the frozen suite (SmolLM2-135M: "
        "2/24; Qwen3-0.6B: 5/24) but STILL NOT qualified for production. "
        "No weights committed or archived; no training; no paid compute."
    ),
)

QWEN4_BASELINE = BaselineSpec(
    tag="LUMI-BASELINE-004",
    evidence_dir=_EVIDENCE_ROOT / "LUMI-BASELINE-004",
    fetch_script=_LUMI_LAB / "fetch_qwen_4b.py",
    model_id="qwen3-4b",
    model_name="Qwen3-4B (Qwen, Apache-2.0)",
    family="Qwen3",
    license_reference="Apache-2.0 (Qwen upstream)",
    parameters_count=4_000_000_000,
    benchmark="lumi-baseline-004",
    external_run_ref="hosted CPU run 46356733165",
    external_environment="standard public GitHub-hosted CPU runner (BF16, ubuntu-24.04)",
    ingested_from="research/qwen3-4b-bf16 (PR #16)",
    qualification_note="FAILED - 21/24 strict exact matches (87.5%); NOT qualified",
    notes=(
        "Verified BF16 CPU evaluation, not precision-matched to prior FP32 runs. "
        "Public synthetic development benchmark only. No production promotion."
    ),
)

ALL_BASELINES = (SMOLLM_BASELINE, QWEN_BASELINE, QWEN17_BASELINE, QWEN4_BASELINE)


def spec_for_evidence_dir(evidence_dir: Path) -> BaselineSpec:
    """Resolve the spec that owns an evidence directory (fail-closed)."""
    resolved = Path(evidence_dir).resolve()
    for spec in ALL_BASELINES:
        if spec.evidence_dir.resolve() == resolved:
            return spec
    raise BaselineEvidenceError(
        f"no preserved baseline spec owns evidence dir {evidence_dir}"
    )


_UPSTREAM_TO_SPEC = {
    "HuggingFaceTB/SmolLM2-135M-Instruct": SMOLLM_BASELINE,
    "Qwen/Qwen3-0.6B": QWEN_BASELINE,
    "Qwen/Qwen3-1.7B": QWEN17_BASELINE,
    "Qwen/Qwen3-4B": QWEN4_BASELINE,
}


def spec_for_upstream_id(upstream_id: str) -> BaselineSpec:
    """Resolve the preserved baseline spec for an upstream model id."""
    spec = _UPSTREAM_TO_SPEC.get(str(upstream_id))
    if spec is None:
        raise BaselineEvidenceError(
            f"no preserved baseline owns upstream id {upstream_id!r}"
        )
    return spec


class BaselineEvidenceError(ValueError):
    """The hosted-baseline evidence failed verification (fail-closed)."""


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        raise BaselineEvidenceError(f"required evidence file missing: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _pinned_file_sizes(spec: BaselineSpec) -> dict[str, int]:
    """Parse the pinned (size, digest) table from the preserved fetch script.

    The fetch script is the VERIFIED acquisition manifest: publisher sizes
    plus expected digests for every file in the upstream snapshot. Parsing
    it (ast, no execution) keeps the chain fully in-repo.
    """
    source = spec.fetch_script.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "FILES":
                literal = ast.literal_eval(node.value)
                return {name: int(size) for name, (size, _dg) in literal.items()}
    raise BaselineEvidenceError(
        "could not locate the pinned FILES table in the preserved fetch script"
    )


def compute_baseline_artifact_sha256(
    snapshot: dict[str, Any],
    *,
    pinned_sizes: dict[str, int] | None = None,
) -> str:
    """Combined artifact hash for the pinned upstream snapshot.

    Mirrors ``hash_weight_files``: sha256 over
    ``relative_path\\0<size>\\0<file-digest>\\n`` records for WEIGHT-suffix
    files only, in sorted path order. Sizes come from the pinned fetch
    script; digests from the verified snapshot manifest - both preserved
    in-repo, so the value is recomputable by any party without the
    weights themselves.
    """
    if pinned_sizes is not None:
        sizes = pinned_sizes
    else:
        upstream = str(snapshot.get("model_id", ""))
        sizes = _pinned_file_sizes(spec_for_upstream_id(upstream))
    files = snapshot.get("files")
    if not isinstance(files, dict) or not files:
        raise BaselineEvidenceError("snapshot manifest carries no file digests")
    records: list[tuple[str, int, str]] = []
    for name in sorted(files):
        digest = str(files[name])
        if not _HEX64.match(digest):
            raise BaselineEvidenceError(f"snapshot digest is not 64-hex: {name}")
        if Path(name).suffix.lower() not in WEIGHT_SUFFIXES:
            continue
        size = sizes.get(name)
        if size is None:
            raise BaselineEvidenceError(
                f"pinned size missing for weight file {name!r}"
            )
        records.append((name, size, digest))
    if not records:
        raise BaselineEvidenceError("no weight-suffix files in the snapshot")
    combined = hashlib.sha256()
    for relative_path, size, digest in records:
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    return combined.hexdigest()


def verify_baseline_evidence(
    *, evidence_dir: Path | None = None, spec: BaselineSpec | None = None
) -> dict[str, Any]:
    """Verify the preserved hosted-baseline evidence chain fail-closed.

    Returns the verified payload (result + snapshot + derived artifact
    hash). Raises :class:`BaselineEvidenceError` on ANY mismatch. The
    runner leg binds to the PER-BASELINE preserved runner (``runner.py``
    inside the evidence directory) - the exact code that executed - not
    the mutable live ``research/lumi_lab/v1/baseline.py``.
    """
    root = (
        Path(evidence_dir)
        if evidence_dir is not None
        else (spec.evidence_dir if spec is not None else SMOLLM_BASELINE.evidence_dir)
    )
    result_path = root / "result.json"
    snapshot_path = root / "snapshot.json"
    for required in (result_path, snapshot_path, root / "environment.txt"):
        if not required.is_file():
            raise BaselineEvidenceError(f"evidence file missing: {required}")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BaselineEvidenceError(f"result.json is not valid JSON: {exc}") from exc
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BaselineEvidenceError(f"snapshot.json is not valid JSON: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(snapshot, dict):
        raise BaselineEvidenceError("evidence files must be JSON objects")

    # Spec resolution order: explicit spec argument; the spec that OWNS
    # this evidence directory; otherwise the spec whose upstream model id
    # the snapshot claims (foreign/unclaimed evidence fails closed below
    # through the chain legs, not through directory trust).
    if spec is None:
        try:
            spec = spec_for_evidence_dir(root)
        except BaselineEvidenceError:
            spec = spec_for_upstream_id(str(snapshot.get("model_id", "")))

    # B004 is pinned to the retrieved hosted result, not caller-authored scores.
    if spec == QWEN4_BASELINE and _sha256_file(result_path) != (
        "1b8d32c44d77c45a30c21513d19451a01b2b198c3cf1d1839cc568b868f7d0bb"
    ):
        raise BaselineEvidenceError("hosted B004 result digest mismatch")

    # Chain leg 1: snapshot manifest hash. The hosted runner recorded the
    # sha256 of the snapshot's CANONICAL JSON form (sort_keys + compact
    # separators - the same discipline as RuntimeManifest.canonical_json),
    # so the chain survives pretty-printed preservation while still
    # binding the exact semantic content.
    canonical_snapshot = json.dumps(
        snapshot, sort_keys=True, separators=(",", ":")
    )
    snapshot_hash = hashlib.sha256(canonical_snapshot.encode("utf-8")).hexdigest()
    recorded_snapshot_hash = str(result.get("snapshot_manifest_sha256", ""))
    if snapshot_hash != recorded_snapshot_hash:
        raise BaselineEvidenceError(
            "snapshot manifest hash mismatch: result.json records "
            f"{recorded_snapshot_hash[:16]}... but the file hashes to "
            f"{snapshot_hash[:16]}... (tampered or foreign evidence refused)"
        )
    # Chain leg 2: the exact benchmark suite that ran.
    benchmark_hash = _sha256_file(_BENCHMARK_FILE)
    recorded_benchmark = str(result.get("benchmark_sha256", ""))
    if benchmark_hash != recorded_benchmark:
        raise BaselineEvidenceError(
            "benchmark hash mismatch: result.json records "
            f"{recorded_benchmark[:16]}... but cases.jsonl hashes to "
            f"{benchmark_hash[:16]}..."
        )
    # Chain leg 3: the exact runner that executed (preserved per-baseline).
    preserved_runner = root / "runner.py"
    if not preserved_runner.is_file():
        raise BaselineEvidenceError(
            "preserved runner.py missing from the evidence directory; the "
            "executed runner is not preserved and the chain cannot verify"
        )
    runner_hash = _sha256_file(preserved_runner)
    recorded_runner = str(result.get("runner_sha256", ""))
    if runner_hash != recorded_runner:
        raise BaselineEvidenceError(
            "runner hash mismatch: result.json records "
            f"{recorded_runner[:16]}... but the preserved runner.py hashes "
            f"to {runner_hash[:16]}..."
        )
    # Honesty flags the result must carry.
    if str(snapshot.get("license", "")) != "Apache-2.0":
        raise BaselineEvidenceError("snapshot license is not Apache-2.0")
    if str(result.get("scope", "")).find("not production qualification") == -1:
        raise BaselineEvidenceError(
            "result.json must carry the explicit non-qualification scope"
        )
    # Score arithmetic: per-domain sums must equal the overall counts.
    score = result.get("score")
    if not isinstance(score, dict):
        raise BaselineEvidenceError("result.json carries no score object")
    by_domain = score.get("by_domain")
    if not isinstance(by_domain, dict):
        raise BaselineEvidenceError("score carries no per-domain breakdown")
    domain_correct = sum(int(v.get("correct", 0)) for v in by_domain.values())
    domain_total = sum(int(v.get("total", 0)) for v in by_domain.values())
    if domain_correct != int(score.get("correct", -1)) or domain_total != int(
        score.get("total", -2)
    ):
        raise BaselineEvidenceError(
            "per-domain score sums disagree with the overall score "
            f"({domain_correct}/{domain_total} vs "
            f"{score.get('correct')}/{score.get('total')})"
        )
    predictions = result.get("predictions")
    if not isinstance(predictions, list) or len(predictions) != domain_total:
        raise BaselineEvidenceError(
            f"predictions count {len(predictions) if isinstance(predictions, list) else 0} "
            f"does not equal the recorded case total {domain_total}"
        )
    if int(score.get("missing", 1)) != 0:
        raise BaselineEvidenceError("evidence records missing predictions")

    artifact_sizes = _pinned_file_sizes(spec)
    return {
        "result": result,
        "snapshot": snapshot,
        "spec": spec,
        "snapshot_manifest_sha256": snapshot_hash,
        "artifact_sha256": compute_baseline_artifact_sha256(
            snapshot, pinned_sizes=artifact_sizes
        ),
    }


async def ingest_hosted_baseline_result(
    session: AsyncSession,
    *,
    actor: str,
    spec: BaselineSpec | None = None,
    evidence_dir: Path | None = None,
) -> tuple[ModelRecordModel, DatasetModel, EvalRunModel]:
    """Ingest a VERIFIED hosted baseline evidence record into the registry.

    The executed result is preserved exactly as recorded (LUMI-BASELINE-001:
    2/24 FAILED; LUMI-BASELINE-002: 5/24 FAILED - neither model qualifies).
    Every run is ``external_execution`` (hosted research runner, not a
    platform-attested runtime) and therefore can never promote any model -
    it is an evidence record until platform-bound re-evaluation.
    """
    verified = verify_baseline_evidence(spec=spec, evidence_dir=evidence_dir)
    baseline: BaselineSpec = verified["spec"]  # type: ignore[assignment]
    result: dict[str, Any] = verified["result"]
    snapshot: dict[str, Any] = verified["snapshot"]
    artifact_sha256 = verified["artifact_sha256"]
    score = result["score"]
    cases_total = int(score["total"])
    cases_correct = int(score["correct"])
    qualified = cases_correct == cases_total and cases_total > 0

    model = await session.get(ModelRecordModel, baseline.model_id)
    if model is None:
        model = ModelRecordModel(
            model_id=baseline.model_id,
            name=baseline.model_name,
            family=baseline.family,
            weights_source="open-weights-upstream",
            base_model=None,
            license_reference=baseline.license_reference,
            version="v1",
            artifact_sha256=artifact_sha256,
            parameters={
                "upstream_id": snapshot.get("model_id"),
                "upstream_revision": snapshot.get("revision"),
                "parameters_count": baseline.parameters_count,
                "file_digests": snapshot.get("files", {}),
                "qualification": baseline.qualification_note,
                "commercial_model": False,
                "ingested_from": f"{baseline.ingested_from} (evidence tag {baseline.tag})",
            },
            status="registered",
            notes=baseline.notes,
        )
        session.add(model)
    elif model.artifact_sha256 != artifact_sha256:
        raise BaselineEvidenceError(
            f"model {baseline.model_id} already registered with a different "
            "artifact hash; evidence cannot re-bind another snapshot"
        )

    dataset = await session.get(DatasetModel, BASELINE_DATASET_ID)
    if dataset is None:
        dataset = DatasetModel(
            dataset_id=BASELINE_DATASET_ID,
            name="Lumi public synthetic baseline suite (24 cases)",
            version="v1",
            description=(
                "Public synthetic development baseline executed by the "
                "hosted research runner; NOT production qualification."
            ),
            license_reference="internal - public synthetic evaluation suite",
            permitted_uses=["evaluation"],
            status="registered",
            synthetic=True,
            source_id=None,
            provenance={
                "origin": "research/lumi_lab/v1/cases.jsonl",
                "benchmark_sha256": result.get("benchmark_sha256"),
            },
            content_manifest=[],
            artifact_sha256=str(result.get("benchmark_sha256", "")),
            item_count=cases_total,
        )
        session.add(dataset)
    elif dataset.artifact_sha256 != str(result.get("benchmark_sha256", "")):
        raise BaselineEvidenceError(
            "baseline dataset already registered with a different benchmark hash"
        )

    run = EvalRunModel(
        eval_run_id=f"eval-{uuid.uuid4()}",
        experiment_id=None,
        provider=BASELINE_PROVIDER,
        benchmark=baseline.benchmark,
        benchmark_version="1",
        model_id=baseline.model_id,
        model_version=model.version,
        model_artifact_sha256=artifact_sha256,
        dataset_id=BASELINE_DATASET_ID,
        dataset_version=dataset.version,
        dataset_sha256=str(result.get("benchmark_sha256", "")),
        execution_config={
            "benchmark_scope": "synthetic-only",
            "external_execution": True,
            "external_environment": baseline.external_environment,
            "evidence_tag": baseline.tag,
            "snapshot_manifest_sha256": result.get("snapshot_manifest_sha256"),
            "benchmark_sha256": result.get("benchmark_sha256"),
            "runner_sha256": result.get("runner_sha256"),
            "torch": result.get("torch"),
            "transformers": result.get("transformers"),
            "device": result.get("device"),
            "dtype": result.get("dtype", "float32"),
            "seed": result.get("seed"),
            "max_new_tokens": result.get("max_new_tokens"),
            "do_sample": result.get("do_sample"),
            "scope": result.get("scope"),
            "commercial_model": False,
            "ingested_by": actor,
        },
        metrics={
            "strict_exact_match": round(cases_correct / max(cases_total, 1), 4),
            "correct": cases_correct,
            "total": cases_total,
            "by_domain": score.get("by_domain", {}),
        },
        cases_total=cases_total,
        cases_passed=cases_correct,
        passed=qualified,  # False: qualification FAILED, recorded honestly
        case_results=list(result.get("predictions", [])),
    )
    session.add(run)

    session.add(
        AuditEventModel(
            actor=actor,
            action="research.hosted_baseline_ingested",
            detail={
                "model_id": baseline.model_id,
                "eval_run_id": run.eval_run_id,
                "benchmark": baseline.benchmark,
                "artifact_sha256": artifact_sha256,
                "strict_exact_match": f"{cases_correct}/{cases_total}",
                "qualification": "FAILED" if not qualified else "PASSED",
                "commercial_model": False,
                "source": baseline.ingested_from,
                "evidence_tag": baseline.tag,
            },
        )
    )
    await session.flush()
    return model, dataset, run

__all__ = [
    "ALL_BASELINES",
    "QWEN4_BASELINE",
    "BASELINE_BENCHMARK",
    "BASELINE_DATASET_ID",
    "BASELINE_EVIDENCE_TAG",
    "BASELINE_MODEL_ID",
    "BASELINE_MODEL_NAME",
    "BASELINE_PROVIDER",
    "QWEN17_BASELINE",
    "QWEN17_BASELINE_BENCHMARK",
    "QWEN17_BASELINE_EVIDENCE_TAG",
    "QWEN17_BASELINE_MODEL_ID",
    "QWEN_BASELINE",
    "QWEN_BASELINE_BENCHMARK",
    "QWEN_BASELINE_EVIDENCE_TAG",
    "QWEN_BASELINE_MODEL_ID",
    "SMOLLM_BASELINE",
    "BaselineEvidenceError",
    "BaselineSpec",
    "compute_baseline_artifact_sha256",
    "ingest_hosted_baseline_result",
    "spec_for_evidence_dir",
    "spec_for_upstream_id",
    "verify_baseline_evidence",
]
