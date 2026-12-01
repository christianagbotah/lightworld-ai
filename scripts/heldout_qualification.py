"""Execute the confidential held-out qualification run (DIRECTIVE 011 Task 4).

Runs the ACTUAL model against the CONFIDENTIAL held-out evaluation
through the APPROVED mechanism only:

* ``load_heldout_suite`` (fail-closed): the suite file must carry its
  self-digest and match the digest SEALED in the repository - no
  content is embedded, generated or reconstructed here, and nothing
  about the items is printed.
* The model is loaded through the CORRECTED operational runtime engine
  (DIRECTIVE 011 Task 1): streaming artifact hashing, native-precision
  (BF16) loading, model-native chat-template rendering with Qwen
  thinking mode disabled, special-token-free streaming output, greedy
  decoding, fixed token budget.
* Answers are scored with the approved ``score_heldout_item`` contract
  and aggregated per capability axis (aggregate-only records are safe
  to persist; per-item answers are written ONLY to an operator path
  OUTSIDE the repository).
* The production-qualification gate is evaluated and recorded exactly
  (``heldout_run_supports_production_qualification``).

Honesty rules (binding):
* The private questions, answer keys and dataset content NEVER enter the
  repository; this script prints item ids and pass/fail flags only.
* An ENGINEER-executed run is NOT an independent review: the
  qualification protocol (docs/research/MODEL_QUALIFICATION_PROTOCOL.md
  G2) requires two independent reviewers. The record says so plainly.
* No qualification is granted by running this script; the gate verdict
  is reported exactly as computed.

Usage:

    python scripts/heldout_qualification.py \
        --suite /var/lib/lightworld/eval/lumibench-heldout-v1.json \
        --artifact-dir artifacts/Qwen3-0.6B \
        --answers-output /var/lib/lightworld/eval/runs/answers.json \
        --record-output docs/research/evidence/HELDOUT-RUN-001/run-record.json
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.gateway.weight_verification import (  # noqa: E402
    hash_weight_files,
)
from lightworld_ai.research.lumibench.heldout import (  # noqa: E402
    aggregate_heldout_run,
    heldout_run_supports_production_qualification,
    load_heldout_suite,
    score_heldout_item,
)
from lightworld_ai.serving.engines import TransformersEngine  # noqa: E402
from lightworld_ai.serving.llamacpp import LlamaCppEngine  # noqa: E402


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _fail(message: str) -> None:
    print(f"REFUSED: {message}", file=sys.stderr)
    raise SystemExit(2)


async def execute_run(args: argparse.Namespace) -> dict[str, object]:
    # ---- suite: approved mechanism only (sealed digest, fail-closed) ----
    suite_path = Path(args.suite)
    try:
        suite_name, items = load_heldout_suite(suite_path)
    except Exception as exc:  # fail-closed operator surface
        _fail(f"held-out suite refused to load: {exc}")
        raise

    # ---- artifact: hash-verified before anything is loaded --------------
    artifact_dir = Path(args.artifact_dir)
    manifest_path = artifact_dir / "manifest.json"
    if not manifest_path.exists():
        _fail(f"artifact manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text())
    on_disk = hash_weight_files(artifact_dir)
    if str(on_disk["combined_sha256"]) != str(manifest["artifact_sha256"]):
        _fail("artifact hash does not match its manifest (drift or tampering)")

    # ---- the CORRECTED operational runtime engine -----------------------
    # The engine follows the artifact manifest: "transformers" (safetensors
    # snapshot, native precision) or "llamacpp" (the genuine llama.cpp
    # runtime serving the verified GGUF). Both paths carry the DIRECTIVE
    # 011 corrections: streaming artifact hashing, native chat-template
    # rendering with Qwen thinking mode disabled, special-token-free
    # streamed output and greedy decoding.
    engine_kind = str(manifest.get("engine", "transformers"))
    if engine_kind == "llamacpp":
        engine = LlamaCppEngine(
            server_bin=str(manifest["llama_server_bin"]),
            port=_free_port(),
            threads=int(manifest.get("llama_threads", 2)),
            context_window_tokens=int(
                manifest.get("context_window_tokens", 4096)
            ),
            extra_server_args=[
                arg
                for arg in str(manifest.get("llama_extra_args", "")).split()
                if arg
            ],
            disable_thinking=True,
            temperature=0.0,
            startup_timeout_seconds=900.0,
            request_timeout_seconds=float(args.stream_timeout),
        )
    elif engine_kind == "transformers":
        engine = TransformersEngine(
            device="cpu",
            dtype="auto",  # native precision: BF16 stays BF16
            stream_timeout_seconds=float(args.stream_timeout),
        )
    else:
        _fail(f"unknown engine kind in manifest: {engine_kind!r}")
        raise AssertionError("unreachable")  # pragma: no cover
    evidence = engine.load(artifact_dir)
    if evidence.combined_sha256 != str(manifest["artifact_sha256"]):
        _fail("engine loaded-bytes hash disagrees with the manifest")

    # ---- run every item: greedy, fixed budget, native chat template -----
    answers: dict[str, str] = {}
    per_item: list[dict[str, object]] = []
    for index, item in enumerate(items, start=1):
        chunks: list[str] = []
        async for chunk in engine.generate_stream(
            item.question, max_tokens=int(args.max_tokens)
        ):
            chunks.append(chunk)
        answer = "".join(chunks)
        answers[item.item_id] = answer
        passed = score_heldout_item(item, answer)
        per_item.append(
            {
                "item_id": item.item_id,
                "capability_axis": item.capability_axis,
                "difficulty": item.difficulty,
                "passed": bool(passed),
                "generated_tokens_approx": len(answer.split()),
            }
        )
        print(
            f"  [{index}/{len(items)}] {item.item_id} "
            f"({item.capability_axis}) -> "
            f"{'PASS' if passed else 'FAIL'}"
        )

    suite_sha = _sha256_file(suite_path)
    record = aggregate_heldout_run(suite_name, suite_sha, items, answers)
    gate_ok, gate_reason = heldout_run_supports_production_qualification(record)
    if engine_kind == "llamacpp":
        engine_identity = dict(getattr(engine, "server_identity", {}) or {})
        engine_label = "llama.cpp llama-server (genuine runtime, GGUF)"
        template_mode = engine.last_template_mode or "gguf-embedded-chat-template"
        dtype_label = "gguf quantized (Q4_K_M); dtype not applicable"
    else:
        engine_identity = {}
        engine_label = "transformers (operational runtime, DIRECTIVE 011 corrections)"
        template_mode = "model-native (thinking disabled)"
        dtype_label = engine.loaded_dtype

    run_record: dict[str, object] = {
        "run_id": args.run_id,
        "executed_at": datetime.now(UTC).isoformat(),
        "directive": "DIRECTIVE 011 Task 4 - confidential qualification run",
        "scope": (
            "engineer-executed held-out evaluation run; aggregate record "
            "only - no item content, questions, answer keys or dataset "
            "material is published"
        ),
        "model": {
            "identity": str(manifest["model_identity"]),
            "revision": str(manifest["model_version"]),
            "license_family": str(manifest.get("license_family", "")),
            "artifact_sha256": str(manifest["artifact_sha256"]),
            "tokenizer_sha256": str(manifest["tokenizer_sha256"]),
        },
        "execution": {
            "engine": engine_label,
            "engine_identity": engine_identity,
            "dtype": dtype_label,
            "chat_template_mode": f"{template_mode} (thinking disabled)",
            "special_tokens": "removed from output",
            "artifact_read_mode": evidence.artifact_read_mode,
            "decoding": "greedy (temperature=0, do_sample=False)",
            "max_new_tokens": int(args.max_tokens),
            "runner_sha256": _sha256_file(Path(__file__)),
            "suite_name": suite_name,
            "suite_sha256": suite_sha,
        },
        "results": record.to_dict(),
        "production_qualification_gate": {
            "granted": bool(gate_ok),
            "reason": gate_reason,
        },
        "independent_review": {
            "status": "pending",
            "note": (
                "This run was executed by the implementation engineer. The "
                "qualification protocol (G2) requires at least two "
                "independent reviewers re-deriving the score from raw "
                "artifacts before any qualification decision; no "
                "qualification is granted by this record."
            ),
        },
        "capability_claimed": False,
    }

    # ---- per-item answers stay OUTSIDE the repository --------------------
    engine.unload()
    answers_path = Path(args.answers_output)
    if str(answers_path).startswith(str(REPO_ROOT)):
        _fail(
            "per-item answers must be written OUTSIDE the repository "
            "(confidential content)"
        )
    answers_path.parent.mkdir(parents=True, exist_ok=True)
    answers_path.write_text(
        json.dumps(
            {
                "run_id": args.run_id,
                "suite_name": suite_name,
                "suite_sha256": suite_sha,
                "per_item": per_item,
                "answers": answers,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    print(f"per-item answers (confidential) written to: {answers_path}")
    return run_record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--answers-output", type=Path, required=True)
    parser.add_argument("--record-output", type=Path, required=True)
    parser.add_argument("--run-id", default="HELDOUT-RUN-001")
    parser.add_argument("--max-tokens", type=int, default=96)
    parser.add_argument("--stream-timeout", type=float, default=240.0)
    args = parser.parse_args()

    run_record = asyncio.run(execute_run(args))

    record_path = Path(args.record_output)
    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(
        json.dumps(run_record, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"aggregate run record written to: {record_path}")
    gate = run_record["production_qualification_gate"]
    print(f"production qualification gate: {gate}")


if __name__ == "__main__":
    main()
