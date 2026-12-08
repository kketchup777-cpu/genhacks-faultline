"""README/documentation claim extraction and cross-checking.

The second half of the false-green problem: a PR description is prose, so nothing compiles
it. ``Late fees are capped at $250`` stays true-looking while the constant says ``25.00``.

This module extracts seven kinds of checkable claim from ``README.md`` and module docstrings
and then *checks them against the code or against real execution*. Three outcomes only:

* ``verified``     — the code or an executed example agrees with the sentence,
* ``drift``        — the code disagrees; the sentence is wrong (evidence points at the line),
* ``unverifiable`` — no honest check could be built. Never guessed as verified.

The bias is deliberate: a false ``drift`` is as bad as a missed one, so when the target is
ambiguous the claim is reported as unverifiable with the reason stated.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from faultline.util import SKIP_DIR_NAMES, child_env, python_executable

CLAIM_KINDS: tuple[str, ...] = (
    "numeric_cap",
    "percent",
    "threshold_direction",
    "cli_flag",
    "doctest_example",
    "raise_guarantee",
    "retry_count",
)


@dataclass
class Claim:
    claim_id: str
    kind: str
    status: str
    text: str
    claimed: str
    actual: str
    evidence: str
    why: str

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------------------
# source scanning
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Constant:
    name: str
    value: float | str
    relpath: str
    lineno: int
    scope: str

    def where(self) -> str:
        return f"{self.relpath}:{self.lineno}"

    def render(self) -> str:
        if _numeric(self.value) is not None and self.value == int(self.value):
            return f"{self.name} = {int(self.value)}"
        return f"{self.name} = {self.value}"


@dataclass(frozen=True)
class _Comparison:
    relpath: str
    lineno: int
    function: str
    operator: str
    literal: float
    other: str
    action: str
    # True when the comparison guards an early exit, so the *fall-through* path runs when the
    # test is false. "if days <= 90: return 'dunning'" therefore means >90 is the last band.
    guard_return: bool = False

    def where(self) -> str:
        return f"{self.relpath}:{self.lineno}"

    def render(self) -> str:
        finite = _numeric(self.literal)
        number = int(finite) if finite is not None and finite == int(finite) else self.literal
        return f"{self.function}(): `{self.other} {self.operator} {number}`"


@dataclass(frozen=True)
class _RaiseSite:
    relpath: str
    lineno: int
    function: str
    exception: str

    def where(self) -> str:
        return f"{self.relpath}:{self.lineno}"


@dataclass(frozen=True)
class _Flag:
    flag: str
    relpath: str
    lineno: int

    def where(self) -> str:
        return f"{self.relpath}:{self.lineno}"


@dataclass(frozen=True)
class _DocBlock:
    """One docstring (module, class, or function) with enough context to execute examples."""

    relpath: str
    dotted: str
    source: str
    docstring: str
    docstring_line: int


@dataclass
class _Scan:
    files: set[str]
    constants: list[_Constant]
    comparisons: list[_Comparison]
    raises: list[_RaiseSite]
    flags: list[_Flag]
    modules: list[_DocBlock]
    functions: dict[str, list[str]]

    def module_for_example(self, expression: str) -> _DocBlock | None:
        """Pick the only module that defines the callable an example calls."""
        match = re.match(r"\s*(?:[A-Za-z_][\w]*\.)*([A-Za-z_][\w]*)\s*\(", expression)
        if not match:
            return None
        called = match.group(1)
        relpaths = self.functions.get(called) or []
        unique = sorted(set(relpaths))
        if len(unique) != 1:
            return None
        relpath = unique[0]
        for block in self.modules:
            if block.relpath == relpath and block.docstring is not None:
                return block
        return None

    def constant_named(self, name: str, relpath: str) -> _Constant | None:
        for constant in self.constants:
            if constant.name == name and constant.relpath == relpath:
                return constant
        return None

    def default_named(self, function: str, name: str, relpath: str) -> float | None:
        for site in self.comparisons:
            if site.relpath == relpath and site.operator == "=" and site.function == function and site.other == name:
                return site.literal
        return None


_ACTION_WORDS = {
    "raise": ("raise", "error", "refuse", "reject", "abort", "fail"),
    "return": ("return", "skip", "drop", "clamp", "cap", "deny", "block"),
}


def _action_of(body: list[ast.stmt]) -> str:
    for stmt in body:
        if isinstance(stmt, ast.Raise):
            return "raise"
        if isinstance(stmt, ast.Return):
            try:
                return "return " + ast.unparse(stmt.value)[:40] if stmt.value else "return"
            except Exception:  # pragma: no cover - ast.unparse is stable on 3.11+
                return "return"
        if isinstance(stmt, ast.If):
            nested = _action_of(stmt.body)
            if nested:
                return nested
    return ""


def _source_files(repo_root: Path) -> Iterator[Path]:
    """A nested Faultline manifest starts an independent scan, including its own imports."""
    for directory, dirs, files in os.walk(repo_root):
        if Path(directory) != repo_root and "faultline.json" in files:
            dirs.clear()
            continue
        dirs[:] = [name for name in dirs if name not in SKIP_DIR_NAMES and name not in {"tests", "test"}]
        for name in files:
            if name.endswith(".py") and not name.startswith("test_") and name != "conftest.py":
                yield Path(directory) / name


def _scan_package(repo_root: Path) -> _Scan:
    constants: list[_Constant] = []
    comparisons: list[_Comparison] = []
    raises: list[_RaiseSite] = []
    flags: list[_Flag] = []
    modules: list[_DocBlock] = []
    functions: dict[str, list[str]] = {}

    files: set[str] = set()
    for path in sorted(_source_files(repo_root)):
        relpath = path.relative_to(repo_root).as_posix()
        files.add(relpath)
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        dotted = relpath[:-3].replace("/", ".") if relpath.endswith(".py") else relpath
        if dotted.endswith(".__init__"):
            dotted = dotted[: -len(".__init__")]
        for node in [tree, *[child for child in ast.walk(tree) if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]]:
            body = getattr(node, "body", [])
            if not body:
                continue
            first = body[0]
            if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)):
                continue
            if not isinstance(first.value.value, str):
                continue
            modules.append(_DocBlock(relpath, dotted, source, first.value.value, first.lineno))

        _visit(
            tree,
            relpath=relpath,
            constants=constants,
            comparisons=comparisons,
            raises=raises,
            flags=flags,
            functions=functions,
        )
    return _Scan(files, constants, comparisons, raises, flags, modules, functions)


def _visit(
    tree: ast.Module,
    *,
    relpath: str,
    constants: list[_Constant],
    comparisons: list[_Comparison],
    raises: list[_RaiseSite],
    flags: list[_Flag],
    functions: dict[str, list[str]],
) -> None:
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if value is None:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and isinstance(value, ast.Constant):
                    if isinstance(value.value, (int, float)) and not isinstance(value.value, bool):
                        constants.append(
                            _Constant(target.id, float(value.value), relpath, node.lineno, "<module>")
                        )
                    elif isinstance(value.value, str):
                        constants.append(
                            _Constant(target.id, value.value, relpath, node.lineno, "<module>")
                        )
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.setdefault(node.name, []).append(relpath)
            _visit_function(node, relpath, comparisons, raises, flags, functions, constants)
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.setdefault(child.name, []).append(relpath)
                    _visit_function(child, relpath, comparisons, raises, flags, functions, constants)


def _visit_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    relpath: str,
    comparisons: list[_Comparison],
    raises: list[_RaiseSite],
    flags: list[_Flag],
    functions: dict[str, list[str]],
    constants: list[_Constant],
) -> None:
    # Defaults are configuration too: `def retry(attempts=3)` is a documented promise.
    for default in node.args.defaults:
        if isinstance(default, ast.Constant) and isinstance(default.value, (int, float)) and not isinstance(default.value, bool):
            arg_names = [arg.arg for arg in node.args.args][-1:] or ["<arg>"]
            name = arg_names[0]
            comparisons.append(
                _Comparison(
                    relpath=relpath,
                    lineno=node.lineno,
                    function=node.name,
                    operator="=",
                    literal=float(default.value),
                    other=name,
                    action="default",
                )
            )
    guard_tests: set[int] = set()
    for child in ast.walk(node):
        if (
            isinstance(child, ast.If)
            and isinstance(child.test, ast.Compare)
            and len(child.test.ops) == 1
            and _terminates(child.body)
        ):
            guard_tests.add(id(child.test))

    for child in ast.walk(node):
        if isinstance(child, ast.Compare) and len(child.ops) == 1:
            op = child.ops[0]
            symbol = {
                ast.Lt: "<",
                ast.Gt: ">",
                ast.LtE: "<=",
                ast.GtE: ">=",
                ast.Eq: "==",
                ast.NotEq: "!=",
            }.get(type(op))
            if symbol is None:
                continue
            literal: float | None = None
            other = ""
            for left, right in ((child.left, child.comparators[0]), (child.comparators[0], child.left)):
                if isinstance(left, ast.Constant) and isinstance(left.value, (int, float)) and not isinstance(left.value, bool):
                    try:
                        literal = float(left.value)
                        other = ast.unparse(right)[:40]
                    except Exception:  # pragma: no cover
                        continue
                    break
            if literal is None:
                # `wind > MAX_WIND` compares against a named constant, which is the *better*
                # way to write it. Resolve the name so a documented number still matches.
                resolved = None
                for candidate_left, candidate_right in (
                    (child.left, child.comparators[0]),
                    (child.comparators[0], child.left),
                ):
                    if isinstance(candidate_left, ast.Name):
                        constant = next(
                            (item for item in constants if item.name == candidate_left.id), None
                        )
                        if constant is not None and isinstance(constant.value, float):
                            try:
                                other = ast.unparse(candidate_right)[:40]
                            except Exception:  # pragma: no cover
                                continue
                            resolved = constant.value
                            break
                if resolved is None:
                    continue
                literal = float(resolved)
            # The action of the branch tells us what the comparison protects.
            parent_body: list[ast.stmt] = []
            for owner in ast.walk(node):
                for field_name in ("body", "orelse"):
                    block = getattr(owner, field_name, None)
                    if isinstance(block, list) and child in _owning_tests(owner, field_name):
                        parent_body = block
            comparisons.append(
                _Comparison(
                    relpath=relpath,
                    lineno=child.lineno,
                    function=node.name,
                    operator=symbol,
                    literal=literal,
                    other=other,
                    action=_action_of(parent_body) if parent_body else "",
                    guard_return=id(child) in guard_tests,
                )
            )
        if isinstance(child, ast.Raise):
            exception = ""
            if isinstance(child.exc, ast.Call):
                func = child.exc.func
                exception = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            elif isinstance(child.exc, ast.Name):
                exception = child.exc.id
            raises.append(_RaiseSite(relpath, child.lineno, node.name, exception or "Exception"))
        if isinstance(child, ast.Call):
            func = child.func
            attr = getattr(func, "attr", "")
            if attr == "add_argument" and child.args:
                for arg in child.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("-"):
                        flags.append(_Flag(arg.value, relpath, child.lineno))


def _terminates(body: list[ast.stmt]) -> bool:
    """True when a statement block cannot fall through (ends in return/raise/continue/break)."""
    for stmt in reversed(body):
        if isinstance(stmt, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(stmt, ast.If):
            return _terminates(stmt.body) and _terminates(stmt.orelse or [])
        return False
    return False


def _owning_tests(owner: ast.AST, field_name: str) -> list[ast.stmt]:
    """Return the test expressions of ``if`` statements in the given body field."""
    block = getattr(owner, field_name, None)
    if not isinstance(block, list):
        return []
    return [stmt.test for stmt in block if isinstance(stmt, (ast.If, ast.While))]


# --------------------------------------------------------------------------------------
# claim extraction
# --------------------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?:])\s+(?=[A-Z`*\"(])")

_CAP_RE = re.compile(
    r"(?:capped?|cap|limited?|limit|maximum|max|no more than|at most|never exceeds?|ceiling)"
    r"[^.\n]{0,40}?(?:\*\*)?\$\s?([\d,]+(?:\.\d+)?)(?:\*\*)?",
    re.IGNORECASE,
)
_CAP_ALT_RE = re.compile(
    r"(?:capped?|ceiling|no more than|at most|never exceeds?)"
    r"[^.\n]{0,30}?`?\b([\d,]+(?:\.\d+)?)\b`?",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"\b([\d]+(?:\.\d+)?)\s?%")
_PERCENT_CONTEXT = re.compile(
    r"(?:reduc|improv|fewer|less|lower|cut|sav|dedupe|dedup|faster|drop|increas|higher|yield"
    r"|takes?|off|discount|tax|interest|fee|rate|overhead|margin|uplift|surcharge|rebate)",
    re.IGNORECASE,
)
# Word boundaries matter: "overdue" must not be read as the comparator "over".
_DIRECTION_RE = re.compile(
    r"\b(above|below|under|over|greater than|more than|exceeds?|less than|fewer than)\b"
    r"[^.\n]{0,25}?"
    r"(?:\*\*)?\b([\d]+(?:\.\d+)?)\b(?:\*\*)?",
    re.IGNORECASE,
)
_FLAG_RE = re.compile(r"`[^`]*?(--[a-z][a-z0-9-]*)\b[^`]*?`|\B(--[a-z][a-z0-9-]*)\b")
_RETRY_RE = re.compile(
    r"(?:up to|at most|maximum of|max(?:imum)?)\s+\**([\d]+)\**\s+(?:attempts?|tries|retries)",
    re.IGNORECASE,
)
# Sentences that describe the test suite rather than a promise about runtime behaviour.
_TEST_TALK_RE = re.compile(
    r"\b(?:tests?|tested|asserts?|assertions?|boundaries at|covered|coverage|pinned by)\b",
    re.IGNORECASE,
)
_RAISE_RE = re.compile(
    r"(?:raises?|throws?|refuses?[^.\n]{0,40}?)\s*`?(?:raises?\s*)?`?([A-Z][A-Za-z]*(?:Error|Exception))`?",
)
_DOCTEST_RE = re.compile(r"^\s*>>>\s?(.*)$")

# Mask only attributed quotations. Backticks around a number, flag or command in a
# direct promise are Markdown formatting, not grounds for dropping the claim.
_QUOTED_MENTION_RE = re.compile(
    r"\b(?:claims?|promises?|says?|states?|quotes?|against)\s*:?\s*\*{0,2}"
    r"(?P<q>``|`|\"|')(?:(?!(?P=q)).)+(?P=q)\*{0,2}", re.IGNORECASE,
)
# A complete quoted sentence followed by commentary about the wording is a mention.
# This also covers a quote without an attribution before it.
_QUOTED_SUBJECT_RE = re.compile(
    r"(?P<q>``|`|\")(?:(?!(?P=q)).)+(?P=q)\s+"
    r"(?=(?:stays?|sounds?|reads?|is (?:checked|compared|quoted))\b)", re.IGNORECASE,
)
_DIFF_HEADER_RE = re.compile(r"^(?:diff --git |--- (?:a/|/dev/null)|\+\+\+ (?:b/|/dev/null)|@@ -\d)")
_PYTHON_CLI_RE = re.compile(r"\bpython(?:\d+(?:\.\d+)*)?\s+(?:-m\s+([\w.]+)|(?:\./)?([\w./-]+\.py))\b")
_SOURCE_REF_RE = re.compile(r"`([\w./-]+\.py)`")


def _claim_prose(line: str) -> str:
    # Preserve offsets so sentence splitting can ignore punctuation inside mentioned text.
    def blank(match: re.Match[str]) -> str:
        return "_" * len(match[0])

    return _QUOTED_SUBJECT_RE.sub(blank, _QUOTED_MENTION_RE.sub(blank, line))


def _sentences(line: str) -> list[str]:
    line = line.strip()
    if not line or _DIFF_HEADER_RE.match(line):
        return []
    parts = []
    start = 0
    for boundary in _SENTENCE_SPLIT.finditer(_claim_prose(line)):
        parts.append(line[start:boundary.start()])
        start = boundary.end()
    return [*parts, line[start:]]


def _readme_doctests(repo_root: Path) -> list[tuple[int, str, str]]:
    """``>>>`` examples inside README fenced blocks: (lineno, expression, expected)."""
    out: list[tuple[int, str, str]] = []
    for name in ("README.md", "README.rst", "README"):
        path = repo_root / name
        if not path.exists():
            continue
        in_fence = False
        pending: tuple[int, str, list[str]] | None = None

        def flush() -> None:
            nonlocal pending
            if pending is not None:
                lineno, expression, expected = pending
                out.append((lineno, expression, " ".join(expected).strip()))
                pending = None

        for lineno, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            stripped = raw.strip()
            if stripped.startswith("```"):
                flush()
                in_fence = not in_fence
                continue
            if not in_fence:
                continue
            match = _DOCTEST_RE.match(raw)
            if match:
                flush()
                pending = (lineno, match.group(1).strip(), [])
            elif pending is not None:
                if not stripped:
                    flush()
                else:
                    pending[2].append(stripped)
        flush()
        break
    return out


def _readme_sentences(repo_root: Path) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    readme = None
    for name in ("README.md", "README.rst", "README.txt", "README"):
        candidate = repo_root / name
        if candidate.exists():
            readme = candidate
            break
    if readme is None:
        return out
    text = readme.read_text(encoding="utf-8", errors="replace")
    in_fence = False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not stripped or stripped.startswith(("<", "|", "![", "[!", "#", ">", "---", "===") ):
            continue
        for sentence in _sentences(stripped):
            out.append((lineno, sentence))
    return out


def _docstring_sentences(scan: _Scan) -> list[tuple[str, int, str, _DocBlock]]:
    out: list[tuple[str, int, str, _DocBlock]] = []
    for module in scan.modules:
        if not module.docstring:
            continue
        in_diff = False
        for offset, raw in enumerate(module.docstring.splitlines()):
            stripped = raw.strip()
            if _DIFF_HEADER_RE.match(stripped):
                in_diff = True
            if not stripped:
                in_diff = False
            if in_diff:
                continue
            if not stripped or _DOCTEST_RE.match(stripped):
                continue
            for sentence in _sentences(stripped):
                out.append((module.relpath, module.docstring_line + offset, sentence, module))
    return out


def _doctest_examples(scan: _Scan) -> list[tuple[str, int, str, str, _DocBlock]]:
    """(relpath, lineno, expression, expected, module) for every ``>>>`` example."""
    out: list[tuple[str, int, str, str, _DocBlock]] = []
    for module in scan.modules:
        if not module.docstring:
            continue
        lines = module.docstring.splitlines()
        index = 0
        while index < len(lines):
            match = _DOCTEST_RE.match(lines[index])
            if not match:
                index += 1
                continue
            expression = match.group(1).strip()
            expected: list[str] = []
            cursor = index + 1
            while cursor < len(lines) and not _DOCTEST_RE.match(lines[cursor]):
                candidate = lines[cursor].strip()
                if not candidate:
                    # A blank line ends the example; prose after it is not output.
                    break
                expected.append(candidate)
                cursor += 1
            out.append(
                (
                    module.relpath,
                    module.docstring_line + index,
                    expression,
                    " ".join(expected).strip(),
                    module,
                )
            )
            index = cursor
    return out


# --------------------------------------------------------------------------------------
# matching helpers
# --------------------------------------------------------------------------------------

_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "of", "to", "and", "or", "in", "on", "at", "by", "for",
        "with", "this", "that", "it", "its", "be", "will", "we", "our", "all", "any", "per",
        "from", "as", "up", "no", "not", "than", "then", "when", "which", "use", "used", "uses",
    }
)


def _stem(word: str) -> str:
    """Crude but deterministic stemming: fees->fee, capped->cap, limiting->limit."""
    for suffix, minimum in (("ing", 6), ("ed", 5), ("es", 4), ("s", 3)):
        if len(word) >= minimum + 1 and word.endswith(suffix):
            stem = word[: -len(suffix)]
            # "capped" -> "capp": collapse the doubled consonant left behind.
            if len(stem) > 2 and stem[-1] == stem[-2] and stem[-1] not in "aeiou":
                stem = stem[:-1]
            return stem
    return word


def _tokens(text: str) -> set[str]:
    """Content words plus their stems, so *fees* in a sentence matches FEE_CAP."""
    words = re.findall(r"[a-z]{3,}", text.lower())
    stems: set[str] = set()
    for word in words:
        if word in _STOPWORDS:
            continue
        stems.add(word)
        stems.add(_stem(word))
    return stems


# Words a sentence uses to *talk about* a limit rather than to name its subject.
_LIMIT_WORDS = frozenset(
    {
        "cap", "capped", "maximum", "max", "limit", "limited", "ceiling", "bound", "bounded",
        "total", "amount", "value", "cost", "charge", "charges", "price", "budget", "spend",
        "saving", "savings", "result", "results", "number", "numbers", "score", "scores",
        "threshold", "case", "cases", "each", "single",
    }
)


def _name_tokens(name: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name.replace("_", " "))
    return _tokens(spaced)


def _affinity(name: str, sentence: str, *, ignore: frozenset[str] = frozenset()) -> int:
    """How many words the constant's name shares with the sentence (morphology-tolerant).

    ``FEE_CAP`` against "Late fees are capped at $250" scores 2: ``fee``~``fees`` and
    ``cap``~``capped``. One shared word is enough evidence; zero means the sentence is
    talking about something else.
    """
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name.replace("_", " "))
    name_words = {
        word
        for word in re.findall(r"[a-z]{3,}", spaced.lower())
        if word not in _STOPWORDS
    }
    sentence_stems = _tokens(sentence) - ignore
    hits = 0
    for word in name_words:
        stem = _stem(word)
        if word in sentence_stems or stem in sentence_stems or word in _tokens(sentence) - ignore:
            hits += 1
    return hits


def _is_cap_name(name: str) -> bool:
    return bool(re.search(r"(CAP|MAX|CEILING|LIMIT|BOUND|TOP)", name.upper()))


def _is_rate_name(name: str) -> bool:
    return bool(
        re.search(
            r"(RATE|PCT|PERCENT|RATIO|SHARE|DEDUPE|REDUCTION|YIELD|DISCOUNT|MARKUP|SURCHARGE)",
            name.upper(),
        )
    )


def _is_attempt_name(name: str) -> bool:
    return bool(re.search(r"(ATTEMPT|RETR|TRIES|TRIAL)", name.upper()))


def _numeric(value: object) -> float | None:
    """``value`` as a float, or None when it is not a number we can compare.

    Constants are collected from *somebody else's* source, so ``MAX_TOKENS = "escaped"`` or
    ``LIMIT = None`` is normal input, not an error. bool is rejected explicitly: it passes
    isinstance(int) and would quietly compare as 0/1 against a documented limit.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    # `1e309` is a valid float literal and parses to infinity; `int(inf)` raises OverflowError,
    # and a NaN compares false against everything, so neither can be a documented limit.
    if not math.isfinite(number):
        return None
    return number


