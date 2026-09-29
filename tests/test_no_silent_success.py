"""The silent-success bug class, encoded as a test so it cannot come back.

**Absence of evidence read as evidence of absence.** An empty list, a missing
status, a zero commission, a `None` from a failed query — each is *also a
legitimate answer somewhere*, so no caller can tell the failure from the fact.
The benign reading is the one that gets taken, corrupt data propagates, and
everything reports success.

Nine instances were found and fixed on 2026-07-14; instances had also been fixed
on the 11th, the 12th and the 13th, each time rediscovered from scratch. The
lesson was written down every time — in a memory file, in a spec log, in a
well-worded commit — and prevented nothing, because **prose prevents nothing**.
This file is the same lesson as an executable gate.

Legitimate cases exist. Mark them, at the line, with `# silent-ok: <reason>` —
which forces the author to state *why* absence is a real answer there, and leaves
that reasoning where the next reader will find it.

Author: Leif Naess
Date: July 14, 2026
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SCANNED_DIRS = ("src", "scripts")

ALLOW_MARKER = "silent-ok:"

# Values that are *also* a valid answer somewhere. Returning one of these from an
# except block hands the caller a failure wearing the costume of a result.
_BENIGN_EMPTY = (0, 0.0, "", False, None)

# A status defaulted to success on absence: `.get("status", "completed")`.
_SUCCESS_WORDS = frozenset(
    {"completed", "complete", "success", "succeeded", "ok", "done"}
)


def _is_benign_empty(node: ast.expr | None) -> bool:
    """Whether a returned expression is a value that could also mean success."""
    if node is None:  # bare `return` in an except block — same thing
        return True
    if isinstance(node, ast.Constant):
        return any(node.value is v or node.value == v for v in _BENIGN_EMPTY)
    if isinstance(node, ast.List | ast.Dict | ast.Tuple | ast.Set):
        return not getattr(node, "elts", None) and not getattr(node, "keys", None)
    return False


def _allowed(lines: list[str], node: ast.AST) -> bool:
    """Whether the author explicitly justified this line with `# silent-ok:`."""
    start = getattr(node, "lineno", 0)
    end = getattr(node, "end_lineno", start) or start
    return any(
        ALLOW_MARKER in lines[i - 1] for i in range(start, end + 1) if i <= len(lines)
    )


def scan_source(source: str, filename: str = "<test>") -> list[str]:
    """Find every silent-success shape in one module.

    Args:
        source: Python source text.
        filename: Name used in the reported findings.

    Returns:
        One human-readable finding per violation; empty when the module is clean.

    Author: Leif Naess
    """
    tree = ast.parse(source, filename=filename)
    lines = source.splitlines()
    findings: list[str] = []

    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.ExceptHandler):
                findings += _scan_handler(node, lines, filename, _returns_a_value(func))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            findings += _scan_success_default(node, lines, filename)
        if isinstance(node, ast.If):
            findings += _scan_truthiness_guard(node, lines, filename)

    return sorted(set(findings))


def _returns_a_value(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the function has a return value a caller could misread.

    A `-> None` function has no value to confuse, so a bare `return` in its
    except block cannot be a silent success — it is just an early exit. Flagging
    those was the scanner crying wolf, and a gate that cries wolf gets muted,
    which would leave us exactly where we started.

    Author: Leif Naess
    """
    annotation = func.returns
    if annotation is None:
        return (
            True  # unannotated: assume it returns something (CLAUDE.md requires hints)
        )
    return not (isinstance(annotation, ast.Constant) and annotation.value is None)


def _scan_handler(
    handler: ast.ExceptHandler, lines: list[str], filename: str, returns_value: bool
) -> list[str]:
    """An except block that swallows the failure, or logs it without the traceback."""
    findings: list[str] = []
    for node in ast.walk(handler):
        if (
            isinstance(node, ast.Return)
            and returns_value
            and _is_benign_empty(node.value)
        ):
            if not _allowed(lines, node):
                findings.append(
                    f"{filename}:{node.lineno}: an `except` returns a value that is "
                    "ALSO a valid result, so no caller can tell the failure from the "
                    "fact. Raise, or justify it with `# silent-ok: <why absence is "
                    "real evidence here>`."
                )
        # CLAUDE.md: "logger.exception ... don't use logger.error for exceptions".
        # `logger.warning` is NOT flagged: an expected, handled condition (a fresh
        # install with no tables yet) is exactly what warning is for, and a
        # traceback there would be noise. The rule is about losing the traceback
        # on a real error, not about log level.
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "error"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "logger"
            and not _allowed(lines, node)
        ):
            findings.append(
                f"{filename}:{node.lineno}: `logger.error` inside an `except` drops "
                "the traceback (CLAUDE.md: use logger.exception)."
            )
    return findings


def _negates_a_value(test: ast.expr) -> bool:
    """`not x` or `not x.attr`, alone or as one arm of an `or`.

    Deliberately narrow. `if x is None: return 0.0` is not flagged — an explicit
    None test says what absence means. `not x` does not: it folds a genuine 0.0,
    an empty string and a missing value into one branch.
    """
    arms = (
        test.values
        if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or)
        else [test]
    )
    return any(
        isinstance(a, ast.UnaryOp)
        and isinstance(a.op, ast.Not)
        and isinstance(a.operand, ast.Name | ast.Attribute)
        for a in arms
    )


