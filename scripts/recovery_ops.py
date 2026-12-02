"""Explicit Compose project backup and non-destructive scratch restore.

Operator invocation only. Restore never drops a database or overwrites an
existing project; production/rollback restoration needs a separate review.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from recovery_manifest import NAMES, document_inventory, sha, verify

ROOT = Path(__file__).resolve().parents[1]


def target(project: str, env_file: Path, profile: str) -> list[str]:
    if profile == "beta":
        allowed = project == "lightworld-beta"
    else:
        allowed = project == "lightworld-staging" or bool(
            re.fullmatch(r"lightworld-restore-[a-z0-9][a-z0-9-]{0,40}", project)
        )
    if not allowed:
        raise ValueError("explicit project/profile mismatch")
    if env_file.is_symlink() or not env_file.is_file():
        raise ValueError("explicit regular environment file required")
    cmd = [
        "docker", "compose", "--project-directory", str(ROOT),
        "--project-name", project, "--env-file", str(env_file.resolve()),
        "-f", str(ROOT / "docker-compose.yml"),
    ]
    if profile == "beta":
        cmd += ["-f", str(ROOT / "deploy/beta/docker-compose.beta.yml")]
    return cmd


def output(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def run(cmd: list[str], **kwargs) -> None:
    subprocess.run(cmd, check=True, **kwargs)


def require_local_api_image(compose: list[str], project: str) -> str:
    config = json.loads(output([*compose, "config", "--format", "json"]))
    service = config["services"]["api"]
    image = service.get("image") or f"{project}-api"
    if not isinstance(image, str) or not image:
        raise ValueError("API image reference missing")
    image_id = output(["docker", "image", "inspect", "--format", "{{.Id}}", image])
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("prebuilt API image missing or invalid")
    return image_id


def export_stream(cmd: list[str], destination: Path, compress: bool) -> None:
    with destination.open("xb") as raw:
        if not compress:
            run(cmd, stdout=raw)
            return
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
            assert proc.stdout is not None
            with gzip.GzipFile(fileobj=raw, mode="wb") as zipped:
                shutil.copyfileobj(proc.stdout, zipped)
            if proc.wait() != 0:
                raise RuntimeError("backup exporter failed")


def backup(args, compose: list[str]) -> None:
    if not args.writers_quiesced:
        raise ValueError("operator must quiesce ALL writers before backup")
    if output([*compose, "ps", "-q", "--status", "running", "api"]):
        raise ValueError("API is still running; quiesce writers before backup")
    image_id = require_local_api_image(compose, args.project)
    # Do not stop services here; the operator owns the maintenance window.
    # Refuse existing destination and emit manifest last as completion marker.
    dest = args.directory.absolute()
    dest.mkdir(mode=0o700)
    if dest.stat().st_mode & 0o077:
        raise ValueError("backup directory is not private")
    export_stream([*compose, "exec", "-T", "postgres", "pg_dump", "-U",
                              "lightworld", "-d", "lightworld"],
                  dest / "db.sql.gz", True)
    export_stream([*compose, "run", "--rm", "--no-deps", "--pull",
                              "never", "-T", "api", "tar", "-C",
                              "/var/lib/lightworld", "-czf", "-", "documents"],
                  dest / "documents.tar.gz", False)
    (dest / "backup.json").write_text(json.dumps({
        "format": "lumi-recovery-v2", "project": args.project, "profile": args.profile,
        "writers_quiesced": True,
        "api_image_id": image_id,
        "utc": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Python 3.9 hosts
        "scope": "operator-attested writer quiescence; no automatic cross-store snapshot",
    }, indent=2) + "\n")
    temporary = dest / ".SHA256SUMS.pending"
    temporary.write_text("".join(f"{sha(dest / name)}  {name}\n" for name in sorted(NAMES)))
    verify(dest, manifest_name=temporary.name)
    temporary.rename(dest / "SHA256SUMS.txt")
    print("Verified backup archives written; scratch restoration still required.")


def assert_fresh(project: str) -> None:
    label = "label=com.docker.compose.project=" + project
    for cmd in (
        ["docker", "ps", "-aq", "--filter", label],
        ["docker", "volume", "ls", "-q", "--filter", label],
        ["docker", "network", "ls", "-q", "--filter", label],
    ):
        if output(cmd):
            raise ValueError("scratch project already exists; choose a fresh name")


def restore(args, compose: list[str]) -> None:
    if (args.profile != "staging" or not args.project.startswith("lightworld-restore-")
            or args.confirm_project != args.project):
        raise ValueError("restore requires fresh scratch project and exact project confirmation")
    directory = args.directory.absolute()
    if not args.trusted_backup:
        raise ValueError("operator must attest trusted backup provenance")
    info, expected_inventory = verify(directory)
    assert_fresh(args.project)
    local_image = require_local_api_image(compose, args.project)
    # The same immutable runtime must interpret the restored document store.
    if info.get("api_image_id") != local_image:
        raise ValueError("scratch API image does not match backup")
    # Base postgres has no published port. One-off API containers are not
    # started with service ports. Never start serving API/web here.
    run([*compose, "up", "-d", "postgres"])
    for _ in range(30):
        p = subprocess.run([*compose, "exec", "-T", "postgres", "pg_isready",
                                     "-U", "lightworld", "-d", "lightworld"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if p.returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("scratch database not ready")
    sql = [*compose, "exec", "-T", "postgres", "psql", "-X", "-v", "ON_ERROR_STOP=1",
                     "-U", "lightworld", "-d", "lightworld"]
    if output([*sql, "-tAc", "select count(*) from pg_tables where schemaname='public'"]) != "0":
        raise ValueError("scratch database is not empty")
    with gzip.open(directory / "db.sql.gz", "rb") as source:
        with subprocess.Popen(
            [*sql, "--single-transaction", "-q", "-f", "-"], stdin=subprocess.PIPE
        ) as proc:
            assert proc.stdin is not None
            with proc.stdin:
                shutil.copyfileobj(source, proc.stdin)
            if proc.wait() != 0:
                raise RuntimeError("SQL restoration failed")
    oneoff = [*compose, "run", "--rm", "--no-deps", "--pull", "never",
                         "-T", "api"]
    with (directory / "documents.tar.gz").open("rb") as archive:
        run([*oneoff, "tar", "-C", "/var/lib/lightworld", "-xzf", "-"], stdin=archive)
    # Compare every restored document digest by re-exporting the actual store.
    # Use a private temporary archive, never modify the original backup.
    with tempfile.TemporaryDirectory(prefix="lumi-restore-proof-") as tmp:
        restored = Path(tmp) / "documents.tar.gz"
        export_stream([*oneoff, "tar", "-C", "/var/lib/lightworld", "-czf", "-", "documents"],
                      restored, False)
        if document_inventory(restored) != expected_inventory:
            raise RuntimeError("restored document inventory mismatch")
    version = output([*sql, "-tAc", "select version_num from alembic_version"])
    if not re.fullmatch(r"[A-Za-z0-9_]+", version):
        raise RuntimeError("restored migration identity unavailable")
    print("Scratch restoration verified; migration:", version)
    print("No API/web traffic started. Review scratch resources before removing them.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore", "verify"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--profile", choices=["staging", "beta"], default="staging")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--writers-quiesced", action="store_true")
    parser.add_argument("--confirm-project")
    parser.add_argument("--trusted-backup", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "verify":
            _, inventory = verify(args.directory)
            print(f"Verified archive checksums and {len(inventory)} document digests.")
            return 0
        if not args.project or args.env_file is None:
            raise ValueError("explicit --project and --env-file are required")
        compose = target(args.project, args.env_file, args.profile)
        if args.action == "backup":
            backup(args, compose)
        else:
            restore(args, compose)
    except (ValueError, RuntimeError, OSError, EOFError, tarfile.TarError,
            subprocess.SubprocessError) as exc:
        # Never dump shell environment or archive contents.
        print("Recovery operation refused or failed:", type(exc).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
