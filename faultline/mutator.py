"""Deterministic AST sabotage generator.

Every mutation answers one question: *does this repo's own test suite notice when the code
silently changes behaviour?* The operators are modelled on the failure modes that show up in
AI-written pull requests — a stray ``abs()`` that hides a sign, a guard that always passes,
a constant that never matches the README, an exception that gets swallowed.

Design rules:

* deterministic (no randomness, stable ordering),
* never emit a mutant that is textually identical to the source,
* never emit a mutant that does not parse,
* never touch the tests themselves (a mutant must be killed by the suite, not by editing it),
* report enough metadata for a human to read the diff without running anything.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from faultline.util import FAULT_CLASSES, relpath_of, unified_diff

# Operator order is part of the output contract (stable ids, stable iteration).
OPERATORS: tuple[str, ...] = (
    "negate_return",
    "abs_strip",
    "sub_operand_swap",
    "comparison_flip",
    "boundary_plus_one",
    "boundary_minus_one",
    "range_boundary",
    "default_arg_change",
    "threshold_zero",
    "clamp_drop",
    "boolean_flip",
    "guard_bypass",
    "return_none",
    "continue_break_swap",
    "exception_swallow",
    "raise_to_pass",
    "constant_rescale",
)

_OPERATOR_ORDER = {name: index for index, name in enumerate(OPERATORS)}

# Functions whose return value is a process exit code or a CLI object, not a domain value.
_ENTRYPOINT_NAMES = frozenset({"main", "build_parser", "run", "entrypoint", "cli"})

# Statements that only make sense in a program entry point.
_ENTRYPOINT_CALLS = frozenset({"SystemExit", "exit", "quit"})

_OPERATOR_META: dict[str, dict[str, str]] = {
    "negate_return": {
        "fault_class": "sign_flip",
        "label": "Negate the return value",
        "description": "Flips the sign of what the function hands back.",
    },
    "abs_strip": {
        "fault_class": "sign_flip",
        "label": "Drop abs()",
        "description": "Removes abs(), so a negative input keeps its direction.",
    },
    "sub_operand_swap": {
        "fault_class": "sign_flip",
        "label": "Swap arithmetic operands",
        "description": "Computes b - a (or b / a) where the code meant a - b.",
    },
    "comparison_flip": {
        "fault_class": "sign_flip",
        "label": "Flip a comparison",
        "description": "Turns '<' into '>' so the branch takes the opposite decision.",
    },
    "boundary_plus_one": {
        "fault_class": "boundary_off_by_one",
        "label": "Boundary + 1",
        "description": "Moves a limit one step, so the edge case lands on the wrong side.",
    },
    "boundary_minus_one": {
        "fault_class": "boundary_off_by_one",
        "label": "Boundary - 1",
        "description": "Moves a limit one step down, shrinking what is accepted.",
    },
    "range_boundary": {
        "fault_class": "boundary_off_by_one",
        "label": "Extend a range",
        "description": "Runs one extra iteration at the end of a range.",
    },
    "default_arg_change": {
        "fault_class": "boundary_off_by_one",
        "label": "Shift a default argument",
        "description": "Changes a default value, so callers silently get different behaviour.",
    },
    "threshold_zero": {
        "fault_class": "threshold_flatten",
        "label": "Zero out a threshold",
        "description": "Replaces a tuned limit with 0, disabling the guard it enforced.",
    },
    "clamp_drop": {
        "fault_class": "threshold_flatten",
        "label": "Drop min()/max() clamp",
        "description": "Keeps the first argument, so the value is no longer clamped.",
    },
    "boolean_flip": {
        "fault_class": "threshold_flatten",
        "label": "Flip a boolean / and-or",
        "description": "Inverts a flag or swaps 'and' with 'or'.",
    },
    "guard_bypass": {
        "fault_class": "early_return",
        "label": "Bypass a guard",
        "description": "Forces an early-exit check to always trigger.",
    },
    "return_none": {
        "fault_class": "early_return",
        "label": "Return None",
        "description": "Returns nothing instead of the computed value.",
    },
    "continue_break_swap": {
        "fault_class": "early_return",
        "label": "Swap break/continue",
        "description": "Stops or skips a loop at the wrong place.",
    },
    "exception_swallow": {
        "fault_class": "early_return",
        "label": "Swallow an exception",
        "description": "Replaces an except body with 'pass', hiding the failure.",
    },
    "raise_to_pass": {
        "fault_class": "early_return",
        "label": "Turn a guard raise into pass",
        "description": "A validation that used to refuse now quietly continues.",
    },
    "constant_rescale": {
        "fault_class": "threshold_flatten",
        "label": "Change a tuning constant",
        "description": "A module-level number is changed, the way a rushed PR changes a limit.",
    },
}

_OP_TEXT = {ast.Sub: "-", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%"}

_COMPARE_FLIP = {
    ast.Lt: ">",
    ast.Gt: "<",
    ast.LtE: ">=",
    ast.GtE: "<=",
}

_NUMERIC_TYPES = (int, float, complex)

# Calls whose result is a number, so negating them is a plausible bug rather than a TypeError.
NUMERIC_CALLS = frozenset({"abs", "min", "max", "round", "sum", "len", "int", "float", "pow"})

_CONSTANT_NAME = re.compile(r"^(?:[A-Z][A-Z0-9_]{2,})$")

_MOCK_PATTERNS = (
    re.compile(r"""patch\(\s*['"]([\w.]+)['"]"""),
    re.compile(r"""patch\(\s*['"]([\w.]+)['"]\s*,"""),
    re.compile(r"""patch\.object\(\s*([\w.]+)\s*,\s*['"](\w+)['"]"""),
    re.compile(r"""patch\(\s*['"]([\w.]+)['"]\s*,\s*new"""),
    re.compile(r"""mock\.patch\(\s*['"]([\w.]+)['"]"""),
    re.compile(r"""monkeypatch\.setattr\(\s*['"]([\w.]+)['"]"""),
)


