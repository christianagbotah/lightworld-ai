"""Strict verification of operator recovery archives; no Docker operations."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import tarfile
from pathlib import Path, PurePosixPath

NAMES = {"db.sql.gz", "documents.tar.gz", "backup.json"}
MAX_EXPANDED = 50 * 1024**3
MAX_MEMBERS = 100_000


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def regular(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected regular backup file: " + path.name)


def check_gzip(path: Path) -> None:
    expanded = 0
    with gzip.open(path, "rb") as f:
        while block := f.read(1024 * 1024):
            expanded += len(block)
            if expanded > MAX_EXPANDED:
                raise ValueError("gzip expansion budget exceeded")
    if not expanded:
        raise ValueError("empty gzip archive")


def document_inventory(path: Path) -> dict[str, str]:
    inventory: dict[str, str] = {}
    seen: set[str] = set()
    total = 0
    # Only normal files/directories within the documents root; no links,
    # devices, special files, or ambiguous paths can be restored.
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            name = member.name
            parts = PurePosixPath(name).parts
            if (
                not parts or parts[0] != "documents" or name.startswith("/")
                or "\\" in name or ".." in parts or name != "/".join(parts)
                or name in seen or not (member.isdir() or member.isfile())
                or (member.isfile() and len(parts) == 1)
            ):
                raise ValueError("unsafe document archive entry")
            seen.add(name)
            total += member.size
            if len(seen) > MAX_MEMBERS or total > MAX_EXPANDED:
                raise ValueError("document archive exceeds verification budget")
            if member.isfile():
                f = archive.extractfile(member)
                if f is None:
                    raise ValueError("unreadable archive member")
                h = hashlib.sha256()
                with f:
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(block)
                inventory[name] = h.hexdigest()
    if "documents" not in seen:
        raise ValueError("document root absent")
    return inventory


def verify(directory: Path, manifest_name: str = "SHA256SUMS.txt") -> tuple[dict, dict[str, str]]:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("expected a backup directory")
    if manifest_name not in {"SHA256SUMS.txt", ".SHA256SUMS.pending"}:
        raise ValueError("invalid manifest selection")
    manifest = directory / manifest_name
    regular(manifest)
    if manifest.stat().st_size > 4096:
        raise ValueError("oversized checksum manifest")
    expected = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (db\.sql\.gz|documents\.tar\.gz|backup\.json)", line)
        if not m or m[2] in expected:
            raise ValueError("invalid or duplicate checksum entry")
        expected[m[2]] = m[1]
    if set(expected) != NAMES:
        raise ValueError("incomplete checksum manifest")
    for name, digest in expected.items():
        path = directory / name
        regular(path)
        if sha(path) != digest:
            raise ValueError("checksum mismatch: " + name)
    metadata = directory / "backup.json"
    if metadata.stat().st_size > 16384:
        raise ValueError("oversized backup metadata")
    info = json.loads(metadata.read_text())
    if not isinstance(info, dict) or info.get("format") != "lumi-recovery-v2":
        raise ValueError("unsupported backup format")
    if info.get("writers_quiesced") is not True:
        raise ValueError("backup lacks operator quiescence attestation")
    check_gzip(directory / "db.sql.gz")
    check_gzip(directory / "documents.tar.gz")
    return info, document_inventory(directory / "documents.tar.gz")
