"""Pure release identity tests: no Docker daemon or deployment operations."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release_ops as ops  # noqa: E402
from release_manifest import (  # noqa: E402
    create,
    read,
    retention_plan,
    switch_plan,
    validate,
    write_new,
)


def release(api="a", web="b", schema="0021_d011_beta_access", config="e"):
    return create("1" * 40, "sha256:" + api * 64, "sha256:" + web * 64,
                  schema, config * 64)


class ReleaseTests(unittest.TestCase):
    def test_record_identity_is_deterministic(self):
        self.assertEqual(release(), release())
        self.assertNotEqual(release()["release_id"], release(api="c")["release_id"])

    def test_mutated_record_refused(self):
        record = release()
        record["api_image"] = "sha256:" + "f" * 64
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            validate(record)

    def test_mutable_tag_refused(self):
        with self.assertRaisesRegex(ValueError, "exact local"):
            create("1" * 40, "api:latest", "sha256:" + "b" * 64,
                   "0021", "e" * 64)

    def test_unknown_record_fields_refused(self):
        with self.assertRaisesRegex(ValueError, "fields"):
            validate({**release(), "approved": True})

    def test_api_web_identity_must_differ(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            release(api="a", web="a")

    def test_record_is_exclusively_created(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "release.json"
            write_new(path, release())
            self.assertEqual(read(path), release())
            with self.assertRaises(FileExistsError):
                write_new(path, release(api="c"))

    def test_same_schema_switch_plan_is_not_authorization(self):
        a, b = release(), release(api="c", web="d")
        plan = switch_plan(a, b, a["schema"], a["config_sha256"])
        self.assertEqual(plan["services"], {"api": b["api_image"], "web": b["web_image"]})
        self.assertFalse(plan["deployment_authorized"])

    def test_schema_mismatch_refused(self):
        a, b = release(), release(api="c", web="d", schema="0022")
        with self.assertRaisesRegex(ValueError, "schema mismatch"):
            switch_plan(a, b, a["schema"], a["config_sha256"])

    def test_config_mismatch_refused(self):
        a, b = release(), release(api="c", web="d", config="f")
        with self.assertRaisesRegex(ValueError, "configuration"):
            switch_plan(a, b, a["schema"], a["config_sha256"])

    def test_same_target_refused(self):
        a = release()
        with self.assertRaisesRegex(ValueError, "already active"):
            switch_plan(a, a, a["schema"], a["config_sha256"])

    def test_two_release_plan_protects_shared_and_stopped_references(self):
        a = release()
        b = release(api="c", web="d")
        c = release(api="e", web="f")
        d = release(api="a", web="0")
        e = release(api="2", web="3")
        plan = retention_plan([a, b, c, d, e], a["release_id"], b["release_id"],
                              {c["web_image"]})
        self.assertEqual(set(plan["retain"]), {a["release_id"], b["release_id"]})
        self.assertEqual(plan["manual_review_candidates"], [e["release_id"]])
        self.assertEqual(set(plan["blocked_shared_or_referenced"]),
                         {c["release_id"], d["release_id"]})
        self.assertFalse(plan["delete_authorized"])

    def test_rollback_release_must_be_explicit(self):
        a, b = release(), release(api="c")
        with self.assertRaisesRegex(ValueError, "rollback release"):
            retention_plan([a, b], a["release_id"], None, set())

    def test_duplicate_record_refused(self):
        a = release()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            retention_plan([a, a], a["release_id"], None, set())

    def test_missing_active_or_rollback_refused(self):
        a = release()
        with self.assertRaisesRegex(ValueError, "not verified"):
            retention_plan([a], a["release_id"], "missing", set())

    def test_image_revision_label_refused(self):
        raw = [{"Id": "sha256:" + "a" * 64, "Config": {"Labels": {
            "org.opencontainers.image.revision": "2" * 40}}}]
        with patch.object(ops, "output", return_value=json.dumps(raw)):
            with self.assertRaisesRegex(ValueError, "revision label"):
                ops.inspect_image("local-api", "1" * 40)

    def test_overlay_contains_exact_ids_and_no_build(self):
        a = release()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "release.yml"
            with patch.object(ops, "inspect_pair"):
                ops.render(a, path)
            data = path.read_text()
            self.assertIn(a["api_image"], data)
            self.assertIn(a["web_image"], data)
            self.assertEqual(data.count("build: !reset null"), 2)
            self.assertEqual(data.count("pull_policy: never"), 2)

    def test_reference_scan_includes_all_containers(self):
        cid = "1" * 64
        image = "sha256:" + "a" * 64
        with patch.object(ops, "output", side_effect=[cid, json.dumps([{"Image": image}])]) as out:
            self.assertEqual(ops.referenced_images(), {image})
            self.assertEqual(out.call_args_list[0].args[0], ["docker", "ps", "-aq", "--no-trunc"])

    def test_incomplete_reference_scan_refused(self):
        with patch.object(ops, "output", side_effect=["1" * 64, "[]"]):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                ops.referenced_images()


if __name__ == "__main__":
    unittest.main()