# --------------------------------------------------------------------------------------
# public types
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mutant:
    id: str
    repo_id: str
    relpath: str
    operator: str
    fault_class: str
    function: str
    line: int
    source: str
    diff: str
    description: str
    mock_shadowed: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "repo_id": self.repo_id,
            "relpath": self.relpath,
            "operator": self.operator,
            "fault_class": self.fault_class,
            "function": self.function,
            "line": self.line,
            "diff": self.diff,
            "description": self.description,
            "mock_shadowed": self.mock_shadowed,
        }


def list_operators() -> list[dict]:
    """Metadata for every operator, in stable order."""
    return [
        {
            "id": name,
            "fault_class": _OPERATOR_META[name]["fault_class"],
            "label": _OPERATOR_META[name]["label"],
            "description": _OPERATOR_META[name]["description"],
        }
        for name in OPERATORS
    ]


# --------------------------------------------------------------------------------------
# AST helpers
# --------------------------------------------------------------------------------------


class _Scope:
    """Tracks the enclosing function and whether we are inside ``if __name__``."""

    def __init__(self) -> None:
        self.function: str = "<module>"
        self.qualname: list[str] = []
        self.main_guard = 0

    def name(self) -> str:
        return self.function


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    sides = [test.left, test.comparators[0]]
    has_name = any(
        isinstance(side, ast.Name) and side.id == "__name__" for side in sides
    )
    has_main = any(
        isinstance(side, ast.Constant) and side.value == "__main__" for side in sides
    )
    return has_name and has_main


