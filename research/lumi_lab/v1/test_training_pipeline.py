import copy
import unittest
from data_prepare import prepare
from tokenizer_audit import audit
from training_plan import plan


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.rights = [{"source_id": "fixture", "reviewer": "synthetic unit test",
                        "license_reference": "original test fixture", "review_evidence": "unit test only",
                        "artifact_sha256": "a"*64, "status": "approved", "commercial_training": True,
                        "privacy_reviewed": True, "synthetic": True, "approved_uses": ["training"]}]
        self.rows = [{"id": str(i), "source_id": "fixture", "artifact_sha256": "a"*64,
                      "group_id": str(i), "language": "en", "split": split,
                      "instruction": f"fictional prompt {i}", "response": str(i)}
                     for i, split in enumerate(["train", "validation", "test"])]

    def test_deterministic_dataset(self):
        self.assertEqual(prepare(self.rows, self.rights), prepare(self.rows[::-1], self.rights))

    def test_missing_rights(self):
        with self.assertRaises(ValueError):
            prepare(self.rows, [])

    def test_noncommercial(self):
        self.rights[0]["commercial_training"] = False
        with self.assertRaises(ValueError):
            prepare(self.rows, self.rights)

    def test_real_data_denied(self):
        self.rights[0]["synthetic"] = False
        with self.assertRaises(ValueError):
            prepare(self.rows, self.rights)

    def test_wrong_hash(self):
        self.rows[0]["artifact_sha256"] = "b"*64
        with self.assertRaises(ValueError):
            prepare(self.rows, self.rights)

    def test_group_leakage(self):
        self.rows[1]["group_id"] = self.rows[0]["group_id"]
        with self.assertRaises(ValueError):
            prepare(self.rows, self.rights)

    def test_normalized_prompt_leakage(self):
        self.rows[2]["instruction"] = "  FICTIONAL  PROMPT 0 "
        with self.assertRaises(ValueError):
            prepare(self.rows, self.rights)

    def test_missing_split(self):
        with self.assertRaises(ValueError):
            prepare(self.rows[:2], self.rights)

    def test_tokenizer_fake(self):
        stats = audit([{"id": "a", "text": "ɛ ɔ", "language": "tw"}],
                      lambda s: list(map(ord, s)), lambda ids: "".join(map(chr, ids)))
        self.assertEqual(stats["tw"]["tokens"], 3)
        self.assertEqual(stats["tw"]["exact_roundtrips"], 1)
        self.assertEqual(stats["tw"]["tokens_per_word"], 1.5)

    def test_tokenizer_unknown(self):
        stats = audit([{"id": "b", "text": "x", "language": "en"}],
                      lambda s: [0], lambda ids: "?", 0)
        self.assertEqual(stats["en"]["unknown_tokens"], 1)
        self.assertEqual(stats["en"]["exact_roundtrips"], 0)

    def make_plan_inputs(self):
        model = {"model_id": "Qwen/Qwen3-4B", "revision": "a"*40,
                 "license": "Apache-2.0", "snapshot_manifest_sha256": "b"*64}
        baseline = {"model": model["model_id"], "revision": model["revision"],
                    "snapshot_manifest_sha256": model["snapshot_manifest_sha256"],
                    "benchmark_sha256": "c"*64}
        config = {"method": "qlora", "rank": 16, "max_steps": 100, "max_length": 512,
                  "micro_batch": 1, "gradient_accumulation": 8, "seed": 42,
                  "learning_rate": 0.0001, "paid_compute_authorized": False}
        return model, prepare(self.rows, self.rights), baseline, config

    def test_plan(self):
        args = self.make_plan_inputs()
        result = plan(*args)
        self.assertEqual(result, plan(*copy.deepcopy(args)))
        self.assertFalse(result["training_authorized"])
        self.assertEqual(result["nominal_base_weight_bytes"], 2_000_000_000)

    def test_mismatched_baseline(self):
        args = self.make_plan_inputs()
        args[2]["snapshot_manifest_sha256"] = "f"*64
        with self.assertRaises(ValueError):
            plan(*args)

    def test_bad_config(self):
        args = self.make_plan_inputs()
        args[3]["max_steps"] = 1001
        with self.assertRaises(ValueError):
            plan(*args)

    def test_paid_compute_rejected(self):
        args = self.make_plan_inputs()
        args[3]["paid_compute_authorized"] = True
        with self.assertRaises(ValueError):
            plan(*args)