def _numeric_constants(constants: list[_Constant]) -> list[_Constant]:
    """The subset whose value can be compared numerically. Everything else is a name only."""
    return [constant for constant in constants if _numeric(constant.value) is not None]


def _fmt_number(value: float) -> str:
    number = _numeric(value)
    if number is None:
        return str(value)
    if number == int(number):
        return str(int(number))
    return f"{number:g}"


def _clean_number(raw: str) -> float:
    return float(raw.replace(",", "").replace("$", "").strip())


def _judge_cap(sentence: str, claimed: float, scan: _Scan) -> tuple[str, str, str]:
    named = [constant for constant in scan.constants if _is_cap_name(constant.name)]
    caps = _numeric_constants(named)
    if not caps:
        if named:
            # A cap-shaped name holding a string is not something to compare against, and it is
            # not "missing" either. Say which one it was so the reader is not left guessing.
            return (
                "unverifiable",
                f"{named[0].name} is not a number",
                f"{named[0].where()} — {named[0].render()} cannot be compared with the claimed limit",
            )
        return (
            "unverifiable",
            "no cap-like constant",
            "the README states a limit but no CAP/MAX/CEILING constant exists to compare against",
        )
    ranked = sorted(
        caps,
        key=lambda constant: (
            -_affinity(constant.name, sentence, ignore=_LIMIT_WORDS),
            abs(_numeric(constant.value) - claimed),
        ),
    )
    best = ranked[0]
    if _affinity(best.name, sentence, ignore=_LIMIT_WORDS) == 0 and len(caps) > 1:
        return (
            "unverifiable",
            f"{len(caps)} candidate constants",
            "several cap constants exist and none of them shares a word with the sentence",
        )
    value = _numeric(best.value)
    if abs(value - claimed) <= max(0.005, claimed * 0.0005):
        return ("verified", best.render(), f"{best.where()} — {best.render()}")
    return (
        "drift",
        best.render(),
        f"{best.where()} — {best.render()} (claimed {_fmt_number(claimed)})",
    )


