"""Lumi Code workspace architecture (DIRECTIVE 007 Task 3).

A functional coding-workspace foundation with an explicit honesty contract:

  * REAL deterministic capabilities: multi-file project persistence with
    bounded revision history, programming-language detection, unified diff
    previews, Python AST syntax validation, bracket-balance analysis,
    test scaffolding (Python AST / JS heuristic), git-style patch export.
  * PROVIDER-GATED interfaces (implemented, refuse honestly until wired):
    model code generation and explanation (no code-capable model provider
    is configured by default), sandboxed code execution (requires an
    operator-configured, operator-verified external sandbox service) and
    GitHub repository import (read-only public metadata, disabled by
    default).

Sandboxing rule: the platform NEVER executes arbitrary tenant code inside
its own process. Execution exists only as an interface to an external,
operator-operated sandbox; without one every execution request fails with
a concrete reason. There is no shell, no host-filesystem access and no
secret access on any code path in this package.
"""
