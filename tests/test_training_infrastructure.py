"""P1-C training infrastructure tests.

Everything here is configuration/computation only. The tests also assert the
honesty invariants: no training has occurred, model cards say so explicitly,
and memory numbers are labelled estimates.
"""
from __future__ import annotations

import json

import pytest

from lightworld_ai.research.training.adapters import (
    LoRAConfig,
    QLoRAConfig,
    adapter_parameter_estimate,
)
from lightworld_ai.research.training.checkpoints import (
    CheckpointManifest,
    CheckpointPolicy,
    checkpoint_sha256,
    verify_checkpoint,
)
from lightworld_ai.research.training.compare import compare_runs
from lightworld_ai.research.training.memory import (
    activation_estimate,
    estimate_full_finetune,
    estimate_lora,
    estimate_qlora,
)
from lightworld_ai.research.training.model_card import ModelCard
from lightworld_ai.research.training.plans import Hyperparameters, TrainingPlan
from lightworld_ai.research.training.quantization import (
    ExportManifest,
    QuantizationConfig,
)
from lightworld_ai.research.training.tokenization import (
    TokenizerConfig,
    script_coverage,
)

ARTIFACT = "ab" * 32


class TestAdapterConfigs:
    def test_lora_defaults_and_scaling(self) -> None:
        lora = LoRAConfig()
        assert lora.effective_scale == 32.0 / 16
        rslora = LoRAConfig(rank=16, alpha=32.0, use_rslora_scaling=True)
        assert rslora.effective_scale == pytest.approx(32.0 / 4.0)

    def test_lora_validation_fail_closed(self) -> None:
        with pytest.raises(ValueError, match="rank"):
            LoRAConfig(rank=0)
        with pytest.raises(ValueError, match="alpha"):
            LoRAConfig(alpha=0)
        with pytest.raises(ValueError, match="dropout"):
            LoRAConfig(dropout=1.5)
        with pytest.raises(ValueError, match="bias"):
            LoRAConfig(bias="sometimes")

    def test_qlora_validation_fail_closed(self) -> None:
        with pytest.raises(ValueError, match="bits"):
            QLoRAConfig(lora=LoRAConfig(), quantization_bits=3)
        with pytest.raises(ValueError, match="int8"):
            QLoRAConfig(
                lora=LoRAConfig(),
                quantization_bits=8,
                quantization_type="nf4",
            )
        with pytest.raises(ValueError, match="compute dtype"):
            QLoRAConfig(lora=LoRAConfig(), compute_dtype="int4")

    def test_adapter_parameter_estimate_realistic(self) -> None:
        # rank 16 over a quarter of an 8B model ~ 31M trainable params,
        # the practical magnitude of QLoRA on 7-8B models (~40M all-linear)
        estimate = adapter_parameter_estimate(LoRAConfig(rank=16), base_model_parameters=8e9)
        assert 25e6 < estimate < 45e6


class TestMemoryEstimation:
    def test_full_finetune_8b_exceeds_consumer_gpus(self) -> None:
        estimate = estimate_full_finetune(parameters=8e9, optimizer="adamw-fp32")
        # 8B * (2 weights + 8 optimizer + 2 grads) bytes ~= 96 GiB + overhead
        assert estimate.total_gib > 80

    def test_lora_beats_full_finetune(self) -> None:
        full = estimate_full_finetune(parameters=8e9, optimizer="adamw-fp32")
        lora = estimate_lora(
            base_parameters=8e9,
            adapter_parameters=62.5e6,
        )
        assert lora.total_bytes < full.total_bytes / 2

    def test_qlora_beats_lora(self) -> None:
        lora = estimate_lora(base_parameters=8e9, adapter_parameters=62.5e6)
        qlora = estimate_qlora(base_parameters=8e9, adapter_parameters=62.5e6)
        assert qlora.weights < lora.weights / 3  # 4-bit vs bf16

    def test_activation_checkpointing_reduces_estimate(self) -> None:
        base = dict(sequence_length=2048, hidden_size=4096, layer_count=32, batch_size=4)
        without = activation_estimate(gradient_checkpointing=False, **base)
        with_cp = activation_estimate(gradient_checkpointing=True, **base)
        assert with_cp < without

    def test_breakdown_sums(self) -> None:
        estimate = estimate_qlora(base_parameters=8e9, adapter_parameters=62.5e6)
        as_dict = estimate.as_dict()
        assert as_dict["total_bytes"] == pytest.approx(
            as_dict["weights"]
            + as_dict["optimizer_states"]
            + as_dict["gradients"]
            + as_dict["activations"]
            + as_dict["platform_overhead"]
        )

    def test_invalid_inputs_rejected(self) -> None:
        with pytest.raises(ValueError):
            estimate_full_finetune(parameters=8e9, weight_dtype="int3")
        with pytest.raises(ValueError):
            estimate_qlora(base_parameters=8e9, adapter_parameters=1, quantization_bits=5)