def _judge_percent(sentence: str, claimed: float, scan: _Scan) -> tuple[str, str, str]:
    rates = [constant for constant in scan.constants if _is_rate_name(constant.name)]
    numeric = _numeric_constants(rates)
    if not numeric:
        return (
            "unverifiable",
            "no rate constant",
            "the README states a percentage but no RATE/PCT/DEDUPE constant exists to recompute it",
        )
    # A rate of 0.87 means 87%; a rate of 87 also means 87%.
    def percent_of(constant: _Constant) -> float:
        value = _numeric(constant.value)
        assert value is not None  # _numeric_constants above already guarantees this
        return value * 100.0 if value <= 1.0 else value

    ranked = sorted(
        numeric,
        key=lambda constant: (-_affinity(constant.name, sentence), abs(percent_of(constant) - claimed)),
    )
    best = ranked[0]
    if _affinity(best.name, sentence) == 0 and len(numeric) > 1:
        return (
            "unverifiable",
            f"{len(numeric)} candidate constants",
            "several rate constants exist and none shares a word with the sentence",
        )
    actual_percent = percent_of(best)
    if abs(actual_percent - claimed) <= 0.5:
        return ("verified", f"{_fmt_number(round(actual_percent, 2))}% — {best.render()}", f"{best.where()} — {best.render()}")
    return (
        "drift",
        f"{_fmt_number(round(actual_percent, 2))}% — {best.render()}",
        f"{best.where()} — {best.render()} means {_fmt_number(round(actual_percent, 2))}%, claimed {_fmt_number(claimed)}%",
    )


