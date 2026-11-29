"""Tenant-isolated, content-addressed document storage (DIRECTIVE 006 Task 2).

Layout under the configured root:

    <root>/tenants/<tenant_id>/<sha256[:2]>/<sha256>

Guarantees:

  * TENANT ISOLATION by construction - a document can only be written or
    read inside its own tenant directory; every path handed to the
    filesystem is derived by :func:`resolve_tenant_path`, which refuses
    traversal (``..``, absolute escapes) and re-verifies the resolved path
    stays under the tenant root.
  * SIZE LIMITS are enforced on the byte buffer BEFORE any write.
  * Deletion removes the blob file (and empty parent directories).
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

MAX_DOCUMENT_BYTES_DEFAULT = 20 * 1024 * 1024  # 20 MiB


class DocumentStorageError(Exception):
    """Raised on storage-path or size-limit violations."""


class DocumentTooLargeError(DocumentStorageError):
    """The uploaded payload exceeds the configured size limit."""


def content_sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def validate_size(payload: bytes, max_bytes: int) -> None:
    if len(payload) > max_bytes:
        raise DocumentTooLargeError(
            f"document exceeds the configured size limit "
            f"({len(payload)} > {max_bytes} bytes)"
        )
    if len(payload) == 0:
        raise DocumentStorageError("empty uploads are refused")


def tenant_root(root: Path, tenant_id: str) -> Path:
    """The tenant's storage directory (created on demand)."""
    safe = _safe_segment(tenant_id)
    return root / "tenants" / safe


def _safe_segment(value: str) -> str:
    if not value or value.strip() != value:
        raise DocumentStorageError("invalid tenant path segment")
    if "/" in value or "\\" in value or value in (".", ".."):
        raise DocumentStorageError("invalid tenant path segment")
    if not all(ch.isalnum() or ch == "-" for ch in value):
        raise DocumentStorageError("invalid tenant path segment")
    return value


def resolve_tenant_path(root: Path, tenant_id: str, sha256_hex: str) -> Path:
    """Resolve a content-addressed path INSIDE the tenant's directory.

    Traversal-proof: the digest must be plain hex; the resolved path is
    re-verified to remain under the tenant root even if a component were
    somehow manipulated.
    """
    digest = sha256_hex.lower()
    if len(digest) != 64 or not all(ch in "0123456789abcdef" for ch in digest):
        raise DocumentStorageError("invalid content digest")
    base = tenant_root(root, tenant_id).resolve()
    expected_base = root.resolve() / "tenants" / _safe_segment(tenant_id)
    if base != expected_base:
        raise DocumentStorageError("tenant storage path contains an unexpected symlink")
    target = (base / digest[:2] / digest).resolve()
    if not str(target).startswith(str(base) + os.sep):
        raise DocumentStorageError("resolved path escaped the tenant directory")
    return target


def store_document(
    payload: bytes, *, root: Path, tenant_id: str, max_bytes: int
) -> str:
    """Persist the payload tenant-isolated and content-addressed.

    Returns the sha256 digest (the storage key). The bytes are size-checked
    before touching the filesystem.
    """
    validate_size(payload, max_bytes)
    digest = content_sha256(payload)
    target = resolve_tenant_path(root, tenant_id, digest)
    if target.exists():
        # Content-addressed: an identical blob is already stored.
        return digest
    target.parent.mkdir(parents=True, exist_ok=True)
    # Atomic-ish write via temp file in the same directory.
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return digest


def read_document(*, root: Path, tenant_id: str, sha256_hex: str) -> bytes:
    target = resolve_tenant_path(root, tenant_id, sha256_hex)
    if not target.is_file():
        raise FileNotFoundError("document blob not found")
    return target.read_bytes()


def delete_document(*, root: Path, tenant_id: str, sha256_hex: str) -> bool:
    """Delete the blob; returns True when a file was removed."""
    target = resolve_tenant_path(root, tenant_id, sha256_hex)
    if not target.is_file():
        return False
    target.unlink()
    # Prune empty parents up to the tenant root (never the root itself).
    parent = target.parent
    base = tenant_root(root, tenant_id).resolve()
    while parent != base and parent.exists() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
    return True
