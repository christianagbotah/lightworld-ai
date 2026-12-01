"""Operator safety regressions; no real Docker daemon or database touched."""
from __future__ import annotations

import gzip
import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from recovery_manifest import NAMES, document_inventory, sha, verify  # noqa: E402

spec = importlib.util.spec_from_file_location("lumi_recovery_ops", SCRIPTS / "recovery_ops.py")
assert spec is not None and spec.loader is not None
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


def write_manifest(directory):
    (directory / "SHA256SUMS.txt").write_text(
        "".join(f"{sha(directory / name)}  {name}\n" for name in sorted(NAMES))
    )


def fixture(directory, bad_name=None, bad_type=None):
    with gzip.open(directory / "db.sql.gz", "wb") as f:
        f.write(b"-- synthetic dump\n")
    with tarfile.open(directory / "documents.tar.gz", "w:gz") as a:
        root = tarfile.TarInfo("documents")
        root.type = tarfile.DIRTYPE
        a.addfile(root)
        member = tarfile.TarInfo(bad_name or "documents/file.txt")
        if bad_type is not None:
            member.type = bad_type
            member.linkname = "/etc/passwd"
            a.addfile(member)
        else:
            member.size = 3
            a.addfile(member, io.BytesIO(b"abc"))
    (directory / "backup.json").write_text(json.dumps({
        "format": "lumi-recovery-v2", "writers_quiesced": True,
    }))
    write_manifest(directory)


class OperatorRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def test_manifest_verifies_exact_inventory(self):
        fixture(self.directory)
        info, inv = verify(self.directory)
        self.assertIs(info["writers_quiesced"], True)
        self.assertEqual(inv, {"documents/file.txt":
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"})

    def test_path_escape_refused(self):
        for bad_name in ("../evil", "/documents/a", "documents/../evil", "documents/a//b"):
            with self.subTest(bad_name=bad_name):
                fixture(self.directory, bad_name=bad_name)
                with self.assertRaisesRegex(ValueError, "unsafe"):
                    verify(self.directory)

    def test_symlink_archive_refused(self):
        fixture(self.directory, bad_type=tarfile.SYMTYPE)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            verify(self.directory)

    def test_checksum_mismatch_refused(self):
        fixture(self.directory)
        (self.directory / "db.sql.gz").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            verify(self.directory)

    def test_extra_manifest_entry_refused(self):
        fixture(self.directory)
        with (self.directory / "SHA256SUMS.txt").open("a") as f:
            f.write("0" * 64 + "  ../outside\n")
        with self.assertRaisesRegex(ValueError, "invalid"):
            verify(self.directory)

    def test_missing_quiescence_refused(self):
        fixture(self.directory)
        (self.directory / "backup.json").write_text(
            '{"format":"lumi-recovery-v2","writers_quiesced":false}'
        )
        write_manifest(self.directory)
        with self.assertRaisesRegex(ValueError, "quiescence"):
            verify(self.directory)

    def test_target_is_explicit_and_profile_bound(self):
        env = self.directory / "test.env"
        env.write_text("# fixture\n")
        cmd = ops.target("lightworld-beta", env, "beta")
        self.assertEqual(cmd[cmd.index("--project-name") + 1], "lightworld-beta")
        self.assertTrue(cmd[-1].endswith("docker-compose.beta.yml"))
        for project, profile in (("lightworld-beta", "staging"), ("unrelated", "staging")):
            with self.assertRaisesRegex(ValueError, "mismatch"):
                ops.target(project, env, profile)

    def test_restore_refuses_non_scratch_before_docker(self):
        for project in ("lightworld-staging", "lightworld-beta", "other"):
            args = SimpleNamespace(
                profile="staging", project=project, confirm_project=project,
                directory=self.directory, trusted_backup=True,
            )
            with patch.object(ops, "run") as run, patch.object(ops, "output") as output:
                with self.assertRaisesRegex(ValueError, "scratch"):
                    ops.restore(args, ["docker"])
                run.assert_not_called()
                output.assert_not_called()

    def test_restore_refuses_untrusted_provenance(self):
        project = "lightworld-restore-fixture"
        args = SimpleNamespace(
            profile="staging", project=project, confirm_project=project,
            directory=self.directory, trusted_backup=False,
        )
        with patch.object(ops, "run") as run:
            with self.assertRaisesRegex(ValueError, "provenance"):
                ops.restore(args, ["docker"])
            run.assert_not_called()

    def test_existing_scratch_project_refused(self):
        with patch.object(ops, "output", return_value="existing-volume"):
            with self.assertRaisesRegex(ValueError, "already exists"):
                ops.assert_fresh("lightworld-restore-fixture")

    def test_backup_refuses_active_api(self):
        dest = self.directory / "backup"
        args = SimpleNamespace(writers_quiesced=True, directory=dest)
        with patch.object(ops, "output", return_value="active-api"):
            with self.assertRaisesRegex(ValueError, "still running"):
                ops.backup(args, ["docker"])
        self.assertFalse(dest.exists())

    def test_inventory_is_content_sensitive(self):
        fixture(self.directory)
        inv = document_inventory(self.directory / "documents.tar.gz")
        self.assertEqual(len(inv), 1)

    def test_require_prebuilt_image(self):
        digest = "sha256:" + "a" * 64
        config = '{"services":{"api":{"image":"lumi-fixture-api"}}}'
        with patch.object(ops, "output", side_effect=[config, digest]) as out:
            self.assertEqual(ops.require_local_api_image(["docker"], "fixture"), digest)
            self.assertEqual(out.call_args.args[0][-1], "lumi-fixture-api")
        with patch.object(ops, "output", side_effect=[config, "not-a-digest"]):
            with self.assertRaisesRegex(ValueError, "prebuilt"):
                ops.require_local_api_image(["docker"], "fixture")

    def test_restore_refuses_different_image(self):
        project = "lightworld-restore-fixture"
        args = SimpleNamespace(
            profile="staging", project=project, confirm_project=project,
            directory=self.directory, trusted_backup=True,
        )
        with (
            patch.object(ops, "verify", return_value=({"api_image_id": "old"}, {})),
            patch.object(ops, "assert_fresh"),
            patch.object(ops, "require_local_api_image", return_value="new"),
            patch.object(ops, "run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "does not match"):
                ops.restore(args, ["docker"])
            run.assert_not_called()

    def test_manifest_absent_before_validation(self):
        fixture(self.directory)
        final = self.directory / "SHA256SUMS.txt"
        pending = self.directory / ".SHA256SUMS.pending"
        final.rename(pending)
        with self.assertRaises(ValueError):
            verify(self.directory)
        info, _ = verify(self.directory, manifest_name=pending.name)
        self.assertEqual(info["format"], "lumi-recovery-v2")


if __name__ == "__main__":
    unittest.main()
