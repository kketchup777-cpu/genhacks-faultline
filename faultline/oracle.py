"""Differential oracle: is a survivor a real bug, or a harmless rewrite?

A mutant that survives the suite proves only that *the tests did not notice*. It might also
be semantically identical (``abs(x)`` -> ``(x)`` where ``x`` is never negative). Reporting
that as a bug would be dishonest, so every survivor is replayed against concrete inputs in a
fresh interpreter and compared with the pristine code:

* different output on at least one probe -> ``real`` (a genuine behaviour regression),
* identical output on every probe (with enough probes) -> ``equivalent``,
* cannot be driven (no usable probe, import failure, both raise) -> ``unproven``.

Probes are deterministic: literal arguments harvested from the repo's own tests first, then a
name/annotation-driven grid. No randomness, no fuzzing, no network.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from faultline.mutator import Mutant
from faultline.util import child_env, python_executable

_PROBE_RE = r"""
import importlib, json, sys, traceback

sys.path.insert(0, sys.argv[1])
module_name, function_name, payload = sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
results = []
try:
    module = importlib.import_module(module_name)
except BaseException as error:  # pragma: no cover - defensive
    print(json.dumps({"import_error": f"{type(error).__name__}: {error}"}))
    raise SystemExit(0)
target = getattr(module, function_name, None)
owner_name = None
if target is None:
    # A method: build the owning dataclass from a deterministic, type-driven sample and bind
    # the method off the instance. Without this, every OO repo's survivors look unprovable.
    for candidate in vars(module).values():
        if isinstance(candidate, type) and hasattr(candidate, function_name):
            owner_name = candidate
            break
    if owner_name is None:
        print(json.dumps({"import_error": f"{module_name} has no attribute {function_name}"}))
        raise SystemExit(0)
    target = getattr(owner_name, function_name)

def build_owner(cls_, sample_index):
    # Instantiate a dataclass from its defaults, varying collection-typed fields across the
    # standard sample set so a method is exercised in balanced, credit-heavy, debit-heavy and
    # duplicate-account states rather than always in the balanced one.
    import dataclasses, typing

    LEG_SETS = (
        (("cash", 100), ("revenue", -100)),      # balanced
        (("cash", 50), ("revenue", -100)),       # credit-heavy -> negative imbalance
        (("cash", 100), ("revenue", -50)),       # debit-heavy -> positive imbalance
        (("cash", 100), ("cash", -100)),         # duplicate account
        (("cash", 101), ("revenue", -100)),      # off by one cent
    )
    if not dataclasses.is_dataclass(cls_):
        try:
            return cls_()
        except BaseException:
            return None
    kwargs = {}
    try:
        hints = typing.get_type_hints(cls_)
    except BaseException:
        hints = {}
    for field in dataclasses.fields(cls_):
        name = field.name
        annotation = hints.get(name, field.type)
        text = str(annotation)
        # A collection field is always filled from the sample set, even when it has a default:
        # a default empty tuple would make every method probe return the empty answer.
        if "tuple" in text and "int" in text:
            kwargs[name] = LEG_SETS[sample_index % len(LEG_SETS)]
        elif field.default is not dataclasses.MISSING:
            kwargs[name] = field.default
        elif field.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
            kwargs[name] = field.default_factory()  # type: ignore[misc]
        elif "tuple" in text:
            kwargs[name] = ("probe",)
        elif "str" in text:
            kwargs[name] = "probe"
        elif "float" in text:
            kwargs[name] = 1.0
        elif "bool" in text:
            kwargs[name] = True
        elif "dict" in text:
            kwargs[name] = {}
        else:
            kwargs[name] = 1
    try:
        return cls_(**kwargs)
    except BaseException:
        return None

for sample_index, args in enumerate(payload):
    entry = {"args": args}
    try:
        if owner_name is not None:
            owner = build_owner(owner_name, sample_index)
            value = getattr(owner, function_name)(*args)
        else:
            value = target(*args)
        entry["ok"] = True
        entry["repr"] = repr(value)
        entry["type"] = type(value).__name__
    except BaseException as error:
        entry["ok"] = False
        entry["error"] = f"{type(error).__name__}: {error}"[:200]
    results.append(entry)
print(json.dumps({"results": results}))
"""

# Reading a module-level constant is a different question from calling a function: import the
# module and look the name up. Used for `<module>` mutants such as a changed FEE_CAP.
_PROBE_ATTR_RE = r"""
import importlib, json, sys
root, module_name, attribute = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, root)
try:
    module = importlib.import_module(module_name)
