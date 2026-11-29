"""Static code checks for Lumi Code (deterministic, no execution).

These checks VALIDATE text; they never run it:

  * Python: real ``ast.parse`` syntax validation (error line + message).
  * Bracket balance for bracketed languages (C-family, JS/TS, JSON...):
    a scanner that ignores brackets inside string, char, line-comment and
    block-comment regions.

Every result carries its method label. Static checks are NOT a debugger
and make no behavioural claims.
"""
from __future__ import annotations

BRACKETED_LANGUAGES = {
    "javascript",
    "typescript",
    "java",
    "c",
    "cpp",
    "csharp",
    "go",
    "rust",
    "kotlin",
    "swift",
    "json",
    "css",
    "scss",
    "php",
}

PAIRS = {")": "(", "]": "[", "}": "{"}


def python_syntax_check(source: str) -> dict[str, object]:
    """Real Python syntax validation via ast.parse (compile-level)."""
    import ast

    try:
        ast.parse(source)
    except SyntaxError as exc:
        detail = exc.msg or "syntax error"
        return {
            "check": "python-syntax",
            "passed": False,
            "line": exc.lineno or 0,
            "detail": detail,
        }
    return {"check": "python-syntax", "passed": True, "line": 0, "detail": ""}


def bracket_balance_check(source: str) -> dict[str, object]:
    """Bracket balance outside string/comment regions (heuristic scanner).

    State machine over the raw text with one-character lookahead for
    comment openers. Line comments (``//``, ``#``) end at the newline;
    block comments (``/* ... */``) and strings span lines. This is a
    heuristic structural check, explicitly not a parser.
    """
    stack: list[tuple[str, int]] = []
    state = ""  # "", "'", '"', "line-comment", "block-comment"
    line = 1
    index = 0
    length = len(source)
    while index < length:
        ch = source[index]
        if ch == "\n":
            line += 1
            if state == "line-comment":
                state = ""
            index += 1
            continue
        if state == "line-comment":
            index += 1
            continue
        if state == "block-comment":
            if ch == "*" and index + 1 < length and source[index + 1] == "/":
                state = ""
                index += 2
                continue
            index += 1
            continue
        if state in ("'", '"'):
            if ch == "\\":
                index += 2
                continue
            if ch == state:
                state = ""
            index += 1
            continue
        # normal state
        if ch in ("'", '"'):
            state = ch
            index += 1
            continue
        if ch == "/" and index + 1 < length:
            nxt = source[index + 1]
            if nxt == "/":
                state = "line-comment"
                index += 2
                continue
            if nxt == "*":
                state = "block-comment"
                index += 2
                continue
        if ch == "#" and index + 1 < length and source[index + 1] == "!":
            state = "line-comment"
            index += 2
            continue
        if ch in "([{":
            stack.append((ch, line))
            index += 1
            continue
        if ch in ")]}":
            if not stack:
                return {
                    "check": "bracket-balance",
                    "passed": False,
                    "line": line,
                    "detail": f"unmatched closing {ch!r}",
                }
            opening, _open_line = stack.pop()
            if PAIRS[ch] != opening:
                return {
                    "check": "bracket-balance",
                    "passed": False,
                    "line": line,
                    "detail": f"mismatched {opening!r} closed by {ch!r}",
                }
            index += 1
            continue
        index += 1
    if state == "block-comment":
        return {
            "check": "bracket-balance",
            "passed": False,
            "line": line,
            "detail": "unterminated block comment",
        }
    if stack:
        opening, open_line = stack[-1]
        return {
            "check": "bracket-balance",
            "passed": False,
            "line": open_line,
            "detail": f"unclosed {opening!r}",
        }
    return {"check": "bracket-balance", "passed": True, "line": 0, "detail": ""}


def run_static_checks(language: str, source: str) -> dict[str, object]:
    """Run the deterministic checks that apply to the language."""
    checks: list[dict[str, object]] = []
    method_bits: list[str] = []
    if language == "python":
        checks.append(python_syntax_check(source))
        method_bits.append("python-ast")
    if language in BRACKETED_LANGUAGES:
        checks.append(bracket_balance_check(source))
        method_bits.append("bracket-scanner")
    passed = all(bool(check["passed"]) for check in checks) if checks else None
    return {
        "method": "static-checks-v1[" + ",".join(method_bits) + "]",
        "language": language,
        "checks": checks,
        "passed": passed,
        "note": (
            "Deterministic static validation only; the source was parsed, "
            "never executed. This is not a debugger or a runtime test."
        )
        if checks
        else "No static checks implemented for this language; nothing was run.",
    }
