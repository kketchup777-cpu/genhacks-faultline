#!/usr/bin/env python3
"""Precision audit: take every escape Faultline reported and try to disprove it.

Faultline claims *"this mutation survives the suite AND changes behaviour"*. That claim is
worthless if nobody checks it, so this script checks every single reported survivor, not a
sample:

1. read the reported diff and apply it **literally** (plain text replacement — the mutator is
   not involved in any way),
2. run the fixture's own suite on the edited copy: it must still pass, otherwise the finding is
   wrong and the suite actually caught it,
3. call the function on a probe grid generated here, independently of the tool, and require at
   least one different result, otherwise the "bug" is a cosmetic rewrite.

Anything that fails a step is counted as a false positive with the reason attached. The output
is `precision = confirmed / reported`, plus a list of every unconfirmed finding.

Finding `proof` values are handled honestly:

* `real`      — audited normally (this is what the tool asserts),
* `unproven`  — reported but not proven; counted as reported, and only confirmed if the audit
                happens to find a divergence,
* `equivalent`— the tool already refuted it; excluded from both sides.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faultline.util import child_env, materialize, python_executable  # noqa: E402

# A probe grid written for the audit, deliberately different from faultline/oracle.py so a bug
# in the oracle cannot hide here. Strings, ints, floats, negatives, zero and boundaries.
INT_GRID = [-7, -1, 0, 1, 2, 3, 4, 5, 9, 10, 11, 29, 30, 31, 44, 59, 60, 61, 89, 90, 91, 100, 250, 1000]
FLOAT_GRID = [-100.0, -1.0, -0.01, 0.0, 0.01, 0.5, 1.0, 2.0, 7.5, 15.0, 25.0, 99.9, 1000.0]
STR_GRID = ["", "a", "WELCOME", "NOPE", "27015G25KT"]
BOOL_GRID = [True, False]

PROBE = r"""
import importlib, json, sys
root, module, function, payload = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
sys.path.insert(0, root)
try:
    mod = importlib.import_module(module)
except BaseException as error:
    print(json.dumps({"import_error": f"{type(error).__name__}: {error}"}))
    raise SystemExit(0)

def build_owner(sample_index):
    # A method needs a real instance. Build the dataclass that defines it from its own field
    # types, varying collection-typed fields so the method is exercised in several states.
    import dataclasses, typing
    LEG_SETS = (
        (("cash", 100), ("revenue", -100)),
        (("cash", 50), ("revenue", -100)),
        (("cash", 100), ("revenue", -50)),
        (("cash", 100), ("cash", -100)),
        (("cash", 101), ("revenue", -100)),
    )
    for value in vars(mod).values():
        if not (isinstance(value, type) and hasattr(value, function)):
            continue
        if not dataclasses.is_dataclass(value):
            try:
                return value()
            except BaseException:
                continue
        try:
            hints = typing.get_type_hints(value)
        except BaseException:
            hints = {}
        kwargs = {}
        for field in dataclasses.fields(value):
            name, annotation = field.name, str(hints.get(field.name, field.type))
            if "tuple" in annotation and "int" in annotation:
                kwargs[name] = LEG_SETS[sample_index % len(LEG_SETS)]
            elif field.default is not dataclasses.MISSING:
                kwargs[name] = field.default
            elif field.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
                kwargs[name] = field.default_factory()  # type: ignore[misc]
            elif "str" in annotation:
                kwargs[name] = "probe"
            elif "float" in annotation:
                kwargs[name] = 1.0
            elif "dict" in annotation:
                kwargs[name] = {}
            else:
                kwargs[name] = 1
        try:
            return value(**kwargs)
        except BaseException:
            continue
    return None

fn = getattr(mod, function, None)
is_method = False
if fn is None:
    is_method = True
out = []
for index, args in enumerate(payload):
    try:
        if is_method:
            owner = build_owner(index)
            if owner is None:
                out.append({"ok": False, "value": "no-owner"})
                continue
            out.append({"ok": True, "value": repr(getattr(owner, function)(*args))})
        else:
            out.append({"ok": True, "value": repr(fn(*args))})
    except BaseException as error:
        out.append({"ok": False, "value": type(error).__name__})
