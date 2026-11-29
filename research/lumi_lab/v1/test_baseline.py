import tempfile
import unittest
from pathlib import Path
from baseline import verify_snapshot, sha256


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("config.json", "tokenizer_config.json", "model.safetensors"):
            (self.root / name).write_text("fake fixture")
        self.manifest = {"model_id": "HuggingFaceTB/SmolLM2-135M-Instruct",
                         "revision": "a" * 40, "license": "Apache-2.0",
                         "files": {p.name: sha256(p) for p in self.root.iterdir()}}

    def test_verified(self):
        self.assertEqual(len(verify_snapshot(self.root, self.manifest)), 64)

    def test_mutable_revision(self):
        self.manifest["revision"] = "main"
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_modified_weights(self):
        (self.root / "model.safetensors").write_text("changed")
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_unlisted_file(self):
        (self.root / "extra.json").write_text("{}")
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_missing_weights(self):
        (self.root / "model.safetensors").unlink()
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_pickle_denied_even_if_listed(self):
        p = self.root / "bad.bin"
        p.write_text("fixture")
        self.manifest["files"][p.name] = sha256(p)
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_symlink_denied(self):
        (self.root / "link").symlink_to(self.root / "config.json")
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)

    def test_unlisted_model(self):
        self.manifest["model_id"] = "other/model"
        with self.assertRaises(ValueError):
            verify_snapshot(self.root, self.manifest)
