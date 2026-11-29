"""Programming-language detection for Lumi Code (deterministic).

Detection has two evidence sources, applied in order:

  1. FILE EXTENSION (path-based) - authoritative when known.
  2. CONTENT HEURISTICS - shebang lines, package/keyword fingerprints.

The result is always returned with the evidence source so clients can
render confidence honestly.
"""
from __future__ import annotations

from dataclasses import dataclass

EXTENSION_MAP: dict[str, str] = {
    ".py": "python",
    ".pyw": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".sql": "sql",
    ".sh": "bash",
    ".bash": "bash",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".swift": "swift",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".md": "markdown",
    ".txt": "text",
}

SHEBANG_MAP: dict[str, str] = {
    "python": "python",
    "python3": "python",
    "bash": "bash",
    "sh": "bash",
    "node": "javascript",
}

CONTENT_FINGERPRINTS: tuple[tuple[str, str], ...] = (
    ("def ", "python"),
    ("import ", "python"),
    ("package main", "go"),
    ("func main()", "go"),
    ("fn main()", "rust"),
    ("public static void main", "java"),
    ("<?php", "php"),
    ("console.log(", "javascript"),
    ("const ", "javascript"),
    ("<!DOCTYPE html", "html"),
    ("<?xml", "xml"),
)


@dataclass(frozen=True)
class LanguageDetection:
    language: str
    evidence: str  # "extension" | "shebang" | "content-heuristic" | "unknown"


def extension_of(path: str) -> str:
    name = path.strip().lower()
    dot = name.rfind(".")
    if dot <= 0:
        return ""
    return name[dot:]


def detect_language(path: str, content: str = "") -> LanguageDetection:
    """Detect the language of a project file (deterministic, honest)."""
    ext = extension_of(path)
    if ext in EXTENSION_MAP:
        return LanguageDetection(language=EXTENSION_MAP[ext], evidence="extension")
    first_line = content.lstrip().splitlines()[0] if content.strip() else ""
    if first_line.startswith("#!"):
        for token, language in SHEBANG_MAP.items():
            if token in first_line.split() or first_line.endswith(token):
                return LanguageDetection(language=language, evidence="shebang")
    lowered = content[:4000].lower()
    for fingerprint, language in CONTENT_FINGERPRINTS:
        if fingerprint.lower() in lowered:
            return LanguageDetection(language=language, evidence="content-heuristic")
    return LanguageDetection(language="text", evidence="unknown")