_DIRECTION_WORDS = {
    "above": (">", ">="),
    "over": (">", ">="),
    "greater": (">", ">="),
    "more": (">", ">="),
    "exceed": (">", ">="),
    "below": ("<", "<="),
    "under": ("<", "<="),
    "less": ("<", "<="),
    "fewer": ("<", "<="),
}


def _judge_direction(sentence: str, word: str, claimed: float, scan: _Scan) -> tuple[str, str, str]:
    expected = _DIRECTION_WORDS.get(word.lower().split()[0], ())
    if not expected:
        return ("unverifiable", "", "the comparison direction is ambiguous")
    # When docs name a script, an unrelated module cannot confirm or contradict it.
    sources = set(_SOURCE_REF_RE.findall(sentence))
    comparisons = [site for site in scan.comparisons if not sources or site.relpath in sources]
    hits = [site for site in comparisons if abs(site.literal - claimed) < 1e-9 and site.operator != "="]
    resolved_hits: list[_Comparison] = []
    for site in comparisons:
        if site.operator == "=" or not site.other.isidentifier():
            continue
        value = scan.default_named(site.function, site.other, site.relpath)
        if value is None:
            constant = scan.constant_named(site.other, site.relpath)
            value = float(constant.value) if constant and isinstance(constant.value, float) else None
        if value is not None and abs(value - claimed) < 1e-9:
            resolved_hits.append(site)
    if not hits and not resolved_hits:
        defaults = [site for site in comparisons if site.operator == "=" and abs(site.literal - claimed) < 1e-9]
        if defaults:
            return ("verified", defaults[0].render(), f"{defaults[0].where()} — default argument {defaults[0].render()}")
        if sources:
            return ("unverifiable", "no matching literal comparison", f"no direct comparison with {_fmt_number(claimed)} in {', '.join(sorted(sources))}; the threshold may be data-driven")
        return (
            "drift",
            f"no comparison against {_fmt_number(claimed)}",
            f"the README describes a {_fmt_number(claimed)} boundary but no comparison in the code uses that value",
        )
    hits = hits + resolved_hits
    directional = [site for site in hits if site.operator in expected]
    ranked = sorted(
        hits,
        key=lambda site: (-_affinity(site.function, sentence), 0 if site.operator in expected else 1),
    )
    if directional:
        best = sorted(directional, key=lambda site: -_affinity(site.function, sentence))[0]
        return ("verified", best.render(), f"{best.where()} — {best.render()}")

    # "above 90" is also implemented honestly by `if days <= 90: ... early return`, because the
    # code after that guard only runs for values above 90. Accept that shape explicitly.
    complement = {"<": (">", ">="), ">": ("<", "<="), "<=": (">",), ">=": ("<",)}
    opposite = [site for site in hits if site.operator in complement and site.guard_return]
    for site in opposite:
        if set(complement.get(site.operator, ())) & set(expected):
            return (
                "verified",
                f"{site.render()} (guard) → falls through above {_fmt_number(claimed)}",
                f"{site.where()} — `{site.other} {site.operator} {_fmt_number(claimed)}` returns "
                f"early, so the remaining path is the one the README describes",
            )

    best = ranked[0]
    return (
        "drift",
        best.render(),
        f"{best.where()} — {best.render()} runs the opposite way from '{word}'",
    )


