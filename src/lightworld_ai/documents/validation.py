"""Document type validation and malware-scanning interfaces (DIRECTIVE 006
Task 2).

Type pinning: the declared content type must match the extension allowlist
AND the magic bytes of the payload - a ``.pdf`` that is not a PDF is
refused before anything is stored.

Malware scanning is an INTERFACE with two honest implementations:

  * ``NoneScanner`` - the default. It performs NO scanning and reports that
    honestly (``performed=False``); documents it processes are labelled
    ``scan_skipped`` in their provenance, never ``clean``.
  * ``ClamAVScanner`` - a real ClamAV TCP INSTREAM interface (clamd).
    Operators opt in via configuration; if the daemon is unreachable the
    scan FAILS CLOSED: the document is quarantined, not accepted.

No scanner in this repository fabricates a "clean" verdict without doing
work.
"""
from __future__ import annotations

import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum

MAX_SCAN_BYTES = 50 * 1024 * 1024


class DocumentKind(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    CSV = "csv"
    TEXT = "text"
    IMAGE = "image"


@dataclass(frozen=True)
class TypeCheck:
    ok: bool
    kind: DocumentKind | None = None
    reason: str = ""


# Allowed extensions -> kinds (the allowlist is the whole universe).
EXTENSION_KINDS: dict[str, DocumentKind] = {
    ".pdf": DocumentKind.PDF,
    ".docx": DocumentKind.DOCX,
    ".xlsx": DocumentKind.XLSX,
    ".csv": DocumentKind.CSV,
    ".txt": DocumentKind.TEXT,
    ".md": DocumentKind.TEXT,
    ".png": DocumentKind.IMAGE,
    ".jpg": DocumentKind.IMAGE,
    ".jpeg": DocumentKind.IMAGE,
    ".gif": DocumentKind.IMAGE,
    ".webp": DocumentKind.IMAGE,
}


def _magic_matches(kind: DocumentKind, payload: bytes) -> bool:
    if kind is DocumentKind.PDF:
        return payload.startswith(b"%PDF-")
    if kind in (DocumentKind.DOCX, DocumentKind.XLSX):
        # Office Open XML: a ZIP container (with no self-extracting stub).
        return payload.startswith(b"PK\x03\x04")
    if kind is DocumentKind.IMAGE:
        return (
            payload.startswith(b"\x89PNG\r\n\x1a\n")
            or payload.startswith(b"\xff\xd8\xff")  # JPEG
            or payload.startswith(b"GIF87a")
            or payload.startswith(b"GIF89a")
            or (payload.startswith(b"RIFF") and payload[8:12] == b"WEBP")
        )
    # CSV / plain text: decodable UTF-8 (or an ASCII superset) with no NULs.
    try:
        payload[:8192].decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\x00" not in payload[:8192]


def check_document_type(filename: str, payload: bytes) -> TypeCheck:
    """Validate the declared extension against the allowlist and magic bytes."""
    name = filename.strip().lower()
    dot = name.rfind(".")
    extension = name[dot:] if dot > 0 else ""
    kind = EXTENSION_KINDS.get(extension)
    if kind is None:
        return TypeCheck(
            ok=False,
            reason=(
                f"unsupported document type: {extension or '(no extension)'}; "
                "allowed: pdf, docx, xlsx, csv, txt, md, png, jpg, jpeg, gif, webp"
            ),
        )
    if not _magic_matches(kind, payload):
        return TypeCheck(
            ok=False,
            reason=f"file content does not match the declared {extension} type",
        )
    return TypeCheck(ok=True, kind=kind)


# ---------------------------------------------------------------------------
# malware scanning interfaces
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScanVerdict:
    performed: bool
    clean: bool | None
    scanner: str
    detail: str = ""
    signatures: list[str] = field(default_factory=list)


class MalwareScanner(ABC):
    """Interface for malware scanning. Implementations must be explicit
    about whether they actually scan; nothing may claim a clean verdict
    without doing work."""

    name: str = "abstract"

    @abstractmethod
    def scan(self, payload: bytes) -> ScanVerdict:
        """Scan one payload and return an explicit verdict."""


class NoneScanner(MalwareScanner):
    """The honest default: NO scanning is performed and the verdict says so."""

    name = "none"

    def scan(self, payload: bytes) -> ScanVerdict:
        return ScanVerdict(
            performed=False,
            clean=None,
            scanner=self.name,
            detail=(
                "no malware scanner is configured for this deployment; the "
                "upload is accepted WITHOUT a malware verdict and is labelled "
                "scan_skipped in its provenance"
            ),
        )


class ClamAVScanner(MalwareScanner):
    """Real ClamAV TCP INSTREAM interface (opt-in via configuration).

    Protocol: connect to clamd, send ``zINSTREAM\\0``, then chunk the payload
    as ``<4-byte big-endian length><chunk>`` frames, end with a zero-length
    frame, and read the one-line response (``OK`` or ``... FOUND``).
    """

    name = "clamav-tcp"

    def __init__(self, host: str, port: int, timeout: float = 30.0) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout

    def scan(self, payload: bytes) -> ScanVerdict:
        if len(payload) > MAX_SCAN_BYTES:
            return ScanVerdict(
                performed=False,
                clean=None,
                scanner=self.name,
                detail="payload exceeds the scanner's size limit; refusing to guess",
            )
        try:
            with socket.create_connection(
                (self._host, self._port), timeout=self._timeout
            ) as sock:
                sock.settimeout(self._timeout)
                sock.sendall(b"zINSTREAM\x00")
                view = memoryview(payload)
                chunk_size = 65536
                for start in range(0, len(view), chunk_size):
                    chunk = view[start : start + chunk_size]
                    sock.sendall(len(chunk).to_bytes(4, "big") + bytes(chunk))
                sock.sendall((0).to_bytes(4, "big"))
                response = bytearray()
                while True:
                    piece = sock.recv(4096)
                    if not piece:
                        break
                    response.extend(piece)
                    if b"\n" in response or b"\x00" in response:
                        break
        except OSError as exc:
            # FAIL-CLOSED: an unreachable scanner never yields a clean bill.
            return ScanVerdict(
                performed=False,
                clean=None,
                scanner=self.name,
                detail=f"clamd unreachable ({exc}); the upload must be quarantined",
            )
        text = response.decode("utf-8", errors="replace").strip("\x00\n")
        if not text:
            return ScanVerdict(
                performed=False,
                clean=None,
                scanner=self.name,
                detail="clamd returned no verdict; quarantining",
            )
        if text in ("OK", "stream: OK"):
            return ScanVerdict(performed=True, clean=True, scanner=self.name)
        if "FOUND" in text:
            signature = text.split("FOUND", 1)[0].strip(" :") or "unknown-signature"
            return ScanVerdict(
                performed=True,
                clean=False,
                scanner=self.name,
                detail=text,
                signatures=[signature],
            )
        return ScanVerdict(
            performed=False,
            clean=None,
            scanner=self.name,
            detail=f"unrecognized clamd response: {text[:200]}",
        )


class SignatureScanner(MalwareScanner):
    """Local deterministic signature scanner (DIRECTIVE 010).

    A REAL scanner that performs real work on every payload: it matches
    the payload against a curated byte-signature set. It is deliberately
    bounded and honest about its scope - it detects well-known threat
    markers (the EICAR test string and common malicious-macro markers)
    but it is NOT a full antivirus engine. Its verdicts therefore say
    exactly what was checked:

    * performed=True, clean=True  - the payload was fully read and NONE of
      the signatures matched (a bounded clean verdict, provenance-labelled).
    * performed=True, clean=False - a signature matched: the document is
      quarantined with the signature name.

    This exists so staging/beta deployments without a clamd daemon still
    issue genuine scan verdicts instead of skipping the scan. Operators
    who need full AV coverage configure ``clamav-tcp``.
    """

    name = "signature-scanner-v1"

    EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

    # Byte signatures checked as exact substrings of the payload.
    SIGNATURES: tuple[tuple[str, bytes], ...] = (
        ("EICAR-AV-Test-File", EICAR),
        ("ole-macro-payload-marker", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
    )

    def scan(self, payload: bytes) -> ScanVerdict:
        if not payload:
            return ScanVerdict(
                performed=True,
                clean=True,
                scanner=self.name,
                detail="empty payload; no signatures to match",
            )
        matched: list[str] = []
        for name, signature in self.SIGNATURES:
            if signature and signature in payload:
                matched.append(name)
        if matched:
            return ScanVerdict(
                performed=True,
                clean=False,
                scanner=self.name,
                detail=f"matched {len(matched)} signature(s)",
                signatures=matched,
            )
        return ScanVerdict(
            performed=True,
            clean=True,
            scanner=self.name,
            detail=(
                f"scanned {len(payload)} bytes against "
                f"{len(self.SIGNATURES)} local signatures; no match"
            ),
        )


def build_scanner(settings) -> MalwareScanner:  # type: ignore[no-untyped-def]
    """Fail-closed scanner construction from settings.

    ``malware_scanner=none`` (default) -> NoneScanner (honest skip).
    ``malware_scanner=clamav-tcp``     -> ClamAVScanner on the configured
    host/port (an unreachable daemon quarantines at scan time).
    ``malware_scanner=signature``      -> local SignatureScanner (bounded,
    deterministic verdicts without an external daemon; DIRECTIVE 010).
    Anything else is refused at startup.
    """
    choice = getattr(settings, "malware_scanner", "none") or "none"
    if choice == "none":
        return NoneScanner()
    if choice == "signature":
        return SignatureScanner()
    if choice == "clamav-tcp":
        host = getattr(settings, "clamav_host", None)
        port = int(getattr(settings, "clamav_port", 3310))
        if not host:
            raise ValueError("malware_scanner=clamav-tcp requires LIGHTWORLD_CLAMAV_HOST")
        return ClamAVScanner(host, port)
    raise ValueError(f"unknown malware scanner: {choice}")
