"""Read-only, locked Lumi static release inventory and deployment gate."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import subprocess
from pathlib import Path

ROOTS = {"alpha": Path("/var/www/lumi-alpha"), "preview": Path("/var/www/lumi-preview")}
STATE = Path("/var/lib/lightworld/lumi-storage")
REPO = "christianagbotah/lightworld-ai"


def require(condition: bool, detail: str) -> None:
    if not condition:
        raise RuntimeError(detail)


def identity(value: str) -> bool:
    return re.fullmatch(r"[0-9a-f]{40}", value) is not None


def inspect_release_set(root: Path, current: str, previous: str | None) -> dict:
    require(root.is_dir() and root.resolve(strict=True) == root, "invalid root")
    releases = root / "releases"
    require(releases.is_dir() and releases.resolve(strict=True) == releases, "invalid releases root")
    require(identity(current) and (previous is None or identity(previous)), "invalid release ID")
    require(current != previous, "same current/previous ID")
    require((root / "current").is_symlink(), "missing current symlink")
    require((root / "current").resolve(strict=True) == releases / current, "current pointer mismatch")
    protected = {current, previous} - {None}
    for name in protected:
        p = releases / name
        require(p.is_dir() and not p.is_symlink(), "missing protected release")
        require((p / "source-commit.txt").read_text().strip() == name, "protected release identity mismatch")
    entries = sorted(releases.iterdir())
    candidates = []
    for p in entries:
        if p.name in protected:
            continue
        candidates.append({"release": p.name, "status": "HOLD", "reason": "Requires inactive-reference and durable-archive byte verification by operator"})
    return {"current": current, "previous": previous, "release_count": len(entries), "holds": candidates, "within_retention": not candidates}


def check_remote(kind: str, item: dict) -> dict:
    commit = item["commit"]
    sha = item["sha256"]
    require(identity(commit) and re.fullmatch(r"[0-9a-f]{64}", sha) is not None, "bad record")
    tag = f"lumi-{kind}-{commit[:12]}"
    ref = subprocess.check_output(["gh", "api", f"repos/{REPO}/git/ref/tags/{tag}", "--jq", ".object.sha"], text=True, timeout=30).strip()
    require(ref == commit, "tag identity mismatch")
    info = json.loads(subprocess.check_output(["gh", "release", "view", tag, "-R", REPO, "--json", "isDraft,assets"], text=True, timeout=30))
    require(not info["isDraft"], "draft release")
    require(any(a["name"] == f"lumi-{kind}.tar.gz" for a in info["assets"]), "missing archive")
    return {"tag": tag, "expected_sha256": sha, "release_present": True, "note": "Archive bytes were verified at initial publication; download and verify again before removal."}


def disk() -> dict:
    s = os.statvfs("/")
    used = (s.f_blocks - s.f_bfree) * s.f_frsize
    available = s.f_bavail * s.f_frsize
    p = math.ceil(used * 100 / (used + available))
    status = "critical" if p >= 90 else "mandatory-cleanup" if p >= 85 else "warning" if p >= 75 else "monitor" if p >= 65 else "healthy"
    return {"used_bytes": used, "available_bytes": available, "percent": p, "status": status}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--environment", choices=ROOTS, required=True)
    parser.add_argument("--check-remote", action="store_true")
    parser.add_argument("--gate", action="store_true", help="fail if release identity or two-slot retention is violated")
    args = parser.parse_args()
    require(os.geteuid() == 0, "root operator required")
    require(STATE.resolve(strict=True) == STATE and STATE.stat().st_uid == 0 and STATE.stat().st_mode & 0o077 == 0, "unsafe state")
    with Path("/run/lock/lumi-storage-deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = STATE / "releases.json"
        require(not p.is_symlink() and p.stat().st_uid == 0 and p.stat().st_mode & 0o077 == 0, "unsafe release record")
        data = json.loads(p.read_text())[args.environment]
        result = inspect_release_set(ROOTS[args.environment], data["current"], data["previous"])
        result["disk"] = disk()
        result["remote"] = []
        if args.check_remote:
            for commit in {data["current"], data["previous"]} - {None}:
                result["remote"].append(check_remote(args.environment, data["records"][commit]))
        result["automatic_deletion_authorized"] = False
        print(json.dumps(result, indent=2))
        if args.gate and not result["within_retention"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