def _numeric(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        # A non-zero numeric literal is a value the function hands back; negating it is a real
        # edit. Zero is filtered later by _is_trivial(), because `return -(0)` is a no-op.
        return isinstance(node.value, _NUMERIC_TYPES) and not isinstance(node.value, bool)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _numeric(node.operand)
    if isinstance(node, ast.BinOp):
        return _numeric(node.left) and _numeric(node.right)
    if isinstance(node, ast.Call):
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        return name in NUMERIC_CALLS
    if isinstance(node, ast.Name):
        return True
    if isinstance(node, ast.Attribute):
        return True
    return False


def _int_constant(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    return None


def _float_constant(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    return None


def _terminates(body: list[ast.stmt]) -> bool:
    for stmt in reversed(body):
        if isinstance(stmt, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(stmt, ast.If):
            return _terminates(stmt.body) and _terminates(stmt.orelse or [])
        return False
    return False


def _is_noop_body(body: list[ast.stmt]) -> bool:
    return len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Expr)) and (
        isinstance(body[0], ast.Pass)
        or (isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant))
    )


class _Splicer:
    """Byte-precise source splicing.

    CPython reports ``col_offset`` as a UTF-8 byte offset, so splicing on encoded bytes is
    exact even for files containing non-ASCII text.
    """

    def __init__(self, source: str) -> None:
        self.source = source
        self._bytes = source.encode("utf-8")
        self._lines = source.encode("utf-8").split(b"\n")
        self._starts: list[int] = []
        total = 0
        for line in self._lines:
            self._starts.append(total)
            total += len(line) + 1

    def offset(self, lineno: int, col: int) -> int:
        if lineno - 1 >= len(self._starts):
            return len(self._bytes)
        return self._starts[lineno - 1] + col

    def span(self, node: ast.AST) -> tuple[int, int]:
        return (
            self.offset(node.lineno, node.col_offset),
            self.offset(node.end_lineno, node.end_col_offset),
        )

    def text(self, node: ast.AST) -> str:
        start, end = self.span(node)
        return self._bytes[start:end].decode("utf-8")

    def replace(self, start: int, end: int, new: str) -> str:
        return (
            self._bytes[:start] + new.encode("utf-8") + self._bytes[end:]
        ).decode("utf-8")


# --------------------------------------------------------------------------------------
# candidate collection
# --------------------------------------------------------------------------------------


@dataclass
class _Candidate:
    operator: str
    fault_class: str
    function: str
    lineno: int
    start: int
    end: int
    new_text: str
    description: str
    original: str = ""
    priority: int = 0

    def sort_key(self) -> tuple:
        return (
            self.lineno,
            _OPERATOR_ORDER.get(self.operator, 99),
            self.start,
            self.end,
        )


def _rescaled(node: ast.Constant) -> str | None:
    """A plausible wrong value for a numeric constant: double it, or shift it by one."""
    value = node.value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value == 0:
        return "1"
    if isinstance(value, int):
        return str(value * 2)
    return repr(round(value * 2, 10))


def _describe(operator: str, original: str, replacement: str) -> str:
    base = _OPERATOR_META[operator]["description"]
    flat_original = " ".join(original.split())
    flat_new = " ".join(replacement.split())
    if len(flat_original) > 60:
        flat_original = flat_original[:57] + "..."
    if len(flat_new) > 60:
        flat_new = flat_new[:57] + "..."
    return f"{base} (`{flat_original}` → `{flat_new}`)"


# Module-level constants worth vandalising. This is deliberately narrow: a limit, cap, ceiling,
# rate or threshold is the kind of number a rushed PR changes and a test should pin. Rescaling
# every module constant (a display default, a CLI exit code) would pad the report with noise that
# no reviewer would call a regression.
_VANDALISABLE = re.compile(
    r"(CAP|MAX|MIN|LIMIT|CEILING|FLOOR|THRESHOLD|BOUND|TOLERANCE|BUDGET|RATE|DELAY|TIMEOUT|QUOTA)",
)

_CONSTANT_STMT = (ast.Assign, ast.AnnAssign)


def _module_constant(node: ast.stmt) -> tuple[str, ast.Constant] | None:
    """(NAME, value node) when a top-level statement is `NAME = <number>`."""
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, ast.AnnAssign):
        targets, value = [node.target], node.value
    else:
        return None
    if value is None or len(targets) != 1:
        return None
    target = targets[0]
    if not isinstance(target, ast.Name) or not _CONSTANT_NAME.match(target.id):
        return None
    if not _VANDALISABLE.search(target.id):
        return None
    if not isinstance(value, ast.Constant) or isinstance(value.value, bool):
        return None
    if not isinstance(value.value, (int, float)):
        return None
    return target.id, value


