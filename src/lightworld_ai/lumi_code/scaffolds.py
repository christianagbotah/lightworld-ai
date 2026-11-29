"""Test scaffolding for Lumi Code (deterministic generation).

REAL generation - no model involved:

  * Python: the module is parsed with :mod:`ast`; every top-level function
    gets a pytest scaffold with a faithful call signature (positional args
    filled with None placeholders, honest TODO markers). Syntax-invalid
    input yields an honest failure, never a guessed scaffold.
  * JavaScript/TypeScript: a REGEX extraction of function declarations -
    explicitly labelled a heuristic (no parser dependency in the runtime
    set).

Scaffolds are starting points; they contain no assertions because no
behaviour is known without execution.
"""
from __future__ import annotations

import ast
import re

MAX_FUNCTIONS = 100

JS_FUNCTION_RE = re.compile(
    r"(?:^|\n)\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)"
)


def generate_python_test_scaffold(source: str, module_name: str) -> dict[str, object]:
    """AST-based pytest scaffold for top-level functions (deterministic)."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {
            "method": "python-ast-scaffold-v1",
            "generated": False,
            "reason": f"source is not valid Python syntax: {exc.msg} (line {exc.lineno})",
            "scaffold": "",
        }
    functions: list[tuple[str, list[str]]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [arg.arg for arg in node.args.args if arg.arg not in ("self", "cls")]
            functions.append((node.name, args[:12]))
        if len(functions) >= MAX_FUNCTIONS:
            break
    if not functions:
        return {
            "method": "python-ast-scaffold-v1",
            "generated": False,
            "reason": "no top-level functions found to scaffold",
            "scaffold": "",
        }
    lines: list[str] = [
        '"""Generated test scaffold (Lumi Code, deterministic python-ast '
        'scaffold v1). Placeholders are NOT runnable assertions."""',
        "",
        "import pytest",
        "",
        "",
    ]
    for name, args in functions:
        arg_list = ", ".join(args)
        call_args = ", ".join("None" for _ in args)
        lines.append(f"def test_{name}_scaffold():")
        lines.append(f'    """TODO: real assertions for {name}()."""')
        lines.append("    with pytest.raises(Exception) or True:")
        lines.append("        # TODO: construct real inputs; placeholders below do nothing.")
        lines.append("        pass")
        lines.append("")
        lines.append(f"    # signature: {name}({arg_list})")
        lines.append(f"    # example call: {name}({call_args})")
        lines.append("    assert True  # TODO: replace with real behaviour assertions")
        lines.append("")
    return {
        "method": "python-ast-scaffold-v1",
        "generated": True,
        "functions": [name for name, _ in functions],
        "scaffold": "\n".join(lines),
        "note": (
            "Deterministic scaffold from the AST: signatures are real, "
            "assertions are TODO placeholders. No code was executed."
        ),
    }


def generate_js_test_scaffold(source: str, module_name: str) -> dict[str, object]:
    """Regex-based function scaffold for JS/TS (explicitly heuristic)."""
    functions = JS_FUNCTION_RE.findall(source[:200_000])[:MAX_FUNCTIONS]
    if not functions:
        return {
            "method": "js-regex-scaffold-v1 (heuristic)",
            "generated": False,
            "reason": "no function declarations matched the heuristic scanner",
            "scaffold": "",
        }
    lines: list[str] = [
        "// Generated test scaffold (Lumi Code js-regex heuristic scaffold v1).",
        "// Placeholders are NOT runnable assertions; fill in a real test runner.",
        "",
    ]
    for name, args in functions:
        lines.append(f"// TODO: test {name}({args.strip()})")
        lines.append(f"describe('{name}', () => {{")
        lines.append("  it('TODO: define real behaviour', () => {")
        lines.append("    // TODO: arrange inputs, act, assert")
        lines.append("  });")
        lines.append("});")
        lines.append("")
    return {
        "method": "js-regex-scaffold-v1 (heuristic)",
        "generated": True,
        "functions": [name for name, _args in functions],
        "scaffold": "\n".join(lines),
        "note": (
            "Heuristic regex extraction (no JS parser dependency); function "
            "bodies were not analysed and nothing was executed."
        ),
    }


def generate_test_scaffold(language: str, source: str, module_name: str) -> dict[str, object]:
    """Dispatch test-scaffold generation for the supported languages."""
    if language == "python":
        return generate_python_test_scaffold(source, module_name)
    if language in ("javascript", "typescript"):
        return generate_js_test_scaffold(source, module_name)
    return {
        "method": "scaffold-unavailable",
        "generated": False,
        "reason": (
            f"test scaffolding is implemented for python/javascript/"
            f"typescript only (language is {language!r})"
        ),
        "scaffold": "",
    }