def _judge_flag(sentence: str, flag: str, scan: _Scan) -> tuple[str, str, str]:
    command = _PYTHON_CLI_RE.search(sentence.partition(flag)[0])
    candidates = scan.flags
    if command:
        module, script = command.groups()
        if module:
            stem = module.replace(".", "/")
            paths = {stem + ".py", stem + "/__main__.py"}
            if not paths & scan.files:
                package = stem.split("/")[0] + "/"
                if any(path.startswith(package) for path in scan.files):
                    return ("drift", "module not found", f"no local module `{module}` to accept `{flag}`")
                return ("unverifiable", "module outside scan", f"cannot check `{module}` for `{flag}`")
        else:
            paths = {script}
        candidates = [known for known in candidates if known.relpath in paths]
    for known in candidates:
        if known.flag == flag:
            return ("verified", f"{flag} defined", f"{known.where()} — argparse defines `{flag}`")
    if not candidates or command is None:
        return ("unverifiable", "no matching option parser", f"no identified argparse parser for the command can confirm `{flag}`")
    return (
        "drift",
        "flag not defined",
        f"no argparse definition of `{flag}` in the scanned command",
    )


def _judge_retry(sentence: str, claimed: float, scan: _Scan) -> tuple[str, str, str]:
    named = [constant for constant in scan.constants if _is_attempt_name(constant.name)]
    candidates = _numeric_constants(named)
    defaults = [site for site in scan.comparisons if site.operator == "=" and _is_attempt_name(site.other)]
    if not candidates and not defaults and named:
        return (
            "unverifiable",
            f"{named[0].name} is not a number",
            f"{named[0].where()} — {named[0].render()} cannot be compared with the claimed count",
        )
    if not candidates and not defaults:
        return (
            "unverifiable",
            "no attempt constant",
            "the README states a retry count but no MAX_ATTEMPTS/RETRIES constant exists",
        )
    if candidates:
        best = sorted(candidates, key=lambda constant: -_affinity(constant.name, sentence))[0]
        actual = _numeric(best.value)
        if abs(actual - claimed) < 1e-9:
            return ("verified", best.render(), f"{best.where()} — {best.render()}")
        return ("drift", best.render(), f"{best.where()} — {best.render()} (claimed {_fmt_number(claimed)})")
    best_default = defaults[0]
    actual = best_default.literal
    if abs(actual - claimed) < 1e-9:
        return ("verified", best_default.render(), f"{best_default.where()} — {best_default.render()}")
    return ("drift", best_default.render(), f"{best_default.where()} — {best_default.render()} (claimed {_fmt_number(claimed)})")