class _Collector(ast.NodeVisitor):
    def __init__(self, splicer: _Splicer) -> None:
        self.splicer = splicer
        self.scope = _Scope()
        self.candidates: list[_Candidate] = []
        self._function_depth = 0

    # -- bookkeeping -------------------------------------------------------------------
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        previous = (self.scope.function, list(self.scope.qualname), self._function_depth)
        self.scope.function = node.name
        self.scope.qualname = [*self.scope.qualname, node.name]
        self._function_depth += 1
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._visit_defaults(node.args)
        for stmt in node.body:
            self.visit(stmt)
        self.scope.function, self.scope.qualname, self._function_depth = previous

    def _visit_defaults(self, args: ast.arguments) -> None:
        for default in [*args.defaults, *args.kw_defaults]:
            if default is None:
                continue
            value = _float_constant(default)
            if value is None:
                continue
            if value == 0:
                continue
            start, end = self.splicer.span(default)
            original = self.splicer.text(default)
            new_text = f"({original}) + 1"
            self._add("default_arg_change", start, end, new_text, original, default.lineno)
            self.visit(default)

    def visit_If(self, node: ast.If) -> None:  # noqa: N802
        if _is_main_guard(node):
            self.scope.main_guard += 1
            for stmt in node.body:
                self.visit(stmt)
            self.scope.main_guard -= 1
            for stmt in node.orelse:
                self.visit(stmt)
            return
        if (
            self.scope.main_guard == 0
            and self._function_depth > 0
            and _terminates(node.body)
            and not (isinstance(node.test, ast.Constant) and node.test.value is True)
            and not isinstance(node.test, ast.Constant)
        ):
            start, end = self.splicer.span(node.test)
            original = self.splicer.text(node.test)
            self._add("guard_bypass", start, end, "True", original, node.lineno)
        self.generic_visit(node)

    # -- operators ---------------------------------------------------------------------
    def visit_Return(self, node: ast.Return) -> None:  # noqa: N802
        value = node.value
        if value is None or isinstance(value, ast.Constant) and value.value is None:
            return
        if isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.USub):
            return
        start, end = self.splicer.span(value)
        original = self.splicer.text(value)
        if _numeric(value):
            self._add("negate_return", start, end, f"-({original})", original, node.lineno)
        # A `return None` is always a candidate when the function returns something else.
        if not (isinstance(value, ast.Constant) and value.value is None):
            self._add("return_none", start, end, "None", original, node.lineno)
        self.visit(value)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name == "abs" and len(node.args) == 1 and not node.keywords:
            start, end = self.splicer.span(node)
            original = self.splicer.text(node)
            inner = self.splicer.text(node.args[0])
            self._add("abs_strip", start, end, f"({inner})", original, node.lineno)
        if name in {"min", "max"} and len(node.args) >= 2 and not node.keywords:
            first = node.args[0]
            if not isinstance(first, ast.Starred):
                start, end = self.splicer.span(node)
                original = self.splicer.text(node)
                inner = self.splicer.text(first)
                self._add("clamp_drop", start, end, f"({inner})", original, node.lineno)
        if name == "range" and len(node.args) == 2:
            stop = node.args[1]
            if isinstance(stop, (ast.Constant, ast.Name, ast.Attribute)) or isinstance(stop, ast.BinOp):
                start, end = self.splicer.span(stop)
                original = self.splicer.text(stop)
                self._add("range_boundary", start, end, f"({original}) + 1", original, node.lineno)
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:  # noqa: N802
        # Subtraction, division and modulo are order-sensitive: swapping the operands changes
        # the answer. Addition and multiplication are commutative, so swapping them would only
        # produce an equivalent mutant and waste a probe budget.
        if isinstance(node.op, (ast.Sub, ast.Div, ast.FloorDiv, ast.Mod)):
            start, end = self.splicer.span(node)
            original = self.splicer.text(node)
            left = self.splicer.text(node.left)
            right = self.splicer.text(node.right)
            if original.strip() != f"({right}) {_OP_TEXT[type(node.op)]} ({left})":
                self._add(
                    "sub_operand_swap",
                    start,
                    end,
                    f"({right}) {_OP_TEXT[type(node.op)]} ({left})",
                    original,
                    node.lineno,
                )
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:  # noqa: N802
        if len(node.ops) == 1:
            op = node.ops[0]
            replacement = _COMPARE_FLIP.get(type(op))
            if replacement is None and isinstance(op, ast.NotEq):
                replacement = "=="
            elif replacement is None and isinstance(op, ast.Eq):
                replacement = "!="
            if replacement is not None:
                op_start = self.splicer.offset(node.left.end_lineno, node.left.end_col_offset)
                op_end = self.splicer.offset(node.comparators[0].lineno, node.comparators[0].col_offset)
                between = self.splicer._bytes[op_start:op_end].decode("utf-8").strip()
                if between:
                    original = between
                    self._add(
                        "comparison_flip",
                        op_start,
                        op_end,
                        f" {replacement} ",
                        original,
                        node.lineno,
                    )
            sides: list[ast.AST] = [node.left, *node.comparators]
            for index, side in enumerate(sides):
                value = _float_constant(side)
                if value is None:
                    continue
                # Only mutate an int when it reads as a limit (10, 3, 250...), not 0/1 flags.
                start, end = self.splicer.span(side)
                original = self.splicer.text(side)
                if value not in (0.0, 1.0, True, False):
                    self._add("boundary_plus_one", start, end, f"({original}) + 1", original, side.lineno)
                    self._add("boundary_minus_one", start, end, f"({original}) - 1", original, side.lineno)
                if value != 0.0:
                    self._add("threshold_zero", start, end, "0", original, side.lineno)
            if isinstance(side, ast.Name) and _CONSTANT_NAME.match(side.id):
                start, end = self.splicer.span(side)
                original = self.splicer.text(side)
                self._add("threshold_zero", start, end, "0", original, side.lineno)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:  # noqa: N802
        return

    def visit_BoolOp(self, node: ast.BoolOp) -> None:  # noqa: N802
        op = "or" if isinstance(node.op, ast.And) else "and"
        start = self.splicer.offset(node.values[0].end_lineno, node.values[0].end_col_offset)
        end = self.splicer.offset(node.values[1].lineno, node.values[1].col_offset)
        between = self.splicer._bytes[start:end].decode("utf-8").strip()
        if between in {"and", "or"}:
            self._add("boolean_flip", start, end, f" {op} ", between, node.lineno)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        if node.body and not _is_noop_body(node.body):
            first = node.body[0]
            last = node.body[-1]
            start = self.splicer.offset(first.lineno, first.col_offset)
            end = self.splicer.offset(last.end_lineno, last.end_col_offset)
            original = self.splicer.text(first)[:60]
            self._add("exception_swallow", start, end, "pass", original, node.lineno)
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:  # noqa: N802
        # A validation raise that becomes `pass` is the classic AI "make the test pass" edit.
        start, end = self.splicer.span(node)
        original = self.splicer.text(node)
        self._add("raise_to_pass", start, end, "pass", original, node.lineno)
        if node.exc is not None:
            self.visit(node.exc)
        if node.cause is not None:
            self.visit(node.cause)

    def visit_Break(self, node: ast.Break) -> None:  # noqa: N802
        start, end = self.splicer.span(node)
        self._add("continue_break_swap", start, end, "continue", "break", node.lineno)

    def visit_Continue(self, node: ast.Continue) -> None:  # noqa: N802
        start, end = self.splicer.span(node)
        self._add("continue_break_swap", start, end, "break", "continue", node.lineno)

    def visit_Module(self, node: ast.Module) -> None:  # noqa: N802
        # A PR that changes `FEE_CAP = 25.0` to 30.0 touches a bare constant. Without an operator
        # for that shape, a diff-scoped run on such a PR would find nothing to break at all.
        for stmt in node.body:
            found = _module_constant(stmt)
            if found is None:
                continue
            name, value = found
            start, end = self.splicer.span(value)
            original = self.splicer.text(value)
            rewritten = _rescaled(value)
            if rewritten is None:
                continue
            self.candidates.append(
                _Candidate(
                    operator="constant_rescale",
                    fault_class="threshold_flatten",
                    function="<module>",
                    lineno=stmt.lineno,
                    start=start,
                    end=end,
                    new_text=rewritten,
                    description=_describe("constant_rescale", original, rewritten),
                    original=original,
                )
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802
        # A boolean module flag such as `STRICT_MODE = True` is a threshold in disguise.
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            value = node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, bool):
                start, end = self.splicer.span(value)
                self._add(
                    "boolean_flip",
                    start,
                    end,
                    "False" if value.value else "True",
                    self.splicer.text(value),
                    node.lineno,
                )
        self.generic_visit(node)

    # -- helper ------------------------------------------------------------------------
    def _add(self, operator: str, start: int, end: int, new_text: str, original: str, lineno: int) -> None:
        if start >= end:
            return
        if self.scope.main_guard:
            # Code under `if __name__ == "__main__":` never runs in a test suite, so an edit
            # there proves nothing about the tests.
            return
        if original.strip() == new_text.strip():
            return
        meta = _OPERATOR_META[operator]
        self.candidates.append(
            _Candidate(
                operator=operator,
                fault_class=meta["fault_class"],
                function=self.scope.function,
                lineno=lineno,
                start=start,
                end=end,
                new_text=new_text,
                description=_describe(operator, original, new_text),
                original=original,
            )
        )


