"""Document intelligence (DIRECTIVE 006 Task 2).

Secure tenant-isolated upload, validation, malware-scanning interfaces,
parsing and prompt-injection-safe text extraction for:

    PDF | Microsoft Word | Excel | CSV | plain text | images

Submodules:

  * ``storage``    - content-addressed, tenant-isolated blob storage with
    size limits and traversal-proof paths.
  * ``validation`` - extension + magic-byte type pinning and the malware
    scanner interface (``NoneScanner`` is honest about scanning nothing;
    a ClamAV INSTREAM interface is provided for operators; an unreachable
    configured scanner QUARANTINES the upload - fail-closed).
  * ``parsers``    - text extraction per type; images are honestly reported
    as metadata-only until an OCR provider is configured (never simulated).
  * ``injection``  - prompt-injection detection and neutralising wrappers
    applied to every piece of extracted document text.
  * ``service``    - orchestration: validate -> scan -> store -> parse ->
    persist with provenance; tenant-scoped list/get/delete.
"""