class TestTrainingPlans:
    def _plan(self) -> TrainingPlan:
        from lightworld_ai.research.training.tokenization import TokenizerConfig

        return TrainingPlan(
            plan_id="plan-test-001",
            base_model_id="open-8b",
            base_model_artifact_sha256=ARTIFACT,
            base_model_parameters=8e9,
            base_model_license="apache-2.0",
            dataset_id="ds-1",
            dataset_version="v1",
            dataset_artifact_sha256=ARTIFACT,
            adapter=QLoRAConfig(lora=LoRAConfig(rank=16)),
            hyperparameters=Hyperparameters(),
            tokenizer=TokenizerConfig(
                tokenizer_id="bpe", vocab_size=32000, max_sequence_length=4096
            ),
        )

    def test_manifest_hash_is_deterministic(self) -> None:
        assert self._plan().manifest_hash() == self._plan().manifest_hash()
        other = self._plan()
        object.__setattr__(other, "hyperparameters", Hyperparameters(epochs=5))
        assert other.manifest_hash() != self._plan().manifest_hash()

    def test_plan_json_roundtrip(self) -> None:
        plan = self._plan()
        parsed = TrainingPlan.from_dict(json.loads(plan.to_json()))
        assert parsed.manifest_hash() == plan.manifest_hash()
        assert parsed.is_qlora is True
        assert parsed.hyperparameters.effective_batch_size == 32

    def test_plan_validation_fail_closed(self) -> None:
        with pytest.raises(ValueError, match="artifact hash"):
            self._plan().__class__(
                plan_id="x",
                base_model_id="m",
                base_model_artifact_sha256="short",
                base_model_parameters=8e9,
                base_model_license="",
                dataset_id="d",
                dataset_version="v1",
                dataset_artifact_sha256=ARTIFACT,
                adapter=LoRAConfig(),
                hyperparameters=Hyperparameters(),
                tokenizer=TokenizerConfig(
                    tokenizer_id="bpe", vocab_size=32000, max_sequence_length=128
                ),
            )

    def test_hyperparameter_validation(self) -> None:
        with pytest.raises(ValueError, match="epochs"):
            Hyperparameters(epochs=0)
        with pytest.raises(ValueError, match="learning rate"):
            Hyperparameters(learning_rate=5.0)

    def test_memory_estimate_labelled(self) -> None:
        estimate = self._plan().memory_estimate()
        as_dict = estimate.as_dict()
        assert as_dict["total_gib"] > 0
        assert self._plan().is_qlora is True


class TestCheckpoints:
    def test_checkpoint_hash_and_verification(self) -> None:
        artifact = b"checkpoint-bytes-001"
        manifest = CheckpointManifest(
            step=100,
            metrics={"eval/loss": 1.25},
            artifact_sha256=checkpoint_sha256(artifact),
            created_at="2026-11-29T00:00:00+00:00",
        )
        assert verify_checkpoint(manifest, artifact) is True
        assert verify_checkpoint(manifest, b"tampered") is False

    def test_manifest_requires_64_char_hash(self) -> None:
        with pytest.raises(ValueError, match="64-char"):
            CheckpointManifest(step=1, metrics={}, artifact_sha256="abc", created_at="")

    def test_retention_policy_keeps_best_and_last(self) -> None:
        policy = CheckpointPolicy(keep_last=1, keep_best=1, best_metric="eval/loss")
        def cp(step: int, loss: float) -> CheckpointManifest:
            return CheckpointManifest(
                step=step, metrics={"eval/loss": loss},
                artifact_sha256=ARTIFACT, created_at="",
            )

        checkpoints = [cp(10, 1.0), cp(20, 0.9), cp(30, 0.95)]
        selected = policy.select(checkpoints)
        steps = [c.step for c in selected]
        assert steps == [20, 30]  # best (0.9) + last (30)

    def test_policy_direction_max(self) -> None:
        policy = CheckpointPolicy(keep_last=0, keep_best=1, best_metric="accuracy",
                                  best_direction="max")
        checkpoints = [
            CheckpointManifest(
                step=1, metrics={"accuracy": 0.5},
                artifact_sha256=ARTIFACT, created_at="",
            ),
            CheckpointManifest(
                step=2, metrics={"accuracy": 0.9},
                artifact_sha256=ARTIFACT, created_at="",
            ),
        ]
        assert [c.step for c in policy.select(checkpoints)] == [2]