def _scan_truthiness_guard(node: ast.If, lines: list[str], filename: str) -> list[str]:
    """`if not x: return 0.0` — a missing value answered with a plausible one.

    Added 2026-09-29 after jev-case's `Position.unrealised_bps` shipped exactly
    this shape (`if ... or not self.entry_price: return 0.0`) and the two
    shapes above passed it clean. 0 bps is also the true answer for a real
    position at breakeven, so no caller could tell the missing entry from a
    flat trade. Carried here from jev-case; trade-flow's copy lacks it.
    """
    if not _negates_a_value(node.test):
        return []
    returns = [n for n in node.body if isinstance(n, ast.Return)]
    if not returns or not _is_benign_empty(returns[0].value):
        return []
    if _allowed(lines, node):
        return []
    return [
        f"{filename}:{node.lineno}: `if not x: return <benign value>` — a falsy "
        "test folds a real zero, an empty value and a missing one into one "
        "branch, then answers all three with something that looks like a result. "
        "Test `is None` explicitly and raise, or justify with `# silent-ok:`."
    ]


def _scan_success_default(call: ast.Call, lines: list[str], filename: str) -> list[str]:
    """`.get("status", "completed")` — success assumed from an absent answer."""
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "get"):
        return []
    if len(call.args) != 2:
        return []
    default = call.args[1]
    if not (isinstance(default, ast.Constant) and isinstance(default.value, str)):
        return []
    if default.value.lower() not in _SUCCESS_WORDS or _allowed(lines, call):
        return []
    return [
        f"{filename}:{call.lineno}: a missing value defaults to "
        f"{default.value!r} — absence is being read as success."
    ]


# --------------------------------------------------------------------------- #
# The scanner must be able to FAIL. A check that cannot fail proves nothing —
# that is the same bug, one level up (verify_postgres_is_complete passed against
# the live DB having examined zero sessions).
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    try:\n        g()\n    except ValueError:\n        return []\n",
        "def f():\n    try:\n        g()\n    except ValueError:\n        return None\n",
        "def f():\n    try:\n        g()\n    except ValueError:\n        return 0\n",
        "def f():\n    try:\n        g()\n    except ValueError:\n        return {}\n",
        "def f():\n    try:\n        g()\n    except ValueError:\n        return False\n",
        "def f(d):\n    return d.get('status', 'completed')\n",
    ],
)
def test_the_scanner_catches_the_shape(source: str) -> None:
    assert scan_source(source), f"scanner went blind to:\n{source}"


@pytest.mark.parametrize(
    "source",
    [
        # jev-case Position.unrealised_bps as shipped in Sprint 2.
        "def f(self, price: float) -> float:\n"
        "    if self.side is FLAT or not self.entry_price:\n"
        "        return 0.0\n"
        "    return price / self.entry_price\n",
        "def f(x) -> float:\n    if not x:\n        return 0.0\n    return 1 / x\n",
        "def f(x) -> list:\n    if not x.items:\n        return []\n    return x.items\n",
    ],
)
def test_the_scanner_catches_a_truthiness_guard_returning_a_benign_value(
    source: str,
) -> None:
    assert scan_source(source), f"scanner went blind to:\n{source}"


@pytest.mark.parametrize(
    "source",
    [
        # An explicit None test says what absence means — not flagged.
        "def f(x) -> float:\n    if x is None:\n        return 0.0\n    return x\n",
        # A truthiness guard that raises is the fix, not the bug.
        "def f(x) -> float:\n    if not x:\n        raise ValueError\n    return x\n",
        # A truthiness guard returning a real computed value is not benign-empty.
        "def f(x) -> float:\n    if not x:\n        return compute()\n    return x\n",
    ],
)
def test_the_truthiness_shape_does_not_cry_wolf(source: str) -> None:
    assert scan_source(source) == []


def test_the_scanner_catches_a_logger_error_in_an_except() -> None:
    source = (
        "def f():\n    try:\n        g()\n"
        "    except ValueError:\n        logger.error('boom')\n        raise\n"
    )
    assert any("traceback" in f for f in scan_source(source))


def test_a_justified_case_is_allowed() -> None:
    source = (
        "def f():\n    try:\n        g()\n"
        "    except UndefinedTable:\n"
        "        return []  # silent-ok: a fresh install genuinely has no sessions\n"
    )
    assert scan_source(source) == []


def test_a_bare_return_in_a_void_function_is_not_flagged() -> None:
    """`-> None` has no value a caller could misread, so this is just an exit.

    A gate that cries wolf gets muted, and a muted gate leaves us exactly where
    we started.
    """
    source = (
        "def f() -> None:\n    try:\n        g()\n"
        "    except ValueError:\n        logger.exception('boom')\n        return\n"
    )
    assert scan_source(source) == []


def test_returning_none_from_a_function_that_has_a_value_is_still_caught() -> None:
    """The real shape: None means 'no data' AND 'the query blew up'."""
    source = (
        "def f() -> int | None:\n    try:\n        return g()\n"
        "    except ValueError:\n        logger.exception('boom')\n        return None\n"
    )
    assert scan_source(source)


def test_an_except_that_raises_is_clean() -> None:
    source = (
        "def f():\n    try:\n        g()\n"
        "    except ValueError:\n        logger.exception('boom')\n        raise\n"
    )
    assert scan_source(source) == []


# --------------------------------------------------------------------------- #
# The gate itself
# --------------------------------------------------------------------------- #


def _sources() -> list[Path]:
    root = Path(__file__).resolve().parent.parent
    return sorted(p for d in SCANNED_DIRS for p in (root / d).rglob("*.py"))


def test_no_silent_success_anywhere_in_the_tree() -> None:
    """Every source file, every sweep. This is the gate the prose never was."""
    files = _sources()
    assert files, "scanned nothing — a gate that examines no files proves nothing"

    root = Path(__file__).resolve().parent.parent
    findings: list[str] = []
    for path in files:
        findings += scan_source(path.read_text(), str(path.relative_to(root)))

    assert not findings, "\n".join(["silent-success shapes found:", *findings])
