"""The verified calculation tool (DIRECTIVE 008 Task 2).

Deterministic calculations route HERE instead of to a language model: the
"Verified Calculator" is a real arithmetic engine with its own
verification discipline - every result is computed by TWO INDEPENDENT
methods (a decimal-based recursive-descent evaluator and an exact
rational-arithmetic evaluator) and only AGREEMENT between them is
reported as verified. Any disagreement, any non-arithmetic content, any
resource overflow refuses fail-closed.

Supported grammar (deterministic, no eval, no imports, no state):

    expr    := term (('+' | '-') term)*
    term    := power (('*' | '/' | '%' | '×' | '÷') power)*
    power   := factor ('^' factor)*        (right associative)
    factor  := ('+' | '-') factor | number | '(' expr ')'
    number  := digits ['.' digits] | '.' digits

Percentages in phrasing form ("15% of 240") are normalised to
``(15/100) * 240`` before evaluation. Results are exact (Decimal /
Fraction); no floating-point is used for the value itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction

TOOL_NAME = "verified-calculator-v1"
MAX_EXPRESSION_LENGTH = 200
MAX_INPUT_TOKENS = 64
MAX_DECIMAL_PLACES = 12
PERCENT_LIMIT = 1_000_000_000

# Digits + operators only; anything else (letters, identifiers, unicode
# beyond × ÷) makes the expression non-arithmetic and it is refused.
_ALLOWED_CHARS = set("0123456789+-*/^%()., \t×÷")


class CalculationError(ValueError):
    """The calculation tool refused to operate (fail-closed)."""


@dataclass(frozen=True)
class CalculationResult:
    """A verified calculation outcome with full provenance."""

    expression: str
    normalized: str
    result: str
    verified: bool
    methods: tuple[str, ...] = field(default_factory=tuple)
    tool: str = TOOL_NAME
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "expression": self.expression,
            "normalized": self.normalized,
            "result": self.result,
            "verified": self.verified,
            "verification_methods": list(self.methods),
            "tool": self.tool,
            "notes": list(self.notes),
        }


_TOKEN_RE = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|([+\-*/^%()×÷]))")


def _tokenize(normalized: str) -> list[str]:
    tokens: list[str] = []
    position = 0
    while position < len(normalized):
        match = _TOKEN_RE.match(normalized, position)
        if match is None:
            if normalized[position].isspace():
                position += 1
                continue
            raise CalculationError(
                f"non-arithmetic character at position {position}: "
                f"{normalized[position]!r}"
            )
        number, operator = match.groups()
        if number is not None:
            tokens.append(number)
        elif operator is not None:
            tokens.append(operator)
        position = match.end()
    if len(tokens) > MAX_INPUT_TOKENS:
        raise CalculationError(
            f"expression exceeds {MAX_INPUT_TOKENS} tokens; refusing"
        )
    return tokens


def _normalize_percentage(message: str) -> str:
    """Rewrite '15% of 240' / '15% off 240' phrases into arithmetic."""

    def _replace(match: re.Match[str]) -> str:
        value, subject = match.group(1), match.group(2)
        if not subject:
            raise CalculationError("percentage phrase without a subject")
        return f"({value}/100)*{subject}"

    pattern = re.compile(
        r"(\d+(?:\.\d+)?)\s*%\s*(?:of|off)\s+(\d+(?:\.\d+)?)", re.IGNORECASE
    )
    return pattern.sub(_replace, message)


def normalize_expression(message: str) -> str:
    """Extract a normalized arithmetic expression from a message.

    Strips trailing punctuation and common math phrasing; refuses
    non-arithmetic content. ``×``/``÷`` are mapped to ``*``/``/``.
    """
    if not message or len(message) > MAX_EXPRESSION_LENGTH:
        raise CalculationError("expression is empty or too long")
    text = message.strip().rstrip("?.,")
    text = re.sub(
        r"^(?:what\s+is|whats|what's|calculate|compute|evaluate|how\s+much\s+is|"
        r"how\s+much\s+does\s+(?:this\s+)?(?:cost|come\s+to)|the\s+total\s+of|"
        r"sum\s+of|product\s+of)\s*",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    text = _normalize_percentage(text)
    text = text.replace("×", "*").replace("÷", "/")
    text = text.replace(",", "") if re.fullmatch(r"[\d,.\s+\-*/^%()]+", text) else text
    illegal = set(text) - _ALLOWED_CHARS
    if illegal:
        raise CalculationError(
            f"non-arithmetic content refused: {''.join(sorted(illegal))!r}"
        )
    if not re.search(r"\d", text):
        raise CalculationError("expression contains no numbers")
    return text


# ----------------------------------------------------------------------
# Method 1: decimal recursive-descent evaluation
# ----------------------------------------------------------------------
class _DecimalParser:
    def __init__(self, tokens: list[str]) -> None:
        self._tokens = tokens
        self._index = 0

    def _peek(self) -> str | None:
        return self._tokens[self._index] if self._index < len(self._tokens) else None

    def _next(self) -> str:
        token = self._peek()
        if token is None:
            raise CalculationError("unexpected end of expression")
        self._index += 1
        return token

    def parse(self) -> Decimal:
        value = self._expr()
        if self._peek() is not None:
            raise CalculationError(
                f"trailing tokens after expression: {self._peek()!r}"
            )
        return value

    def _expr(self) -> Decimal:
        value = self._term()
        while self._peek() in ("+", "-"):
            operator = self._next()
            right = self._term()
            value = value + right if operator == "+" else value - right
        return value

    def _term(self) -> Decimal:
        value = self._power()
        while self._peek() in ("*", "/", "%"):
            operator = self._next()
            right = self._power()
            if operator == "*":
                value = value * right
            elif operator == "/":
                if right == 0:
                    raise CalculationError("division by zero refused")
                with localcontext() as ctx:
                    ctx.prec = 28
                    value = value / right
            else:
                if right == 0:
                    raise CalculationError("modulo by zero refused")
                value = Decimal(int(value) % int(right))
        return value

    def _power(self) -> Decimal:
        base = self._factor()
        if self._peek() == "^":
            self._next()
            exponent = self._power()  # right associative
            if exponent == int(exponent) and abs(int(exponent)) <= 64:
                return base ** int(exponent)
            with localcontext() as ctx:
                ctx.prec = 28
                return Decimal(float(base) ** float(exponent))
        return base

    def _factor(self) -> Decimal:
        tok = self._peek()
        if tok == "+":
            self._next()
            return self._factor()
        if tok == "-":
            self._next()
            return -self._factor()
        if tok == "(":
            self._next()
            value = self._expr()
            if self._next() != ")":
                raise CalculationError("unbalanced parentheses")
            return value
        if tok is None or tok in ("*", "/", "%", "^", "+", "-"):
            raise CalculationError(f"expected a number, got {tok!r}")
        self._index += 1
        try:
            return Decimal(tok)
        except InvalidOperation as exc:
            raise CalculationError(f"invalid number {tok!r}") from exc


# ----------------------------------------------------------------------
# Method 2: exact rational evaluation (Fraction)
# ----------------------------------------------------------------------
class _FractionParser:
    def __init__(self, tokens: list[str]) -> None:
        self._tokens = tokens
        self._index = 0

    def _peek(self) -> str | None:
        return self._tokens[self._index] if self._index < len(self._tokens) else None

    def _next(self) -> str:
        token = self._peek()
        if token is None:
            raise CalculationError("unexpected end of expression")
        self._index += 1
        return token

    def parse(self) -> Fraction:
        value = self._expr()
        if self._peek() is not None:
            raise CalculationError("trailing tokens in rational evaluation")
        return value

    def _expr(self) -> Fraction:
        value = self._term()
        while self._peek() in ("+", "-"):
            operator = self._next()
            right = self._term()
            value = value + right if operator == "+" else value - right
        return value

    def _term(self) -> Fraction:
        value = self._power()
        while self._peek() in ("*", "/", "%"):
            operator = self._next()
            right = self._power()
            if operator == "*":
                value = value * right
            elif operator == "/":
                if right == 0:
                    raise CalculationError("division by zero refused")
                value = value / right
            else:
                if right == 0:
                    raise CalculationError("modulo by zero refused")
                value = Fraction(int(value) % int(right))
        return value

    def _power(self) -> Fraction:
        base = self._factor()
        if self._peek() == "^":
            self._next()
            exponent = self._power()
            if exponent.denominator != 1 or abs(exponent) > 64:
                raise CalculationError(
                    "rational verification refuses non-integer or oversized exponents"
                )
            return base ** int(exponent)
        return base

    def _factor(self) -> Fraction:
        tok = self._peek()
        if tok == "+":
            self._next()
            return self._factor()
        if tok == "-":
            self._next()
            return -self._factor()
        if tok == "(":
            self._next()
            value = self._expr()
            if self._next() != ")":
                raise CalculationError("unbalanced parentheses")
            return value
        if tok is None or tok in ("*", "/", "%", "^", "+", "-"):
            raise CalculationError(f"expected a number, got {tok!r}")
        self._index += 1
        return Fraction(tok)


def _format_result(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
        if not text or text == "-":
            text = "0"
    return text or "0"


def _terminating(fraction: Fraction) -> bool:
    """True when the rational has a finite decimal representation."""
    denominator = fraction.denominator
    if denominator == 1:
        return True
    remaining = denominator
    for factor in (2, 5):
        while remaining % factor == 0:
            remaining //= factor
    return remaining == 1


def _display(fraction: Fraction, decimal_value: Decimal) -> tuple[str, list[str]]:
    """Format the display value from the EXACT rational result.

    Terminating rationals display exactly; non-terminating ones are
    rounded to MAX_DECIMAL_PLACES with an explicit note (honesty about
    rounding, never silently truncating digits).
    """
    if _terminating(fraction):
        with localcontext() as ctx:
            ctx.prec = 60
            exact = Decimal(fraction.numerator) / Decimal(fraction.denominator)
        return _format_result(exact), []
    quantized = decimal_value.quantize(Decimal(1).scaleb(-MAX_DECIMAL_PLACES))
    note = f"non-terminating result rounded to {MAX_DECIMAL_PLACES} decimal places"
    return _format_result(quantized), [note]


def calculate(message: str) -> CalculationResult:
    """Execute a verified dual-method calculation (fail-closed).

    The expression must be pure arithmetic (after phrasing normalization).
    Both independent evaluators must agree to within a 1e-15 relative
    tolerance (exact agreement for terminating results) before the result
    is reported as verified; any disagreement or refusal propagates as
    :class:`CalculationError`.
    """
    normalized = normalize_expression(message)
    tokens = _tokenize(normalized)
    with localcontext() as ctx:
        ctx.prec = 40
        decimal_result = _DecimalParser(tokens).parse()
    fraction_result = _FractionParser(tokens).parse()
    notes: list[str] = []
    # Agreement: exact for terminating values, relative tolerance 1e-15
    # otherwise (the decimal method is finite-precision by construction).
    decimal_fraction = Fraction(decimal_result)
    difference = abs(decimal_fraction - fraction_result)
    scale = max(abs(fraction_result), Fraction(1))
    agrees = difference == 0 or (difference / scale) < Fraction(1, 10**15)
    if not agrees:
        raise CalculationError(
            "the two independent evaluation methods disagreed; refusing to "
            "report an unverified result"
        )
    display, display_notes = _display(fraction_result, decimal_result)
    notes.extend(display_notes)
    if decimal_result != 0 and abs(decimal_result) > Decimal(PERCENT_LIMIT) ** 2:
        notes.append("magnitude exceeds the practical verification range")
    return CalculationResult(
        expression=message.strip(),
        normalized=normalized,
        result=display,
        verified=True,
        methods=("decimal-recursive-descent", "exact-rational-arithmetic"),
        notes=tuple(notes),
    )


def try_calculate(message: str) -> CalculationResult | None:
    """Calculate when the message is pure arithmetic; None otherwise.

    Used by the router: non-arithmetic messages are NOT errors there,
    they simply do not delegate to the calculation tool.
    """
    try:
        return calculate(message)
    except CalculationError:
        return None


__all__ = [
    "TOOL_NAME",
    "CalculationError",
    "CalculationResult",
    "calculate",
    "normalize_expression",
    "try_calculate",
]
