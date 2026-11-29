"""Diff previews and patch export for Lumi Code (deterministic).

All diffs are computed with :mod:`difflib` over stored revision content -
no model interpretation, no fabricated context. Output is bounded: patches
above the cap are truncated and flagged.
"""
from __future__ import annotations

import difflib

MAX_DIFF_CHARS = 20_000


def unified_diff(
    old_text: str,
    new_text: str,
    *,
    fromfile: str = "a",
    tofile: str = "b",
    context_lines: int = 3,
) -> dict[str, object]:
    """Bounded unified diff with addition/deletion counts."""
    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
            n=context_lines,
        )
    )
    additions = sum(
        1
        for line in diff_lines
        if line.startswith("+") and not line.startswith("+++")
    )
    deletions = sum(
        1
        for line in diff_lines
        if line.startswith("-") and not line.startswith("---")
    )
    patch = "\n".join(diff_lines)
    truncated = len(patch) > MAX_DIFF_CHARS
    if truncated:
        patch = patch[:MAX_DIFF_CHARS]
    return {
        "patch": patch,
        "additions": additions,
        "deletions": deletions,
        "truncated": truncated,
        "changed": additions + deletions > 0,
        "method": "difflib-unified-v1",
    }


def project_patch(files: list[tuple[str, str]]) -> dict[str, object]:
    """Git-style patch of a whole project against the empty tree.

    ``files`` is a list of (path, content). Deterministic export used for
    hand-off (e.g. applying to a real git checkout outside the platform).
    """
    parts: list[str] = []
    total_additions = 0
    for path, content in sorted(files):
        result = unified_diff("", content, fromfile="/dev/null", tofile=f"b/{path}")
        additions = int(str(result["additions"]))
        total_additions += additions
        parts.append(f"diff --git a/{path} b/{path}")
        parts.append("--- /dev/null")
        parts.append(f"+++ b/{path}")
        body = str(result["patch"])
        # Skip the diff header (first three lines) when stitching.
        lines = body.splitlines()[3:] if body else []
        parts.extend(lines)
    patch = "\n".join(parts)
    truncated = len(patch) > MAX_DIFF_CHARS
    if truncated:
        patch = patch[:MAX_DIFF_CHARS]
    return {
        "patch": patch,
        "files": len(files),
        "additions": total_additions,
        "truncated": truncated,
        "method": "git-style-patch-export-v1",
    }
