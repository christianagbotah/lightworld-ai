"""Offline, non-publishing Git bundle review gate for the Lumi recovery package.

The operator supplies the bundle and its checksum manifest. No checkout,
execution of recovered code, remote connection, or push is performed.
A clean heuristic scan is not a security certification.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

MAIN = "refs/heads/main"
RECOVERY = "refs/heads/feat/d011-operational-runtime-corrections"
INTEGRATION = "refs/heads/feat/d011-llamacpp-integration"
D012 = "refs/heads/feat/d012-intelligence-improvement"
PINS = {
    MAIN: "2f4fd5d28c1146db46f8d6c059ae4eeaf9733477",
    RECOVERY: "4b15d2e",
    INTEGRATION: "e1ca4f2",
    D012: "a80fcb6",
}
BASE = "68d0dacda78bcd413a96c14dd8460272bafefae0"
REQUIRED_PATHS = (
    "src/lightworld_ai/serving/llamacpp.py",
    "src/lightworld_ai/routing/math_planning.py",
    "docs/research/evidence/HELDOUT-RUN-002/run-record.json",
    "docs/research/evidence/LLAMACPP-PERF-001/measurements.json",
    "deploy/staging_journey/20261201T014402Z/journey.json",
)
MAX_BUNDLE = 256 * 1024 * 1024
MAX_BLOB = 8 * 1024 * 1024
MAX_OBJECTS = 20000
MAX_SCAN_BYTES = 128 * 1024 * 1024

RULES = {
    "private_key": re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    "github_token": re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})"),
    "hf_token": re.compile(rb"\bhf_[A-Za-z0-9]{30,}\b"),
    "aws_access_id": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "google_api_key": re.compile(rb"\bAIza[A-Za-z0-9_-]{35}\b"),
    "credential_url": re.compile(rb"(?i)https?://[^\s/@:]{1,128}:[^\s/@]{8,128}@"),
}
SENSITIVE_PATH = re.compile(
    rb"(?i)(?:^|/)(?:\.env(?:\.[^/]+)?|.*(?:private|confidential|sealed)[_-]"
    rb"(?:answers?|questions?|dataset|suite|corpus).*|.*\.(?:pem|key|p12|pfx|gguf|safetensors))$"
)


class Refusal(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Refusal(reason)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_checksum(bundle, sums):
    require(bundle.is_file() and not bundle.is_symlink(), "bundle must be a regular file")
    require(sums.is_file() and not sums.is_symlink(), "checksum manifest must be a regular file")
    require(0 < bundle.stat().st_size <= MAX_BUNDLE, "bundle size outside review budget")
    require(sums.stat().st_size <= 65536, "checksum manifest exceeds review budget")
    matches = []
    for line in sums.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](?:\./)?([^/\\]+)", line)
        if match and match.group(2) == bundle.name:
            matches.append(match.group(1).lower())
    require(len(matches) == 1, "exactly one bundle checksum entry required")
    actual = digest(bundle)
    require(actual == matches[0], "bundle digest mismatch")
    return actual


def git(repo, *args, allow_failure=False, timeout=90):
    # Do not inherit Git configuration, credential helpers, SSH agents, or
    # repository overrides from the operator's environment.
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(repo.parent),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "LC_ALL": "C",
    }
    try:
        p = subprocess.run(
            ["git", "-c", "core.hooksPath=" + os.devnull, "-C", str(repo), *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal("Git operation unavailable or timed out") from exc
    if allow_failure:
        return p.returncode
    require(p.returncode == 0, "Git operation refused: " + args[0])
    return p.stdout


def list_refs(repo, bundle, pins):
    heads = {}
    for line in git(repo, "bundle", "list-heads", str(bundle)).splitlines():
        parts = line.split()
        require(len(parts) == 2, "invalid bundle ref record")
        oid, ref = (p.decode("ascii") for p in parts)
        require(re.fullmatch(r"[0-9a-f]{40}", oid) is not None, "invalid object ID")
        require(ref in pins and ref not in heads, "unexpected or duplicate bundle ref")
        require(oid.startswith(pins[ref]), "bundle ref does not match reported commit")
        heads[ref] = oid
    require(set(heads) == set(pins), "missing expected bundle refs")
    return heads


def ancestor(repo, first, second):
    return git(repo, "merge-base", "--is-ancestor", first, second, allow_failure=True) == 0


def scan_objects(repo, main, tip):
    # All objects reachable from the outstanding history, including blobs
    # removed by a later commit, rather than merely the final checkout.
    objects = git(repo, "rev-list", "--objects", "--no-object-names", tip, "^" + main).splitlines()
    require(len(objects) <= MAX_OBJECTS, "object count exceeds review budget")
    findings = []
    scanned = 0
    scanned_bytes = 0
    for raw in objects:
        oid = raw.decode("ascii")
        require(re.fullmatch(r"[0-9a-f]{40}", oid) is not None, "invalid object ID")
        kind = git(repo, "cat-file", "-t", oid).strip()
        if kind not in (b"blob", b"commit", b"tag"):
            continue
        size = int(git(repo, "cat-file", "-s", oid))
        if size > MAX_BLOB:
            findings.append({"object": oid, "rule": "oversize_object_manual_review"})
            continue
        scanned_bytes += size
        require(scanned_bytes <= MAX_SCAN_BYTES, "content scan budget exceeded")
        content = git(repo, "cat-file", kind.decode(), oid)
        scanned += 1
        for rule, pattern in RULES.items():
            if pattern.search(content):
                findings.append({"object": oid, "rule": rule})
        if kind == b"blob" and b"\x00" in content:
            findings.append({"object": oid, "rule": "binary_blob_manual_review"})
    commits = git(repo, "rev-list", tip, "^" + main).splitlines()
    require(len(commits) <= 1000, "commit count exceeds review budget")
    for commit in commits:
        oid = commit.decode("ascii")
        # Check paths in every new commit's changes, including merge parents.
        paths = git(repo, "diff-tree", "--root", "-m", "-r", "--no-commit-id",
                    "--name-only", "-z", oid).split(b"\x00")
        for path in set(paths):
            if SENSITIVE_PATH.search(path):
                findings.append({
                    "object": oid, "rule": "sensitive_path_manual_review",
                    "path_sha256": hashlib.sha256(path).hexdigest(),
                })
    return {"scanned_objects": scanned, "scanned_bytes": scanned_bytes,
            "findings": findings}


def review(bundle, sums, pins=PINS, base=BASE, required_paths=REQUIRED_PATHS):
    bundle = Path(bundle).absolute()
    sums = Path(sums).absolute()
    checksum = verify_checksum(bundle, sums)
    with tempfile.TemporaryDirectory(prefix="lumi-bundle-review-") as tmp:
        repo = Path(tmp) / "objects.git"
        repo.mkdir()
        git(repo, "init", "--bare", "--quiet")
        heads = list_refs(repo, bundle, pins)
        # Verification against a fresh empty object store refuses thin bundles
        # with prerequisites not supplied in the package.
        git(repo, "bundle", "verify", str(bundle))
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", str(bundle),
            *(ref + ":" + ref for ref in heads), timeout=180)
        git(repo, "fsck", "--full", "--strict", "--no-reflogs", timeout=180)
        for ref, oid in heads.items():
            require(git(repo, "rev-parse", ref).decode().strip() == oid, "imported ref mismatch")
        require(ancestor(repo, base, heads[RECOVERY]), "recovery base mismatch")
        require(ancestor(repo, base, heads[MAIN]), "main base mismatch")
        require(ancestor(repo, heads[RECOVERY], heads[INTEGRATION]), "recovery history dropped")
        require(ancestor(repo, heads[INTEGRATION], heads[D012]), "runtime integration dropped")
        require(ancestor(repo, heads[MAIN], heads[D012]), "canonical history dropped")
        require(int(git(repo, "rev-list", "--count", base + ".." + heads[RECOVERY])) == 7,
                "recovery commit count mismatch")
        require(int(git(repo, "rev-list", "--count",
                        heads[RECOVERY] + ".." + heads[INTEGRATION])) == 1,
                "integration commit count mismatch")
        for path in required_paths:
            require(git(repo, "cat-file", "-t", heads[D012] + ":" + path).strip() == b"blob",
                    "required evidence is not a blob")
        audit = scan_objects(repo, heads[MAIN], heads[D012])
        require(digest(bundle) == checksum, "bundle changed during review")
        return {
            "bundle_sha256": checksum, "refs": heads,
            "ancestry_verified": True, "required_paths_verified": len(required_paths),
            "audit": audit,
            "status": "manual_review_required" if audit["findings"] else "preflight_passed",
            "push_authorized": False,
            "limitations": [
                "Checksum detects corruption, not publisher authenticity.",
                "Three reported branch pins are abbreviated commit IDs.",
                "Heuristic patterns can miss secrets and confidential content.",
                "Manual source/evidence review and hosted CI are still required.",
            ],
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    parser.add_argument("sha256sums", type=Path)
    args = parser.parse_args()
    try:
        result = review(args.bundle, args.sha256sums)
    except (Refusal, OSError, UnicodeError, ValueError) as exc:
        # Never print untrusted Git output or content.
        print(json.dumps({"status": "refused", "reason": str(exc) if isinstance(exc, Refusal)
                          else "invalid or unreadable input", "push_authorized": False}))
        return 1
    print(json.dumps(result, indent=2))
    return 2 if result["audit"]["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
