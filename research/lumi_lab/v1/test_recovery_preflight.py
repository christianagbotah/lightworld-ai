"""Disposable Git fixture tests: no real recovery bundle or credentials."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / "recovery_v1" / "preflight.py"
SPEC = importlib.util.spec_from_file_location("lumi_recovery_preflight", MODULE)
preflight = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preflight)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.g("init", "--quiet", "-b", "main")
        self.base = self.commit("base")
        self.g("branch", "feat/d011-operational-runtime-corrections")
        self.commit("canonical update")
        self.g("checkout", "--quiet", "feat/d011-operational-runtime-corrections")
        # Deliberately generate a fake credential matching a scanner rule;
        # delete it in a later commit to test historical-object coverage.
        (self.repo / "temporary.txt").write_text("ghp_" + "X" * 36)
        self.commit("first recovered change")
        (self.repo / "temporary.txt").unlink()
        for i in range(6):
            self.commit(f"recovery {i}")
        self.g("checkout", "--quiet", "-b", "feat/d011-llamacpp-integration")
        (self.repo / "runtime.txt").write_text("synthetic runtime fixture")
        self.commit("integration")
        self.g("checkout", "--quiet", "-b", "feat/d012-intelligence-improvement")
        self.g("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "merge", "--no-edit", "main")
        self.pins = {ref: self.g("rev-parse", ref).decode().strip()
                     for ref in preflight.PINS}
        self.bundle = self.root / "fixture.bundle"
        self.sums = self.root / "SHA256SUMS.txt"
        self.g("bundle", "create", str(self.bundle), *self.pins)
        self.sums.write_text(preflight.digest(self.bundle) + "  fixture.bundle\n")

    def g(self, *args):
        return preflight.git(self.repo, *args)

    def commit(self, msg):
        (self.repo / "revision.txt").write_text(msg)
        # Avoid a merge conflict in this synthetic fixture: each branch
        # writes a separate tracked file after the common base.
        current = self.g("branch", "--show-current").decode().strip()
        if current != "main":
            (self.repo / "revision.txt").write_text("base")
            (self.repo / "recovery.txt").write_text(msg)
        self.g("add", "-A")
        self.g("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "commit", "--quiet", "-m", msg)
        return self.g("rev-parse", "HEAD").decode().strip()

    def audit(self, **kwargs):
        return preflight.review(self.bundle, self.sums,
                                pins=kwargs.pop("pins", self.pins),
                                base=kwargs.pop("base", self.base),
                                required_paths=kwargs.pop("required_paths", ("runtime.txt",)))

    def test_complete_history_detects_deleted_credential(self):
        report = self.audit()
        self.assertTrue(report["ancestry_verified"])
        self.assertEqual(report["refs"], self.pins)
        self.assertEqual(report["status"], "manual_review_required")
        self.assertFalse(report["push_authorized"])
        self.assertTrue(any(f["rule"] == "github_token"
                            for f in report["audit"]["findings"]))
        self.assertNotIn("ghp_", str(report))

    def test_wrong_checksum_refused(self):
        self.sums.write_text("0" * 64 + "  fixture.bundle\n")
        with self.assertRaisesRegex(preflight.Refusal, "digest mismatch"):
            self.audit()

    def test_duplicate_checksum_refused(self):
        self.sums.write_text(self.sums.read_text() * 2)
        with self.assertRaisesRegex(preflight.Refusal, "exactly one"):
            self.audit()

    def test_wrong_ref_refused(self):
        pins = dict(self.pins)
        pins[preflight.D012] = "0" * 40
        with self.assertRaisesRegex(preflight.Refusal, "reported commit"):
            self.audit(pins=pins)

    def test_missing_evidence_refused(self):
        with self.assertRaisesRegex(preflight.Refusal, "Git operation refused"):
            self.audit(required_paths=("not-present.txt",))

    def test_wrong_base_refused(self):
        with self.assertRaisesRegex(preflight.Refusal, "base mismatch"):
            self.audit(base=self.pins[preflight.MAIN])


if __name__ == "__main__":
    unittest.main()