except BaseException as error:
    print(json.dumps({"import_error": f"{type(error).__name__}: {error}"}))
    raise SystemExit(0)
try:
    value = getattr(module, attribute)
except BaseException as error:
    print(json.dumps({"results": [{"ok": False, "error": type(error).__name__}]}))
    raise SystemExit(0)
print(json.dumps({"results": [{"ok": True, "repr": repr(value), "type": type(value).__name__}]}))
"""

# Negative values are deliberately part of every numeric grid: a sign bug is invisible
# without them, and a sign bug is exactly what an ``abs()`` in an AI PR hides.
_INT_GRID = (
    -250, -100, -30, -25, -10, -5, -3, -1, 0, 1, 2, 3, 5, 10, 25, 30, 60, 100, 250, 1000,
)
_FLOAT_GRID = (
    -100.0, -10.0, -3.0, -1.5, -1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 10.0, 100.0,
)
_INT_HINTS = (
    "days",
    "day",
    "count",
    "attempts",
    "attempt",
    "retries",
    "retry",
    "limit",
    "max",
    "min",
    "n",
    "size",
    "qty",
    "quantity",
    "quantity",
    "age",
    "hours",
    "minutes",
    "seconds",
    "index",
    "level",
    "tier",
)
_FLOAT_HINTS = ("rate", "pct", "percent", "ratio", "factor", "weight", "alpha", "gamma", "factor")


def call_signature(function: str, args: list) -> str:
    """``late_fee(-100, 0.02, 3)`` — the call a reader can retype."""
    rendered = ", ".join(repr(value) for value in args) if args else ""
    return f"{function}({rendered})"


def proof_sentence(function: str, divergence: dict) -> str:
    """One sentence that points the right way round.

    ``expected`` is what the *original* code returns and ``actual`` is what the broken copy
    returns, so the sentence must read "original X -> broken Y". An earlier revision printed
    them the other way round, which read as if the tool had the two sides confused.
    """
    call = call_signature(function, divergence.get("args") or [])
    original = divergence.get("expected", "?")
    broken = divergence.get("actual", "?")
    return f"{call}: original {original} → broken {broken}"


@dataclass
class Evidence:
    status: str = "unproven"
    probes: int = 0
    divergences: list[dict] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "probes": self.probes,
            "divergence_count": len(self.divergences),
            "divergences": self.divergences[:4],
            "reason": self.reason,
        }


@dataclass(frozen=True)
class _Param:
    name: str
    default: object | None
    has_default: bool
    annotation: str


def _annotation_name(node: ast.AST | None) -> str:
    if node is None:
        return ""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def _owner_class(repo_root: Path, relpath: str, function: str) -> str | None:
    """Name of the class that defines ``function``, when it is a method rather than a function."""
    try:
        tree = ast.parse((Path(repo_root) / relpath).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and any(
            isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == function
            for child in node.body
        ):
            return node.name
    return None


def _params_from(node: ast.AST) -> list[_Param] | None:
    if isinstance(node, ast.AsyncFunctionDef):
        return None
    args = node.args  # type: ignore[attr-defined]
    if args.vararg or args.kwarg or args.posonlyargs or args.kwonlyargs:
        return None
    positional = list(args.args)
    # A method's first parameter is the instance, not an argument the caller supplies.
    if positional and positional[0].arg in {"self", "cls"}:
        positional = positional[1:]
    defaults = list(args.defaults)
    padding = [None] * (len(positional) - len(defaults))
    resolved: list[_Param] = []
    for param, default in zip(positional, padding + defaults):
        has_default = default is not None
        literal: object | None = None
        if isinstance(default, ast.Constant) and isinstance(default.value, (int, float, str, bool)):
            literal = default.value
        elif isinstance(default, ast.UnaryOp) and isinstance(default.op, ast.USub) and isinstance(
            default.operand, ast.Constant
        ) and isinstance(default.operand.value, (int, float)):
            literal = -default.operand.value
        resolved.append(
            _Param(
                name=param.arg,
                default=literal,
                has_default=has_default,
                annotation=_annotation_name(param.annotation),
            )
        )
    return resolved


def _function_spec(
    repo_root: Path, relpath: str, function: str, *, allow_method: bool = False
) -> tuple[list[_Param], str] | None:
    """Return (params, module_name) for a function — or a method when ``allow_method``."""
    path = Path(repo_root) / relpath
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    params: list[_Param] | None = None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function:
            params = _params_from(node)
            break
    if params is None and allow_method:
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == function:
                    params = _params_from(child)
                    break
            if params is not None:
                break
    if params is None:
        return None
    module = relpath.replace("/", ".")
    if module.endswith(".py"):
        module = module[:-3]
    if module.endswith(".__init__"):
        module = module[: -len(".__init__")]
    return params, module


_DIFF_ATTR = re.compile(r"^[-+]\s*([A-Z][A-Z0-9_]{2,})\s*=", re.MULTILINE)


def _dotted_module(relpath: str) -> str:
    """`pkg/fees.py` -> `pkg.fees`; `pkg/__init__.py` -> `pkg`."""
    module = relpath.replace("/", ".")
    if module.endswith(".py"):
        module = module[:-3]
    if module.endswith(".__init__"):
        module = module[: -len(".__init__")]
    return module


def module_attribute(mutant: "Mutant") -> str | None:
    """The module-level name a `<module>` mutant changed, read from its own diff."""
    names = _DIFF_ATTR.findall(mutant.diff or "")
    unique = list(dict.fromkeys(names))
    return unique[0] if len(unique) == 1 else None


def _run_attribute_probe(root: Path, module: str, attribute: str, timeout: float) -> dict:
    try:
        completed = subprocess.run(
            [python_executable(), "-c", _PROBE_ATTR_RE, str(root), module, attribute],
            cwd=str(root),
            env=child_env(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return {"error": "could not run"}
    for line in reversed(completed.stdout.strip().splitlines()):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return {"error": "no output"}


def _test_literals(repo_root: Path, function: str) -> list[list[object]]:
    """Positional literal arguments used by the repo's own tests, in file order."""
    probes: list[list[object]] = []
    seen: set[str] = set()
    for path in sorted(Path(repo_root).rglob("*.py")):
        name = path.name
        if not (name.startswith("test_") or name.endswith("_test.py") or "tests" in path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if called != function:
                continue
            args: list[object] = []
            usable = True
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float, str, bool)):
                    args.append(arg.value)
                elif isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub) and isinstance(
                    arg.operand, ast.Constant
                ) and isinstance(arg.operand.value, (int, float)):
                    args.append(-arg.operand.value)
                else:
                    usable = False
                    break
            if not usable or not args:
                continue
            key = json.dumps(args, sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            probes.append(args)
    return probes


def _grid_values(param: _Param) -> list[object]:
    lowered = param.name.lower()
    annotation = param.annotation.lower()
    if annotation in {"int", "integer"}:
        return list(_INT_GRID)
    if annotation in {"float", "decimal"}:
        return list(_FLOAT_GRID)
    if any(hint == lowered or lowered.endswith(hint) or lowered.startswith(hint) for hint in _FLOAT_HINTS):
        return list(_FLOAT_GRID)
    if any(hint == lowered or lowered.endswith(hint) or lowered.startswith(hint) for hint in _INT_HINTS):
        return list(_INT_GRID)
    if annotation in {"str", "text"}:
        return ["", "a", "abc"]
    if annotation in {"bool", "boolean"}:
        return [True, False]
    if param.has_default:
        if isinstance(param.default, bool):
            return [True, False]
        if isinstance(param.default, int):
            return list(_INT_GRID)
        if isinstance(param.default, float):
            return list(_FLOAT_GRID)
        if isinstance(param.default, str):
            return ["", "a", "abc"]
    return list(_INT_GRID)


def _spread(total: int, budget: int) -> list[int]:
    """Evenly spaced indices over ``range(total)`` — deterministic, includes both ends."""
    if budget >= total:
        return list(range(total))
    if budget <= 1:
        return [0]
    step = (total - 1) / (budget - 1)
    return sorted({round(index * step) for index in range(budget)})


def _cartesian_probes(grids: list[list[object]], budget: int) -> list[list[object]]:
    total = 1
    for grid in grids:
        total *= len(grid)
    if total <= budget:
        out: list[list[object]] = [[]]
        for grid in grids:
            out = [prefix + [value] for prefix in out for value in grid]
        return out
    combos: list[list[object]] = []
    for flat in _spread(total, budget):
        remaining = flat
        combo: list[object] = []
        for grid in reversed(grids):
            combo.append(grid[remaining % len(grid)])
            remaining //= len(grid)
        combos.append(list(reversed(combo)))
    return combos


def probes_for_function(
    repo_root: Path,
    relpath: str,
    function: str,
    max_probes: int = 28,
) -> list[list]:
    """Deterministic probe arguments for one function.

    Order and budget both matter: earlier probes are more likely to expose a real bug, and
    each phase gets a quota so a later phase is never starved by an earlier one.

    1. literal arguments the repo's own tests already use (real call shapes),
    2. one axis at a time across the full grid (catches shifted defaults and thresholds),
    3. equal-valued pairs and neighbour pairs straddling a boundary (catches ``>`` vs ``>=``),
    4. an evenly spread sample of the full cartesian grid (catches clamps and sign errors).
    """
    if function in {"<module>", "<lambda>"}:
        return []
    spec = _function_spec(Path(repo_root), relpath, function, allow_method=True)
    if spec is None:
        return []
    params, _module = spec
    if len(params) > 4:
        return []
    if not params:
        # A zero-argument function or a property-like method. Repeating the empty call is not
        # redundant here: the probe runner varies the *owner instance* per call, so each
        # repetition exercises a different sample state.
        return [[] for _ in range(8)]
    required = [param for param in params if not param.has_default]
    if len(required) > 3:
        return []

    probes: list[list] = []
    seen: set[str] = set()

    def push(args: list, quota: int) -> bool:
        """Add a probe if it is new and this phase still has budget. False when full."""
        if len(probes) >= max_probes:
            return False
        # Shorter-than-full calls are intentional: they are the only way a changed
        # default argument becomes observable.
        if len(args) > len(params):
            return True
        if any(value is None for value in args):
            return True
        key = json.dumps([repr(value) for value in args])
        if key in seen:
            return True
        seen.add(key)
        probes.append(args)
        return len(probes) < quota

    harvested = _test_literals(repo_root, function)
    for args in harvested:
        padded = list(args) + [param.default for param in params[len(args) :]]
        if not push(padded, min(len(harvested), 6)):
            break

    grids = [_grid_values(param) for param in params]
    anchors: list[object] = []
    for index, param in enumerate(params):
        if param.has_default and param.default is not None:
            anchors.append(param.default)
        else:
            grid = grids[index]
            anchors.append(grid[len(grid) // 2])

    # 2. axis sweeps (half the budget)
    sweep_quota = max(8, max_probes // 2)
    for axis, grid in enumerate(grids):
        args = list(anchors)
        for value in grid:
            args[axis] = value
            if not push(list(args), sweep_quota):
                break

    # 3a. arity probes: call with fewer arguments (this is the ONLY way a changed default
    # is observable — padding every call with the original default hides it by construction).
    pair_quota = max(12, (max_probes * 3) // 4)
    for cut in range(len(required), len(params)):
        # Aim the probes at the omitted parameter's own default: d-1 / d / d+1 is exactly
        # the band a shifted default moves out of.
        omitted = params[cut]
        band: list[object] = []
        if isinstance(omitted.default, int) and not isinstance(omitted.default, bool):
            band = [omitted.default - 1, omitted.default, omitted.default + 1]
        elif isinstance(omitted.default, float):
            band = [omitted.default - 1.0, omitted.default, omitted.default + 1.0]
        first_grid = grids[0]
        lead = [first_grid[index] for index in _spread(len(first_grid), 4)]
        for value in lead + band:
            args = list(anchors[:cut])
            if args:
                args[0] = value
            if not push(args, pair_quota):
                break

    # 3b. neighbour pairs straddling a boundary, then equal-valued pairs
    if 2 <= len(params) <= 3:
        for value in grids[0][::2]:
            if isinstance(value, int) and not isinstance(value, bool):
                neighbour = [value + 1, value] + [value] * (len(params) - 2)
                if not push(neighbour, pair_quota):
                    break
        for other in grids[1:]:
            for value in other[::2]:
                if isinstance(value, int) and not isinstance(value, bool):
                    for delta in (1, -1):
                        args = [anchors[0], value + delta] + [value] * (len(params) - 2)
                        if not push(args, pair_quota):
                            break
        for value in grids[0][::2]:
            if not push([value] * len(params), pair_quota):
                break

    # 4. spread cartesian sample fills the rest
    for args in _cartesian_probes(grids, max_probes * 3):
        if len(probes) >= max_probes:
            break
        push(args, max_probes)
    return probes[:max_probes]


def _run_probes(root: Path, module: str, function: str, probes: list[list], timeout: float) -> dict:
    payload = json.dumps(probes, default=str)
    try:
        completed = subprocess.run(
            [
                python_executable(),
                "-c",
                _PROBE_RE,
                str(root),
                module,
                function,
                payload,
            ],
            cwd=str(root),
            env=child_env(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            text=True,
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except OSError as error:
        return {"error": str(error)}
    for line in reversed(completed.stdout.strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return {"error": (completed.stderr or completed.stdout or "no output")[-400:]}


def _outcome(entry: dict) -> tuple[str, str]:
    if entry.get("ok"):
        return ("value", entry.get("repr", ""))
    error = entry.get("error", "")
    # An exception type is stable behaviour; the message may contain addresses/numbers.
    kind = error.split(":", 1)[0].strip()
    return ("error", kind)


def _kind_of(entry: dict) -> str:
    if not entry.get("ok"):
        return "error"
    type_name = entry.get("type", "")
    if type_name in {"int", "float", "Decimal", "Fraction"}:
        return "number"
    if type_name == "bool":
        return "bool"
    if type_name == "NoneType":
        return "none"
    if type_name in {"str", "bytes"}:
        return "text"
    return "object"


def _numbers_close(a: str, b: str) -> bool:
    try:
        left = float(a.strip("'\""))
        right = float(b.strip("'\""))
    except (TypeError, ValueError):
        return a == b
    return abs(left - right) <= 1e-9 * max(1.0, abs(left), abs(right))


def evaluate(
    repo_root: Path,
    mutant: Mutant,
    probe_cache: dict,
    *,
    timeout: float = 20.0,
    min_probes_for_equivalence: int = 8,
) -> Evidence:
    """Decide whether a surviving mutant is a real behavioural regression."""
    repo_root = Path(repo_root)
    key = (mutant.relpath, mutant.function)
    cached = probe_cache.get(key)
    if cached is None and mutant.function == "<module>":
        attribute = module_attribute(mutant)
        module = _dotted_module(mutant.relpath)
        if not attribute:
            probe_cache[key] = {"probes": [], "module": module, "baseline": {"error": "no attribute"}}
            return Evidence(
                status="unproven",
                reason="the edit is at module level and no single constant could be identified to read",
            )
        baseline = _run_attribute_probe(repo_root, module, attribute, timeout)
        cached = {"probes": [attribute], "module": module, "baseline": baseline, "attribute": attribute}
        probe_cache[key] = cached
    elif cached is None:
        spec = _function_spec(repo_root, mutant.relpath, mutant.function, allow_method=True)
        if spec is None:
            probe_cache[key] = {"probes": [], "module": "", "baseline": {"error": "no spec"}}
            return Evidence(
                status="unproven",
                reason="the mutated function cannot be driven from outside (method, async, or *args)",
            )
        params_module = spec
        probes = probes_for_function(repo_root, mutant.relpath, mutant.function)
        module = params_module[1]
        baseline = _run_probes(repo_root, module, mutant.function, probes, timeout) if probes else {"error": "no probes"}
        cached = {"probes": probes, "module": module, "baseline": baseline}
        probe_cache[key] = cached

    probes = cached["probes"]
    module = cached["module"]
    baseline = cached["baseline"]
    if cached.get("attribute"):
        return _evaluate_attribute(repo_root, mutant, cached, timeout)
    if not probes:
        return Evidence(status="unproven", reason="no deterministic probe could be built for this function")
    if "error" in baseline:
        return Evidence(
            status="unproven",
            probes=len(probes),
            reason=f"could not execute the original function ({baseline['error']})",
        )

    sandbox_root = _materialize_mutant(repo_root, mutant)
    try:
        mutated = _run_probes(sandbox_root, module, mutant.function, probes, timeout)
    finally:
        import shutil

        shutil.rmtree(sandbox_root.parent, ignore_errors=True)
    if "error" in mutated:
        return Evidence(
            status="unproven",
            probes=len(probes),
            reason=f"could not execute the mutant ({mutated['error']})",
        )

    original_results = baseline.get("results", [])
    mutant_results = mutated.get("results", [])
    divergences: list[dict] = []
    rejected_inputs = 0
    for index, (left, right) in enumerate(zip(original_results, mutant_results)):
        left_kind, left_value = _outcome(left)
        right_kind, right_value = _outcome(right)
        same = left_kind == right_kind
        if same and left_kind == "value":
            kind = _kind_of(left)
            same = _numbers_close(left_value, right_value) if kind == "number" else left_value == right_value
        if same:
            continue
        # A difference caused by the *input* being unusable is not a behaviour change. When the
        # original code already raised, the mutant did not break anything — it merely failed
        # differently (or did not fail). Counting that as a proven bug was producing escapes like
        # `loads(-250): original TypeError -> broken None` on real repositories.
        if left_kind == "error":
            rejected_inputs += 1
            continue
        divergences.append(
            {
                "args": left.get("args", probes[index] if index < len(probes) else []),
                "expected": left_value,
                "actual": right_value,
                "kind": _kind_of(left),
                "kind_actual": _kind_of(right),
            }
        )

    if divergences:
        first = divergences[0]
        return Evidence(
            status="real",
            probes=len(probes),
            divergences=divergences,
            reason=(
                f"{len(divergences)} of {len(probes)} probed calls change behaviour, e.g. "
                + proof_sentence(mutant.function, first)
            ),
        )
    # Identical output is only evidence of equivalence if the probes actually *ran*. If every
    # call raised the same error (typically because the grid cannot build the argument the
    # function wants), the two sides agree only on failing, which proves nothing.
    ran_cleanly = [entry for entry in original_results if entry.get("ok")]
    if not ran_cleanly:
        return Evidence(
            status="unproven",
            probes=len(probes),
            reason=(
                "every probe raised before returning a value — the argument grid cannot build "
                "this function's inputs, so equivalence cannot be claimed"
            ),
        )
    if len(probes) >= min_probes_for_equivalence:
        note = (
            f"; {rejected_inputs} probe(s) were rejected by the original code and ignored"
            if rejected_inputs
            else ""
        )
        return Evidence(
            status="equivalent",
            probes=len(probes),
            reason=(
                f"identical output on all {len(probes)} probes "
                f"({len(ran_cleanly)} of them returned a value){note}"
            ),
        )
    return Evidence(
        status="unproven",
        probes=len(probes),
        reason=f"only {len(probes)} probes and no divergence — not enough evidence",
    )


def _evaluate_attribute(
    repo_root: Path, mutant: "Mutant", cached: dict, timeout: float
) -> Evidence:
    """Prove a module-level constant changed, by reading it from both copies."""
    attribute = cached["attribute"]
    baseline = cached["baseline"]
    if "error" in baseline:
        return Evidence(
            status="unproven",
            probes=1,
            reason=f"could not import the module to read {attribute} ({baseline['error']})",
        )
    sandbox_root = _materialize_mutant(repo_root, mutant)
    try:
        mutated = _run_attribute_probe(sandbox_root, cached["module"], attribute, timeout)
    finally:
        import shutil

        shutil.rmtree(sandbox_root.parent, ignore_errors=True)
    if "error" in mutated:
        return Evidence(
            status="unproven", probes=1, reason=f"could not read {attribute} from the broken copy"
        )
    original_entry = (baseline.get("results") or [{}])[0]
    mutated_entry = (mutated.get("results") or [{}])[0]
    calculated = Evidence(
        status="real" if original_entry.get("repr") != mutated_entry.get("repr") else "equivalent",
        probes=1,
        divergences=(
            [
                {
                    "args": [attribute],
                    "expected": original_entry.get("repr"),
                    "actual": mutated_entry.get("repr"),
                    "kind": _kind_of(original_entry),
                    "kind_actual": _kind_of(mutated_entry),
                }
            ]
            if original_entry.get("repr") != mutated_entry.get("repr")
            else []
        ),
    )
    if calculated.status == "real":
        divergence = calculated.divergences[0]
        calculated.reason = (
            f"{attribute}: original {divergence['expected']} → broken {divergence['actual']}"
        )
        return calculated
    return Evidence(
        status="equivalent",
        probes=1,
        reason=f"{attribute} is unchanged in the broken copy — the edit is unreachable at import time",
    )


def _materialize_mutant(repo_root: Path, mutant: Mutant) -> Path:
    """Copy the repo to a temp dir and drop the mutated file in, for oracle replays."""
    import shutil
    import tempfile

    from faultline.util import copytree

    base = Path(tempfile.mkdtemp(prefix="faultline-oracle-", dir=_work_root()))
    root = copytree(repo_root, base / "repo")
    target = root / mutant.relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(mutant.source, encoding="utf-8")
    for cache in root.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return root


def _work_root() -> str:
    import os

    return os.environ.get("FAULTLINE_WORK_ROOT") or "/tmp"