class TestModelCards:
    def test_card_states_no_training_explicitly(self) -> None:
        card = ModelCard(
            model_id="m1",
            model_name="Candidate",
            weights_source="open-weights-upstream",
            license_reference="apache-2.0",
            base_model=None,
            version="1",
            artifact_sha256=ARTIFACT,
        )
        rendered = card.render_markdown()
        assert "Training executed: NO" in rendered
        assert "no training has been performed" in rendered

    def test_card_with_training_evidence_flips_line(self) -> None:
        card = ModelCard(
            model_id="m2",
            model_name="Trained",
            weights_source="lightworld-adapter",
            license_reference="apache-2.0",
            base_model="open-8b",
            version="1",
            artifact_sha256=ARTIFACT,
            training_executed=True,
            evaluation_run_ids=["eval-1"],
        )
        rendered = card.render_markdown()
        assert "Training executed: YES" in rendered

    def test_card_from_registry_row_is_honest(self) -> None:
        class Row:  # minimal stand-in for ModelRecordModel
            model_id = "reg-1"
            name = "Registered"
            weights_source = "open-weights-upstream"
            license_reference = "apache-2.0"
            base_model = None
            version = "1"
            artifact_sha256 = ARTIFACT

        from lightworld_ai.research.training.model_card import card_from_registry_row

        rendered = card_from_registry_row(Row()).render_markdown()
        assert "Training executed: NO" in rendered


class TestQuantization:
    def test_config_and_size_estimate(self) -> None:
        config = QuantizationConfig(format="int4-gguf-q4_k_m")
        assert config.estimated_weights_gib(8e9) == pytest.approx(3.73, abs=0.01)
        int8 = QuantizationConfig(format="int8-dynamic")
        assert int8.estimated_weights_gib(8e9) == pytest.approx(7.45, abs=0.01)

    def test_invalid_format_rejected(self) -> None:
        with pytest.raises(ValueError, match="unsupported quantization format"):
            QuantizationConfig(format="int3-turbo")

    def test_awq_requires_calibration(self) -> None:
        with pytest.raises(ValueError, match="calibration dataset"):
            QuantizationConfig(format="awq-int4")

    def test_export_manifest_hash_traceable(self) -> None:
        manifest = ExportManifest(
            base_model_id="m1",
            base_model_artifact_sha256=ARTIFACT,
            quantization=QuantizationConfig(),
            created_at="2026-11-29",
        )
        assert manifest.manifest_hash() == ExportManifest(
            base_model_id="m1",
            base_model_artifact_sha256=ARTIFACT,
            quantization=QuantizationConfig(),
            created_at="ignored",
        ).manifest_hash()


class TestTokenization:
    def test_tokenizer_config_validation(self) -> None:
        with pytest.raises(ValueError, match="vocab_size"):
            TokenizerConfig(tokenizer_id="t", vocab_size=16, max_sequence_length=512)
        with pytest.raises(ValueError, match="special tokens"):
            TokenizerConfig(
                tokenizer_id="t",
                vocab_size=1000,
                max_sequence_length=512,
                special_tokens=("<s>", "<s>"),
            )

    def test_script_coverage_stats(self) -> None:
        coverage = script_coverage("Hello wɔ mma afe. أيها")
        assert 0.0 <= coverage["latin"] <= 1.0
        total = coverage["latin"] + coverage["arabic"] + coverage["other"]
        assert total == pytest.approx(1.0)

    def test_config_hash_deterministic(self) -> None:
        a = TokenizerConfig(tokenizer_id="t", vocab_size=1000, max_sequence_length=512)
        b = TokenizerConfig(tokenizer_id="t", vocab_size=1000, max_sequence_length=512)
        assert a.config_hash() == b.config_hash()


class TestRunComparison:
    def test_comparison_of_bound_runs(self) -> None:
        class Run:
            def __init__(self, run_id: str, metrics: dict, benchmark: str = "lumibench-gh",
                         version: str = "0.1.0", dataset_sha: str = ARTIFACT) -> None:
                self.eval_run_id = run_id
                self.metrics = metrics
                self.benchmark = benchmark
                self.benchmark_version = version
                self.dataset_sha256 = dataset_sha

        left = Run("eval-1", {"grounded_accuracy": 0.8, "determinism": 1.0})
        right = Run("eval-2", {"grounded_accuracy": 0.9, "determinism": 1.0})
        comparison = compare_runs(left, right)
        assert comparison.metrics_delta["grounded_accuracy"] == pytest.approx(0.1)
        assert comparison.dataset_hashes_match is True
        assert comparison.benchmark_versions_match is True

    def test_refuses_cross_benchmark_comparison(self) -> None:
        class Run:
            def __init__(self, benchmark: str) -> None:
                self.eval_run_id = "x"
                self.metrics = {}
                self.benchmark = benchmark
                self.benchmark_version = "1"
                self.dataset_sha256 = ARTIFACT

        with pytest.raises(ValueError, match="different benchmarks"):
            compare_runs(Run("lumibench-gh"), Run("ghana-synthetic-v1"))


class TestPlanCLI:
    def test_demo_plan_outputs_honest_summary(self, capsys) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.training.plan_cli import main

        exit_code = main(["--demo"])
        assert exit_code == 0
        out = capsys.readouterr().out
        assert '"executed": false' in out
        assert "no training was performed" in out
        assert "Training executed: NO" in out
        assert "manifest_sha256" in out
        assert "memory_estimate_gib" in out