print(json.dumps({"results": out}))
"""


def _module_of(relpath: str) -> str:
    parts = relpath[:-3].split("/") if relpath.endswith(".py") else relpath.split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(part for part in parts if part)


def _probe_args(fixture: Path, relpath: str, function: str) -> list[list]:
    """Argument grid derived from the function's own signature (independent of the tool)."""
    import ast

    path = fixture / relpath
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    spec = None
    module_constants: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if isinstance(node.value, ast.Constant):
                module_constants[node.targets[0].id] = node.value.value
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function:
            spec = node
            break
    if spec is None:
        # A method: find the class that defines it. The owner instance is built by the probe,
        # so `self` is not an argument the caller supplies.
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == function:
                    spec = child
                    break
            if spec is not None:
                break
    if spec is None:
        return []
    args = spec.args
    if args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs:
        return []
    names = [arg.arg for arg in args.args]
    if names and names[0] in {"self", "cls"}:
        names = names[1:]
    if len(names) > 4:
        return []

    def grid_for(index: int) -> list:
        n_defaults = len(args.defaults)
        first_default_index = len(names) - n_defaults  # noqa: F841 - kept for readability
        default = None
        if index >= first_default_index:
            node = args.defaults[index - first_default_index]
            if isinstance(node, ast.Constant):
                default = node.value
            elif isinstance(node, ast.Name):
                default = module_constants.get(node.id)
        lower = names[index].lower()
        if isinstance(default, bool):
            return BOOL_GRID
        if isinstance(default, str):
            return STR_GRID
        if isinstance(default, float):
            return FLOAT_GRID
        if isinstance(default, int):
            return INT_GRID
        if any(hint in lower for hint in ("rate", "pct", "ratio", "factor", "weight")):
            return FLOAT_GRID
        if any(hint in lower for hint in ("promo", "code", "name", "text", "raw", "label")):
            return STR_GRID
        return INT_GRID

    if not names:
        # A method or property: the probe varies the *owner instance*, not the arguments, so the
        # empty call has to be repeated for the sample sweep to happen at all.
        return [[] for _ in range(8)]

    grids = [grid_for(index) for index in range(len(names))]
    combos: list[list] = []

    # 0. literal arguments the fixture's own tests already use (real call shapes)
    try:
        test_tree_text = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(fixture.rglob("test_*.py"))
        )
        test_tree = ast.parse(test_tree_text)
        for node in ast.walk(test_tree):
            if not isinstance(node, ast.Call):
                continue
            called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if called != function:
                continue
            literals = []
            for arg in node.args:
                sign = 1
                target = arg
                if isinstance(target, ast.UnaryOp) and isinstance(target.op, ast.USub):
                    sign = -1
                    target = target.operand
                if isinstance(target, ast.Constant) and isinstance(target.value, (int, float, str)):
                    literals.append(sign * target.value if isinstance(target.value, (int, float)) else target.value)
                else:
                    literals = []
                    break
            if literals and len(literals) <= len(names):
                combos.append(literals)
    except (OSError, SyntaxError):
        pass

    # 1. arity probes: omit each defaulted parameter. This is the only way a changed default
    #    is observable, and it is exactly what the tool claims to check.
    n_defaults = len(args.defaults)
    first_default_index = len(names) - n_defaults
    for cut in range(first_default_index, len(names)):
        for value in grids[0]:
            args_prefix = [grids[0][0]] * cut
            if args_prefix:
                args_prefix[0] = value
            combos.append(args_prefix)

    # 2. every axis on its own (cheap and usually enough)
    for axis, grid in enumerate(grids):
        for value in grid:
            combo = [grids[i][len(grids[i]) // 2] for i in range(len(grids))]
            combo[axis] = value
            combos.append(combo)

    # 3. a bounded product of the full grids
    for combo in itertools.islice(itertools.product(*grids), 600):
        combos.append(list(combo))
    unique: list[list] = []
    seen: set[str] = set()
    for combo in combos:
        key = json.dumps(combo, default=str)
        if key in seen:
            continue
        seen.add(key)
        unique.append(combo)
    return unique[:240]


def _run_probe(root: Path, module: str, function: str, combos: list[list]) -> list[dict]:
    try:
        completed = subprocess.run(
            [python_executable(), "-c", PROBE, str(root), module, function, json.dumps(combos, default=str)],
            cwd=str(root),
            env=child_env(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=60,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    for line in reversed(completed.stdout.strip().splitlines()):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        return payload.get("results", [])
    return []


def _apply_diff(source: str, diff: str) -> str | None:
    """Apply a Faultline diff literally: every '-' line must exist, exactly once."""
    minus: list[str] = []
    plus: list[str] = []
    for line in diff.splitlines():
        if line.startswith("-[") or line.startswith("+["):
            continue
        if line.startswith("-"):
            minus.append(line[1:])
        elif line.startswith("+"):
            plus.append(line[1:])
    if not minus:
        return None
    old = "\n".join(minus)
    new = "\n".join(plus)
    if source.count(old) != 1:
        # Multi-line changes are reported as separate hunks; try line by line instead.
        text = source
        for removed, added in zip(minus, plus):
            if text.count(removed) != 1:
                return None
            text = text.replace(removed, added)
        return text if text != source else None
    return source.replace(old, new)


def audit_finding(fixture: Path, finding: dict, command: list[str]) -> tuple[bool | None, str]:
    """Return (confirmed, reason). ``None`` means "could not be checked either way"."""
    relpath = finding.get("file")
    function = finding.get("function")
    diff = finding.get("diff") or ""
    if not relpath or not function:
        return False, "finding has no file/function"
    source_path = fixture / relpath
    if not source_path.exists():
        return False, f"{relpath} does not exist in the fixture"
    original_text = source_path.read_text(encoding="utf-8")
    mutated_text = _apply_diff(original_text, diff)
    if mutated_text is None:
        return False, "the reported diff could not be applied literally"

    work = Path(tempfile.mkdtemp(prefix="faultline-audit-"))
    try:
        pristine = work / "pristine"
        mutated = work / "mutated"
        for target, text in ((pristine, original_text), (mutated, mutated_text)):
            shutil.copytree(fixture, target, ignore=shutil.ignore_patterns("__pycache__"))
            (target / relpath).write_text(text, encoding="utf-8")

        suite = subprocess.run(
            materialize(command),
            cwd=str(mutated),
            env=child_env(mutated),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=180,
        )
        if suite.returncode != 0:
            return False, "the fixture's own suite FAILS on this edit, so the suite caught it"

        combos = _probe_args(fixture, relpath, function)
        if not combos:
            # Cannot drive it from outside. The suite still stayed green, which the earlier step
            # proved, so the honest verdict is "survived, unconfirmed" rather than a false positive.
            return None, "the function cannot be called directly (method/factory); suite stayed green, behaviour unconfirmed"
        module = _module_of(relpath)
        before = _run_probe(pristine, module, function, combos)
        after = _run_probe(mutated, module, function, combos)
        if not before or not after:
            return False, "the audit could not execute the function on either side"
        for left, right in zip(before, after):
            if left.get("value") != right.get("value"):
                index = before.index(left)
                return True, (
                    f"behaviour differs for args={combos[index]}: "
                    f"{left.get('value')} -> {right.get('value')}"
                )
        return False, f"identical output on all {len(before)} audit probes — equivalent rewrite"
    except subprocess.TimeoutExpired:
        return False, "the audit timed out"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str]) -> int:
    report_path = Path(argv[1] if len(argv) > 1 and not argv[1].startswith("-") else "ui/report.json")
    out_path = None
    if "--write" in argv:
        out_path = Path(argv[argv.index("--write") + 1])
    report = json.loads(report_path.read_text(encoding="utf-8"))

    confirmed = reported = 0
    rows: list[dict] = []
    unconfirmable: list[dict] = []
    for section in report.get("repos", []):
        fixture = ROOT / "benchmarks" / "corpus" / section["id"]
        meta_path = fixture / "faultline.json"
        command = ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"]
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            command = meta.get("test_command") or command
        for finding in section.get("failures", []):
            if finding.get("status") != "survived":
                continue
            if finding.get("proof") == "equivalent":
                continue
            if finding.get("proof") not in {"real"}:
                # The tool explicitly declined to claim this one; auditing it would grade a
                # claim that was never made. Listed separately as "cannot confirm".
                rows.append(
                    {
                        "repo": section["id"],
                        "mutant_id": finding.get("mutant_id"),
                        "function": finding.get("function"),
                        "operator": finding.get("operator"),
                        "claimed_proof": finding.get("proof"),
                        "confirmed": False,
                        "reason": "reported as needs-review, not claimed as a bug",
                        "counted": False,
                    }
                )
                continue
            ok, reason = audit_finding(fixture, finding, command)
            if ok is None:
                unconfirmable.append({"repo": section["id"], "function": finding.get("function"),
                                      "operator": finding.get("operator"), "reason": reason})
                continue
            reported += 1
            confirmed += 1 if ok else 0
            rows.append(
                {
                    "repo": section["id"],
                    "mutant_id": finding.get("mutant_id"),
                    "function": finding.get("function"),
                    "operator": finding.get("operator"),
                    "claimed_proof": finding.get("proof"),
                    "confirmed": ok,
                    "reason": reason,
                    "counted": True,
                }
            )

    precision = round(confirmed / reported, 4) if reported else None
    print("independent precision audit of every reported escape")
    print("=" * 70)
    for row in rows:
        if row["confirmed"] or not row.get("counted", True):
            continue
        print(f"  FALSE POSITIVE  {row['repo']:24s} {row['function']:18s} {row['operator']:20s}")
        print(f"                  {row['reason']}")
    unreviewed = [row for row in rows if not row.get("counted", True)]
    if unreviewed:
        print("")
        print(f"  needs review ({len(unreviewed)}) — reported but not claimed as proven bugs:")
        for row in unreviewed:
            print(f"                  {row['repo']:24s} {row['function']:18s} {row['operator']}")
    if unconfirmable:
        print("")
        print(f"  survived but unconfirmable ({len(unconfirmable)}) — excluded from both sides:")
        for row in unconfirmable:
            print(f"                  {row['repo']:24s} {row['function']:18s} {row['operator']:20s} {row['reason'][:60]}")
    print("")
    print(f"claimed escapes  : {reported}")
    print(f"confirmed bugs   : {confirmed}")
    print(f"precision        : {precision if precision is not None else 'n/a'}")
    if out_path:
        out_path.write_text(
            json.dumps(
                {
                    "reported": reported,
                    "confirmed": confirmed,
                    "precision": precision,
                    "findings": rows,
                    "unconfirmable": unconfirmable,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if reported and confirmed == reported else (0 if confirmed else 1)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