def _subclasses_of(scan: _Scan, base: str) -> set[str]:
    """Exception classes in the package that inherit from ``base`` (so raising them satisfies it)."""
    found: set[str] = {base}
    for module in scan.modules:
        try:
            tree = ast.parse(module.source)
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for parent in node.bases:
                name = parent.id if isinstance(parent, ast.Name) else getattr(parent, "attr", "")
                if name in found:
                    found.add(node.name)
    return found


def _judge_raise(sentence: str, exception: str, scan: _Scan) -> tuple[str, str, str]:
    acceptable = _subclasses_of(scan, exception)
    sites = [site for site in scan.raises if site.exception in acceptable]
    if not sites:
        return (
            "drift",
            f"no `raise {exception}`",
            f"the README promises `{exception}` but the package never raises it",
        )
    best = sorted(sites, key=lambda site: -_affinity(site.function, sentence))[0]
    raised = best.exception
    detail = f"`{best.function}()` raises `{raised}`"
    if raised != exception:
        detail += f", a subclass of `{exception}`"
    return ("verified", f"raise {raised}", f"{best.where()} — {detail}")


def _run_doctest(repo_root: Path, module: _DocBlock, expression: str) -> tuple[str, str]:
    script = r"""
import contextlib, importlib, io, sys
root, module_name, expression = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, root)
try:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        module = importlib.import_module(module_name)
except BaseException as error:
    print("__IMPORT_ERROR__ " + f"{type(error).__name__}: {error}")
    raise SystemExit(0)
namespace = dict(vars(module))
try:
    compiled = compile(expression, "<doctest>", "eval")
except SyntaxError:
    try:
        exec(compile(expression, "<doctest>", "exec"), namespace)
        print("__NO_OUTPUT__")
    except BaseException as error:
        tag = "__IMPORT_ERROR__ " if isinstance(error, ImportError) else "__ERROR__ "
        print(tag + f"{type(error).__name__}: {error}")
    raise SystemExit(0)
try:
    value = eval(compiled, namespace)
except BaseException as error:
    tag = "__IMPORT_ERROR__ " if isinstance(error, ImportError) else "__ERROR__ "
    print(tag + f"{type(error).__name__}: {error}")
    raise SystemExit(0)
print(repr(value))
"""
    try:
        completed = subprocess.run(
            [python_executable(), "-c", script, str(repo_root), module.dotted, expression],
            cwd=str(repo_root),
            env=child_env(repo_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=20,
            text=True,
            errors="replace",
        )
    except (subprocess.TimeoutExpired, OSError) as error:
        return "unverifiable", f"could not run: {error}"
    output = completed.stdout.strip()
    if completed.returncode:
        return "unverifiable", f"interpreter exited with {completed.returncode}"
    if output.startswith("__IMPORT_ERROR__"):
        return "unverifiable", output[len("__IMPORT_ERROR__ ") :]
    if output.startswith("__ERROR__"):
        return "drift", output[len("__ERROR__ ") :]
    if output == "__NO_OUTPUT__":
        return "drift", "the example produced no value"
    return "ran", output


def _judge_doctest(repo_root: Path, module: _DocBlock, expression: str, expected: str) -> tuple[str, str, str]:
    status, output = _run_doctest(repo_root, module, expression)
    if status != "ran":
        reason = "could not run" if status == "unverifiable" else "fails"
        return (status, output[:120], f"{module.relpath} — `>>> {expression}` {reason}: {output[:120]}")
    normalised_expected = " ".join(expected.split()).replace('"', "'")
    normalised_actual = " ".join(output.split()).replace('"', "'")
    if not normalised_expected:
        return ("verified", normalised_actual[:120], f"{module.relpath} — `>>> {expression}` ran and returned {normalised_actual[:80]}")
    if normalised_actual == normalised_expected:
        return ("verified", normalised_actual[:120], f"{module.relpath} — `>>> {expression}` → {normalised_actual[:80]}")
    return (
        "drift",
        normalised_actual[:120],
        f"{module.relpath} — `>>> {expression}` returns {normalised_actual[:60]}, documented {normalised_expected[:60]}",
    )


# --------------------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------------------


def extract_claims(repo_root: Path) -> list[Claim]:
    """Every checkable claim found in README.md and module docstrings."""
    repo_root = Path(repo_root)
    scan = _scan_package(repo_root)
    claims: list[Claim] = []
    counter = {"n": 0}

    def add(kind: str, text: str, claimed: str, verdict: tuple[str, str, str]) -> None:
        status, actual, evidence = verdict
        counter["n"] += 1
        claims.append(
            Claim(
                claim_id=f"c{counter['n']}",
                kind=kind,
                status=status,
                text=text.strip(),
                claimed=claimed,
                actual=actual,
                evidence=evidence,
                why=_explain(kind, status, claimed, actual, text),
            )
        )

    sources: list[tuple[str, str, int]] = [(text, "readme", lineno) for lineno, text in _readme_sentences(repo_root)]
    for relpath, lineno, text, _module in _docstring_sentences(scan):
        sources.append((text, relpath, lineno))

    for sentence, origin, _lineno in sources:
        handled: set[str] = set()
        # A sentence that promises an error, or that lists test coverage, is not a cap claim —
        # reading it as one manufactures drift out of an honest sentence.
        prose = _claim_prose(sentence)
        cap_eligible = not (_RAISE_RE.search(prose) or _TEST_TALK_RE.search(prose))
        cap = (_CAP_RE.search(prose) or _CAP_ALT_RE.search(prose)) if cap_eligible else None
        if cap:
            claimed_value = _clean_number(cap.group(1))
            handled.add(sentence)
            add("numeric_cap", sentence, cap.group(0).strip(), _judge_cap(prose, claimed_value, scan))
        percent = _PERCENT_RE.search(prose)
        if percent and _PERCENT_CONTEXT.search(prose):
            handled.add(sentence)
            add(
                "percent",
                sentence,
                percent.group(0),
                _judge_percent(prose, float(percent.group(1)), scan),
            )
        direction = _DIRECTION_RE.search(prose)
        if direction and sentence not in handled:
            handled.add(sentence)
            add(
                "threshold_direction",
                sentence,
                f"{direction.group(1)} {direction.group(2)}",
                _judge_direction(prose, direction.group(1), float(direction.group(2)), scan),
            )
        flags = [group for match in _FLAG_RE.finditer(prose) for group in match.groups() if group]
        if flags:
            unique_flags = list(dict.fromkeys(flags))
            add("cli_flag", sentence, unique_flags[0], _judge_flag(prose, unique_flags[0], scan))
            handled.add(sentence)
        retry = _RETRY_RE.search(prose)
        if retry:
            handled.add(sentence)
            add("retry_count", sentence, f"{retry.group(1)} attempts", _judge_retry(prose, float(retry.group(1)), scan))
        guarantee = _RAISE_RE.search(prose)
        if guarantee:
            handled.add(sentence)
            add("raise_guarantee", sentence, guarantee.group(1), _judge_raise(prose, guarantee.group(1), scan))

    readme_examples = []
    for lineno, expression, expected in _readme_doctests(repo_root):
        module = scan.module_for_example(expression)
        if module is not None:
            readme_examples.append(("README.md", lineno, expression, expected, module))
    for relpath, lineno, expression, expected, module in [*_doctest_examples(scan), *readme_examples]:
        verdict = _judge_doctest(repo_root, module, expression, expected)
        counter["n"] += 1
        claims.append(
            Claim(
                claim_id=f"c{counter['n']}",
                kind="doctest_example",
                status=verdict[0],
                text=f"{relpath}:{lineno} — `>>> {expression}` → `{expected or '(no output)'}`",
                claimed=expected or "(no output)",
                actual=verdict[1],
                evidence=verdict[2],
                why=_explain("doctest_example", verdict[0], expected, verdict[1], expression),
            )
        )

    # De-duplicate identical sentences that appear in both README and a docstring.
    seen: set[tuple[str, str]] = set()
    unique: list[Claim] = []
    for claim in claims:
        key = (claim.kind, claim.text)
        if key in seen:
            continue
        seen.add(key)
        unique.append(claim)
    for index, claim in enumerate(unique, start=1):
        claim.claim_id = f"c{index}"
    return unique


_KIND_LABEL = {
    "numeric_cap": "limit",
    "percent": "percentage",
    "threshold_direction": "boundary",
    "cli_flag": "command-line flag",
    "doctest_example": "worked example",
    "raise_guarantee": "error guarantee",
    "retry_count": "retry count",
}


def _explain(kind: str, status: str, claimed: str, actual: str, text: str) -> str:
    label = _KIND_LABEL.get(kind, "claim")
    short = text if len(text) <= 110 else text[:107] + "..."
    if status == "verified":
        return f"The {label} holds: the code agrees ({actual})."
    if status == "drift":
        return f"The README promises {claimed} but the code does {actual}."
    return f"Cannot check this {label} honestly — {actual}."


def analyze_claims(repo_id: str, repo_root: Path) -> list[Claim]:
    """Public API used by the engine. ``repo_id`` is kept for symmetry with the mutator."""
    del repo_id
    return extract_claims(Path(repo_root))


def summarize(claims: list[Claim]) -> dict:
    verified = sum(1 for claim in claims if claim.status == "verified")
    drifted = sum(1 for claim in claims if claim.status == "drift")
    unverifiable = sum(1 for claim in claims if claim.status == "unverifiable")
    return {
        "claims_total": len(claims),
        "claims_verified": verified,
        "claims_drifted": drifted,
        "claims_unverifiable": unverifiable,
    }


def dumps(claims: list[Claim]) -> str:  # pragma: no cover - debugging helper
    return json.dumps([claim.to_dict() for claim in claims], indent=2)