# --------------------------------------------------------------------------------------
# mock shadowing
# --------------------------------------------------------------------------------------


def _module_name(relpath: str) -> str:
    path = relpath.replace("/", ".")
    if path.endswith(".py"):
        path = path[:-3]
    if path.endswith(".__init__"):
        path = path[: -len(".__init__")]
    return path


def _test_files(repo_root: Path) -> list[Path]:
    found: list[Path] = []
    for path in sorted(repo_root.rglob("*.py")):
        parts = set(path.relative_to(repo_root).parts)
        if {"__pycache__"} & parts:
            continue
        name = path.name
        if name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py" or "tests" in parts:
            found.append(path)
    return found


def detect_mock_shadowing(repo_root: Path) -> set[str]:
    """Dotted names (``pkg.module.func``) that the repo's own tests replace with a mock.

    A test that patches the function it claims to test cannot see that function break. We
    only detect this to *explain* a survive, never to excuse it.
    """
    shadowed: set[str] = set()
    for path in _test_files(repo_root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pattern in _MOCK_PATTERNS:
            for match in pattern.finditer(text):
                groups = [group for group in match.groups() if group]
                if not groups:
                    continue
                if len(groups) == 2:
                    # patch.object(module, "func")
                    shadowed.add(f"{groups[0].strip()}.{groups[1].strip()}")
                else:
                    shadowed.add(groups[0].strip())
    return shadowed


def _shadow_hit(dotted_module: str, function: str, shadowed: set[str]) -> bool:
    if function == "<module>":
        return False
    for target in shadowed:
        if not target.endswith("." + function):
            continue
        prefix = target[: -len(function) - 1]
        if prefix == dotted_module or dotted_module.endswith("." + prefix) or prefix.endswith("." + dotted_module):
            return True
    return False


# --------------------------------------------------------------------------------------
# main entry point
# --------------------------------------------------------------------------------------


_ENTRYPOINT_NAMES = frozenset({"main", "build_parser", "run", "entrypoint", "cli"})
_ENTRYPOINT_STATEMENTS = ("SystemExit", "sys.exit", "raise SystemExit")


def _is_trivial(candidate: "_Candidate") -> bool:
    """Reject edits that cannot represent a shippable bug.

    Two classes are filtered here instead of being reported:

    * **no-op arithmetic** — ``return 0`` -> ``return -(0)`` changes nothing a reviewer would
      call a regression, and it makes the report look padded.
    * **process plumbing** — a CLI entry point (``main``, ``build_parser``) and its
      ``raise SystemExit`` are not domain logic. No test is expected to probe them and no judge
      wants them in a kill matrix.

    Edits inside ``if __name__ == "__main__":`` are already skipped at collection time.
    """
    if candidate.operator == "negate_return" and candidate.new_text.startswith("-("):
        literal = candidate.new_text[2:-1].strip()
        try:
            if float(literal) == 0.0:
                return True
        except ValueError:
            pass  # an expression, not a literal: negating it is a real edit
    if candidate.function in _ENTRYPOINT_NAMES:
        # A CLI body still contains real logic (`if args.strict and "alert" in rows`), so only
        # the *return contract* of an entry point is excluded — its exit code and its parser.
        return candidate.operator in {"negate_return", "return_none", "guard_bypass"}
    if candidate.operator == "raise_to_pass" and any(
        marker in candidate.original for marker in _ENTRYPOINT_STATEMENTS
    ):
        return True
    return False


def _iter_sources(repo_root: Path, source_globs: tuple[str, ...], exclude_dirs: tuple[str, ...]) -> list[Path]:
    excluded = set(exclude_dirs)
    seen: set[Path] = set()
    paths: list[Path] = []
    for pattern in source_globs:
        for path in sorted(repo_root.glob(pattern)):
            if not path.is_file() or path.suffix != ".py":
                continue
            relative_parts = path.relative_to(repo_root).parts
            if any(part in excluded for part in relative_parts[:-1]):
                continue
            if path.name.startswith("test_") or path.name == "conftest.py":
                continue
            if path in seen:
                continue
            seen.add(path)
            paths.append(path)
    return sorted(paths)


def generate_mutants(
    repo_id: str,
    repo_root: Path,
    *,
    source_globs: tuple[str, ...] = ("**/*.py",),
    exclude_dirs: tuple[str, ...] = (
        "tests",
        "test",
        "venv",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "_work",
        ".git",
    ),
    max_per_function: int = 6,
    max_total: int = 60,
    only_lines: dict[str, set[int]] | None = None,
) -> list[Mutant]:
    """Generate every valid mutant for a repo, in a stable order.

    ``only_lines`` restricts mutation to specific line numbers per repo-relative posix path
    (``{"pkg/fees.py": {27, 31}}``). That is how ``scan --base`` breaks only the lines a pull
    request changed: the candidate must sit on a changed line.
    """
    repo_root = Path(repo_root)
    shadowed = detect_mock_shadowing(repo_root)
    mutants: list[Mutant] = []
    per_function: dict[tuple[str, str], int] = {}

    for path in _iter_sources(repo_root, source_globs, exclude_dirs):
        relpath = relpath_of(path, repo_root)
        in_scope = only_lines.get(relpath) if only_lines is not None else None
        if only_lines is not None and not in_scope:
            # Not touched by this diff: nothing here to review.
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        try:
            tree = ast.parse(source, filename=relpath)
        except SyntaxError:
            continue

        splicer = _Splicer(source)
        collector = _Collector(splicer)
        collector.visit(tree)
        candidates = sorted(collector.candidates, key=lambda c: c.sort_key())
        if not candidates:
            continue

        dotted_module = _module_name(relpath)
        counter = 0
        for candidate in candidates:
            if in_scope is not None and candidate.lineno not in in_scope:
                continue
            key = (relpath, candidate.function)
            if per_function.get(key, 0) >= max_per_function:
                continue
            if len(mutants) >= max_total:
                break
            mutated = splicer.replace(candidate.start, candidate.end, candidate.new_text)
            if mutated == source:
                continue
            try:
                ast.parse(mutated, filename=relpath)
            except SyntaxError:
                continue
            if _is_trivial(candidate):
                continue
            per_function[key] = per_function.get(key, 0) + 1
            operator = candidate.operator
            shadow = _shadow_hit(dotted_module, candidate.function, shadowed)
            # Mock shadowing is a property of the *test*, not of the edit. It is reported as a
            # MOCKED badge on the row plus `mock_shadowed` on the mutant; it never overrides the
            # operator's own fault class, or a sign flip would be filed under a test smell.
            fault_class = candidate.fault_class
            mutants.append(
                Mutant(
                    id=f"{repo_id}::{relpath}::{candidate.function}::{operator}::{counter}",
                    repo_id=repo_id,
                    relpath=relpath,
                    operator=operator,
                    fault_class=fault_class,
                    function=candidate.function,
                    line=candidate.lineno,
                    source=mutated,
                    diff=unified_diff(source, mutated, relpath=relpath),
                    description=candidate.description,
                    mock_shadowed=shadow,
                )
            )
            counter += 1
        if len(mutants) >= max_total:
            break

    # The report must never claim a fault class it does not own.
    for mutant in mutants:
        assert mutant.fault_class in FAULT_CLASSES, mutant.fault_class
        assert mutant.fault_class != "doc_metric_drift", mutant.id
    return mutants
