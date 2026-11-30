"""DIRECTIVE 008 addendum B: GENUINE LoRA supervised fine-tuning tests.

These tests execute REAL torch+peft+transformers supervised fine-tuning
on CPU against a tiny locally-built safetensors model artifact and a
VERIFIED dataset artifact (train/validation/test splits). They run
wherever the genuine stack is installed (the genuine-AI hosted CI job
and provisioned dev hosts) and skip with an explicit reason elsewhere
(the fail-closed construction gates are covered separately in
``test_training_execution_d008.py``).

Covers the addendum B requirements:

* LOAD AND VERIFY the actual dataset artifacts: the registered dataset
  (items + splits) travels with the manifest and must hash to the
  ``dataset_artifact_sha256`` binding; tampered items or a missing
  artifact refuse execution.
* TOKENIZE the verified training examples with the base-model tokenizer.
* SEPARATE training, validation and independent test datasets: all
  three splits must exist, partition the items exactly, and the final
  evaluation reports validation loss AND independent test loss.
* GENUINE supervised fine-tuning: real batches, forward pass, loss on
  masked labels, backpropagation, optimizer + scheduler steps.
* LoRA vs QLoRA distinction: QLoRA refuses without bitsandbytes/CUDA
  (actual quantization is never simulated).
* Checkpoints save adapter tensors + optimizer + scheduler + RNG state;
  recovery RESTORES them (executor resume path).
* UNINTERRUPTED versus RESUMED training consistency: the resumed run's
  losses and final adapter match the uninterrupted run exactly.
* Resource limits (steps, wall-clock, memory ceiling) and the
  authorization gates are enforced.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

torch = pytest.importorskip("torch", reason="genuine training needs torch")
transformers = pytest.importorskip(
    "transformers", reason="genuine training needs transformers"
)
pytest.importorskip("peft", reason="genuine training needs peft")

from lightworld_ai.research.datasets import build_manifest  # noqa: E402
from lightworld_ai.research.training.execution import (  # noqa: E402
    TORCH_PEFT,
    TorchPeftBackend,
    TrainingExecutionError,
    TrainingExecutor,
    build_executor,
)
from lightworld_ai.research.training.integrity import (  # noqa: E402
    splits_binding_sha256,
)

# Deterministic CPU math for the uninterrupted-vs-resumed comparison.
torch.set_num_threads(1)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# Tiny genuine model + verified dataset payloads.
_CORPUS = [
    "the lightworld model streams genuine tokens",
    "the answer is forty two",
    "genuine inference reads real artifact bytes",
    "the verified dataset binds training evidence",
    "the answer is forty two tokens",
    "lightworld adapters train on verified items",
    "the independent test split stays held out",
    "validation loss guides the training loop",
    "the scheduler steps with the optimizer",
    "checkpoints save rng and optimizer state",
    "the resumed run continues the trajectory",
    "the uninterrupted run reaches completion",
]
_TRAIN = [0, 2, 3, 5, 8, 9, 10, 11]
_VALIDATION = [1, 4]
_TEST = [6, 7]


def _build_tiny_model(directory: Path) -> Path:
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers
    from transformers import PreTrainedTokenizerFast

    vocab_tokens = [
        "<pad>", "<s>", "</s>", "<unk>", "the", "lightworld", "model",
        "genuine", "inference", "streams", "tokens", "answer", "is",
        "forty", "two", "hello", "world", "test", "a", "b", "c", "d",
        "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p",
        "verified", "dataset", "binds", "training", "evidence", "reads",
        "real", "artifact", "bytes", "adapters", "train", "on", "items",
        "independent", "split", "stays", "held", "out", "validation",
        "loss", "guides", "loop", "scheduler", "steps", "with", "rng",
        "optimizer", "state", "checkpoints", "save", "and",
    ]
    vocab = {token: idx for idx, token in enumerate(vocab_tokens)}
    directory.mkdir(parents=True, exist_ok=True)
    tok = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.decoder = decoders.WordPiece()
    tok.save(str(directory / "tokenizer.json"))
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_file=str(directory / "tokenizer.json"),
        unk_token="<unk>",
        pad_token="<pad>",
        bos_token="<s>",
        eos_token="</s>",
    )
    tokenizer.save_pretrained(str(directory))
    config = transformers.GPT2Config(
        vocab_size=len(vocab),
        n_positions=64,
        n_embd=32,
        n_layer=2,
        n_head=2,
        bos_token_id=1,
        eos_token_id=2,
        pad_token_id=0,
    )
    model = transformers.GPT2LMHeadModel(config)
    torch.manual_seed(20261130)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.copy_(torch.randn(parameter.shape) * 0.02)
    model.save_pretrained(str(directory), safe_serialization=True)
    return directory


def _dataset_payload() -> dict[str, object]:
    return {
        "items": list(_CORPUS),
        "splits": {"train": _TRAIN, "validation": _VALIDATION, "test": _TEST},
    }


def _training_manifest(
    *, artifact_dir: Path, dataset: dict[str, object], max_steps: int = 6
) -> dict[str, object]:
    from lightworld_ai.gateway.weight_verification import hash_weight_files

    _item_manifest, dataset_hash = build_manifest(
        [str(i) for i in dataset["items"]]  # type: ignore[index]
    )
    splits = dataset["splits"]  # type: ignore[index]
    weights_hash = str(
        hash_weight_files(artifact_dir)["combined_sha256"]
    )
    return {
        "job_name": "genuine-sft",
        "base_model_id": "tiny-base",
        "base_model_version": "v1",
        "base_model_artifact_sha256": weights_hash,
        "dataset_id": "genuine-dataset",
        "dataset_version": "v1",
        "dataset_artifact_sha256": dataset_hash,
        "dataset_splits_sha256": splits_binding_sha256(splits),
        "adapter_name": "genuine-adapter",
        "learning_rate": 5e-4,
        "batch_size": 2,
        "max_steps": max_steps,
        "resource_limits": {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 16,
            "max_steps": max_steps,
        },
        "authorization": {
            "authorized_by": "operator@lightworld.local",
            "scope": "adapter-training:tiny-base:genuine-dataset",
        },
        "extra_config": {
            "artifact_dir": str(artifact_dir),
            "dataset": dataset,
            "seed": 7,
            "lora_rank": 4,
            "lora_alpha": 8,
            "lora_target_modules": ["c_attn"],
            "max_seq_len": 48,
        },
    }


def _manifest_sha(manifest: dict[str, object]) -> str:
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


async def _run_to_completion(executor: TrainingExecutor, job_id: str):
    job = await executor.run(job_id)
    assert job.status == "completed", job.failure_reason
    return job


@pytest.fixture()
def tiny_artifact(tmp_path: Path) -> Path:
    return _build_tiny_model(tmp_path / "tiny-model")


@pytest.fixture()
def genuine_executor(tmp_path: Path, tiny_artifact: Path) -> TrainingExecutor:
    return build_executor(
        backend_kind=TORCH_PEFT, workdir=tmp_path / "training-state"
    )


# ----------------------------------------------------------------------
# Genuine SFT over the VERIFIED dataset artifact.
# ----------------------------------------------------------------------
class TestGenuineSupervisedFineTuning:
    async def test_genuine_sft_completes_with_real_losses(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=_dataset_payload()
        )
        job = genuine_executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        assert genuine_executor._backend.kind == TORCH_PEFT
        job = await _run_to_completion(genuine_executor, job.job_id)

        # Genuine training flags + real loss records (not random ids).
        assert job.to_dict()["genuine_training"] is True
        assert len(job.step_records) == 6
        losses = [float(r["loss"]) for r in job.step_records]
        assert all(0.0 < loss < 20.0 for loss in losses)
        assert len({round(loss, 8) for loss in losses}) > 1, (
            "identical losses suggest a degenerate update loop"
        )
        assert all(int(r["tokens_seen"]) > 0 for r in job.step_records)

        # Separate validation + INDEPENDENT test evaluation recorded.
        evaluation = job.evaluation
        assert evaluation["backend"] == TORCH_PEFT
        assert evaluation["genuine_training"] is True
        assert "eval/loss" in evaluation
        assert "eval/test_loss" in evaluation

        # Genuine adapter export with LoRA method recorded.
        export = job.adapter_export
        assert export["genuine_adapter"] is True
        assert export["peft_method"] == "lora"
        assert export["combined_sha256"]
        assert any(
            f["path"].endswith(".safetensors") for f in export["files"]
        )

    async def test_adapter_tensors_differ_from_initialization(
        self, tmp_path: Path, tiny_artifact: Path
    ) -> None:
        """Proof the training updates touched real adapter weights: the
        trained adapter state must differ from a freshly-attached one
        initialized with the same seed."""
        dataset = _dataset_payload()
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        executor = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-diff"
        )
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        job = await _run_to_completion(executor, job.job_id)
        backend: TorchPeftBackend = executor._backend  # type: ignore[assignment]
        trained = backend._model.state_dict()
        # A FRESH backend over the same manifest seeds the same adapter
        # initialization; after genuine training the weights diverge.
        fresh_backend = TorchPeftBackend(device="cpu")
        fresh_manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        from lightworld_ai.research.training.execution import TrainingJob

        fresh_job = TrainingJob(
            job_id="job-fresh-compare",
            manifest=fresh_manifest,
            manifest_sha256=_manifest_sha(fresh_manifest),
            requested_by="operator@lightworld.local",
            backend_kind=TORCH_PEFT,
        )
        fresh_backend.begin(fresh_job, tmp_path / "fresh-begin")
        fresh_state = fresh_backend._model.state_dict()
        lora_names = [
            name for name in trained if "lora" in name.lower()
        ]
        assert lora_names, "no LoRA adapter tensors in the state dict"
        differing = [
            name
            for name in lora_names
            if not torch.equal(trained[name], fresh_state[name])
        ]
        assert differing, (
            "trained adapter tensors equal fresh initialization - "
            "no genuine update happened"
        )

    async def test_tokenization_consumes_verified_examples(
        self, tiny_artifact: Path
    ) -> None:
        """The training batches come from the verified train split (the
        tokenizer encodes the dataset text, never random token ids)."""
        dataset = _dataset_payload()
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset, max_steps=2
        )
        executor = build_executor(
            backend_kind=TORCH_PEFT, workdir=tiny_artifact.parent / "state-tok"
        )
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        backend: TorchPeftBackend = executor._backend  # type: ignore[assignment]
        original_tokenize = backend._tokenize_batch
        original_run_step = backend.run_step

        # Instrument: record every batch the tokenizer sees, and the
        # batches tokenized INSIDE each optimizer step specifically.
        tokenized: list[list[str]] = []
        step_batches: list[list[str]] = []

        def _tokenize_spy(batch: list[str]) -> dict[str, object]:
            tokenized.append(list(batch))
            return original_tokenize(batch)

        def _run_step_spy(step: int):
            before = len(tokenized)
            outcome = original_run_step(step)
            step_batches.extend(tokenized[before:])
            return outcome

        backend._tokenize_batch = _tokenize_spy  # type: ignore[method-assign]
        backend.run_step = _run_step_spy  # type: ignore[method-assign]
        job = await _run_to_completion(executor, job.job_id)

        corpus_set = set(dataset["items"])  # type: ignore[index]
        train_set = {dataset["items"][i] for i in _TRAIN}  # type: ignore[index]
        # Everything the tokenizer ever saw came from the verified dataset.
        assert tokenized, "no batches were ever tokenized"
        assert all(set(batch) <= corpus_set for batch in tokenized)
        # The optimizer steps consumed ONLY train-split items.
        assert step_batches, "no batches were tokenized inside run_step"
        assert all(set(batch) <= train_set for batch in step_batches), (
            "optimizer steps consumed text outside the verified train split"
        )
        # Evaluation consumed the separate validation/test splits.
        assert len(tokenized) > len(step_batches), (
            "no held-out evaluation batches were tokenized"
        )

# ----------------------------------------------------------------------
# Dataset verification gates (PR #13's permanent contract).
# ----------------------------------------------------------------------
class TestDatasetVerificationGates:
    async def test_tampered_dataset_item_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        # The manifest binds the CLEAN dataset hash; the payload that
        # travels with the job has a swapped item -> verification fails.
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=_dataset_payload()
        )
        shipped = manifest["extra_config"]["dataset"]
        assert isinstance(shipped, dict)
        tampered_items = list(shipped["items"])  # type: ignore[index]
        tampered_items[0] = "tampered content"
        shipped["items"] = tampered_items  # type: ignore[index]
        with pytest.raises(
            TrainingExecutionError, match="dataset artifact verification FAILED"
        ):
            job = genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )
            await genuine_executor.run(job.job_id)

    async def test_missing_test_split_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        dataset = _dataset_payload()
        del dataset["splits"]["test"]  # type: ignore[index]
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        with pytest.raises(TrainingExecutionError, match="split 'test'"):
            job = genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )
            await genuine_executor.run(job.job_id)

    async def test_overlapping_splits_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        dataset = _dataset_payload()
        dataset["splits"]["test"] = list(dataset["splits"]["train"])  # type: ignore[index]
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        job = genuine_executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        with pytest.raises(TrainingExecutionError, match="partition"):
            await genuine_executor.run(job.job_id)

    async def test_tampered_split_assignment_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        # DIRECTIVE 009 Task 1: the manifest binds the approved split
        # assignment hash; swapping an evaluation item into the training
        # split after manifest validation refuses execution.
        dataset = _dataset_payload()
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        shipped = manifest["extra_config"]["dataset"]
        assert isinstance(shipped, dict)
        # Move a test-split item into the training split after the
        # manifest bound the approved assignment.
        shipped["splits"]["train"] = list(  # type: ignore[index]
            shipped["splits"]["train"]  # type: ignore[index]
        )
        shipped["splits"]["test"] = list(  # type: ignore[index]
            shipped["splits"]["test"]  # type: ignore[index]
        )
        moved = shipped["splits"]["test"].pop(0)  # type: ignore[index]
        shipped["splits"]["train"].append(moved)  # type: ignore[index]
        shipped["splits"]["test"].append(  # type: ignore[index]
            shipped["splits"]["train"].pop(0)  # type: ignore[index]
        )
        with pytest.raises(TrainingExecutionError, match="splits binding"):
            job = genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )
            await genuine_executor.run(job.job_id)

    async def test_missing_splits_binding_refused_at_submission(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=_dataset_payload()
        )
        del manifest["dataset_splits_sha256"]
        with pytest.raises(
            TrainingExecutionError, match="dataset splits binding hash"
        ):
            genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )

    async def test_cross_split_contamination_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        # DIRECTIVE 009 Task 1: a near-duplicate evaluation item that
        # crosses the training boundary refuses execution.
        dataset = _dataset_payload()
        items = list(dataset["items"])  # type: ignore[index]
        # A validation item lightly extended (one appended word) into the
        # train split: near-duplicate crossing train/validation.
        validation_ordinal = dataset["splits"]["validation"][0]  # type: ignore[index]
        reworded = str(items[validation_ordinal]) + " now"
        items.append(reworded)
        dataset["items"] = items  # type: ignore[index]
        dataset["splits"]["train"] = [  # type: ignore[index]
            *dataset["splits"]["train"],  # type: ignore[index]
            len(items) - 1,
        ]
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        with pytest.raises(TrainingExecutionError, match="contamination"):
            job = genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )
            await genuine_executor.run(job.job_id)

    async def test_exact_duplicate_crossing_boundaries_refused(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        dataset = _dataset_payload()
        items = list(dataset["items"])  # type: ignore[index]
        # Exact duplicate of a test item placed in the training split.
        test_ordinal = dataset["splits"]["test"][0]  # type: ignore[index]
        items.append(str(items[test_ordinal]))
        dataset["items"] = items  # type: ignore[index]
        dataset["splits"]["train"] = [  # type: ignore[index]
            *dataset["splits"]["train"],  # type: ignore[index]
            len(items) - 1,
        ]
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        with pytest.raises(
            TrainingExecutionError, match="exact-duplicate"
        ):
            job = genuine_executor.submit(
                manifest=manifest,
                manifest_sha256=_manifest_sha(manifest),
                requested_by="operator@lightworld.local",
            )
            await genuine_executor.run(job.job_id)


# ----------------------------------------------------------------------
# LoRA vs QLoRA distinction + safetensors enforcement.
# ----------------------------------------------------------------------
class TestMethodDistinctionAndSafety:
    def test_qlora_refused_without_quantization_stack(
        self, tiny_artifact: Path
    ) -> None:
        backend = TorchPeftBackend(device="cpu")
        backend._peft_method = "qlora"
        available, reason = backend.available()
        if torch.cuda.is_available():
            pytest.skip("CUDA host: bitsandbytes path is genuinely viable")
        assert not available
        assert "QLoRA refuses" in reason
        assert "bitsandbytes" in reason or "CUDA" in reason

    async def test_pickle_base_weights_refused(
        self, tmp_path: Path, tiny_artifact: Path
    ) -> None:
        unsafe = tmp_path / "pickle-base"
        unsafe.mkdir()
        (unsafe / "model.bin").write_bytes(b"pickle-payload" * 16)
        dataset = _dataset_payload()
        from lightworld_ai.gateway.weight_verification import hash_weight_files

        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset
        )
        # Bind the hash to the pickle artifact so the SAFETENSORS gate
        # (not the hash gate) is what fires.
        manifest["base_model_artifact_sha256"] = str(
            hash_weight_files(unsafe)["combined_sha256"]
        )
        manifest["extra_config"]["artifact_dir"] = str(unsafe)
        executor = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-pickle"
        )
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        with pytest.raises(TrainingExecutionError, match="safetensors"):
            await executor.run(job.job_id)


# ----------------------------------------------------------------------
# Checkpoint completeness + uninterrupted-vs-resumed consistency.
# ----------------------------------------------------------------------
class TestCheckpointRecovery:
    async def test_checkpoint_payload_contains_full_state(
        self, genuine_executor: TrainingExecutor, tiny_artifact: Path
    ) -> None:
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=_dataset_payload(), max_steps=2
        )
        job = genuine_executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        job = await _run_to_completion(genuine_executor, job.job_id)
        backend: TorchPeftBackend = genuine_executor._backend  # type: ignore[assignment]
        payload = backend.checkpoint_payload(job.completed_steps)
        from lightworld_ai.research.training.safe_checkpoint import (
            MAGIC,
            deserialize_safe_checkpoint,
        )

        assert payload[: len(MAGIC)] == MAGIC, "payload is the safe container"
        state = deserialize_safe_checkpoint(payload)
        assert state["format"] == "lightworld-safe-checkpoint-v1"
        # Bound to the exact job + manifest (DIRECTIVE 009 Task 1).
        assert state["job_id"] == job.job_id
        assert state["manifest_sha256"] == job.manifest_sha256
        assert any("lora" in name.lower() for name in state["model_state"])
        assert state["optimizer_state"]
        assert state["scheduler_state"] is not None
        assert "torch" in state["rng_states"]
        assert "python" in state["rng_states"]
        # No pickle anywhere in the payload: torch.load with
        # weights_only=True rejects non-pickle bytes; the safe container
        # must therefore FAIL to load (it is deliberately not a pickle).
        try:
            torch.load(
                __import__("io").BytesIO(payload),
                map_location="cpu",
                weights_only=True,
            )
        except Exception:  # noqa: S110 - expected rejection
            pass  # the safe container is deliberately not a pickle blob
        else:
            raise AssertionError("pickle payload must not load as a pickle")

    async def test_uninterrupted_vs_resumed_consistency(
        self, tmp_path: Path, tiny_artifact: Path
    ) -> None:
        """THE addendum B proof: an interrupted-then-resumed run reaches
        the SAME losses and the SAME final adapter as an uninterrupted
        run of the same manifest."""
        dataset = _dataset_payload()
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset, max_steps=6
        )
        sha = _manifest_sha(manifest)

        # Run A: uninterrupted, 6 steps.
        executor_a = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-a",
            checkpoint_interval=3,
        )
        job_a = executor_a.submit(
            manifest=manifest, manifest_sha256=sha,
            requested_by="operator@lightworld.local",
        )
        job_a = await _run_to_completion(executor_a, job_a.job_id)
        losses_a = [float(r["loss"]) for r in job_a.step_records]
        export_a = job_a.adapter_export

        # Run B: interrupted after step 3 (checkpoint saved), then a FRESH
        # executor (process restart) resumes from the verified checkpoint.
        executor_b = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-b",
            checkpoint_interval=3,
        )
        job_b = executor_b.submit(
            manifest=manifest, manifest_sha256=sha,
            requested_by="operator@lightworld.local",
        )

        async def _cancel_after_step3() -> None:
            while executor_b.job(job_b.job_id).completed_steps < 3:
                await asyncio.sleep(0.001)
            executor_b.cancel(job_b.job_id)

        canceller = asyncio.create_task(_cancel_after_step3())
        interrupted = await executor_b.run(job_b.job_id)
        await canceller
        assert interrupted.status == "interrupted"
        # Interruption lands anywhere at/after the first interval
        # checkpoint (step 3); the exact point depends on thread timing.
        assert 3 <= interrupted.completed_steps <= 5
        assert interrupted.checkpoints, "no checkpoint saved at interruption"

        # FRESH executor over the same workdir = process restart.
        executor_c = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-b",
            checkpoint_interval=3,
        )
        resumed = await executor_c.resume(job_b.job_id)
        assert resumed.status == "completed", resumed.failure_reason
        assert resumed.completed_steps == 6

        # Compare per-step losses (records carry the step index): the
        # resumed run must record exactly one outcome per step and every
        # post-resume step must match the uninterrupted trajectory.
        loss_map_b = {
            int(r["step"]): float(r["loss"]) for r in resumed.step_records
        }
        assert len(loss_map_b) == 6, "resumed run recorded wrong step count"
        assert set(loss_map_b) == {0, 1, 2, 3, 4, 5}
        assert [loss_map_b[i] for i in range(3)] == losses_a[:3], (
            "pre-interruption losses diverged - runs are not deterministic"
        )
        assert [loss_map_b[i] for i in (3, 4, 5)] == losses_a[3:], (
            "resumed losses diverged from the uninterrupted run: "
            f"{[loss_map_b[i] for i in (3, 4, 5)]} vs {losses_a[3:]} "
            "(checkpoint state restoration is incomplete)"
        )
        export_b = resumed.adapter_export
        assert (
            export_b["combined_sha256"] == export_a["combined_sha256"]
        ), "final adapter differs between uninterrupted and resumed runs"
        assert resumed.evaluation["eval/loss"] == job_a.evaluation["eval/loss"]

    async def test_memory_ceiling_enforced(
        self, tmp_path: Path, tiny_artifact: Path
    ) -> None:
        dataset = _dataset_payload()
        manifest = _training_manifest(
            artifact_dir=tiny_artifact, dataset=dataset, max_steps=2
        )
        # Declare a memory ceiling far below the real RSS of a torch
        # process: begin must refuse (fail-closed), not silently proceed.
        manifest["resource_limits"] = {
            "max_gpu_hours": 1.0,
            "max_memory_gb": 0.0001,
            "max_steps": 2,
        }
        executor = build_executor(
            backend_kind=TORCH_PEFT, workdir=tmp_path / "state-mem"
        )
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=_manifest_sha(manifest),
            requested_by="operator@lightworld.local",
        )
        with pytest.raises(TrainingExecutionError, match="memory budget"):
            await executor.run(job.job_id)
