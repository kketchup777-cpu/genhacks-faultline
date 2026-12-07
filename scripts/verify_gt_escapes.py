#!/usr/bin/env python3
"""Independently verify every ``gt_escapes`` label in the corpus.

A benchmark is only worth as much as its ground truth, so the ground truth is not trusted:
each label carries an explicit **literal edit** (``before`` -> ``after``) and an explicit list
of **call arguments**. This script re-applies that edit in a throw-away copy — with plain text
replacement, not Faultline's mutator — and then requires both halves of the label to be true:

1. the fixture's own test suite still passes with the edit in place (the bug is invisible), and
2. calling the labelled function with the labelled arguments returns something different from
   the pristine code (the bug is real, not a cosmetic rewrite).

If either half fails, the label is wrong and the benchmark must not use it. Exit code 0 means
every label survived this audit.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faultline.util import child_env, materialize, python_executable  # noqa: E402

PROBE = r"""
import importlib, json, sys
root, module, function, raw = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
sys.path.insert(0, root)

# Fixtures encode the call as data: either a JSON argument list, or one of the named
# builders below for a method that needs a real object. Building the object is what makes a
# class-method label auditable at all.
def _entry(legs):
    mod = importlib.import_module("ledger.entry")
    for name in ("Entry", "JournalEntry", "LedgerEntry"):
        cls = getattr(mod, name, None)
        if cls is not None:
            break
    else:
        raise LookupError("no Entry class in ledger.entry")
    return cls(entry_id="gt-probe", currency="USD", legs=tuple(legs))

def _wind(speed, gust):
    mod = importlib.import_module("drone.wind")
    cls = getattr(mod, "Wind")
    try:
        return cls(heading=270, speed=speed, gust=gust)
    except TypeError:
        return cls(270, speed, gust)

BUILDERS = {
    "ENTRY": lambda: (_entry([("cash", 120), ("revenue", -100)]),),
    "WIND_STRONG": lambda: (_wind(12.0, 18.0),),
    "ENTRY_BALANCED": lambda: (_entry([("cash", 120), ("revenue", -120)]),),
    "ENTRY_ONE_CENT_OFF": lambda: (_entry([("cash", 120), ("revenue", -119)]),),
    "ENTRY_UNBALANCED_ONLY": lambda: (_entry([("cash", 120), ("revenue", -100)]),),
    "ENTRY_CREDIT_HEAVY": lambda: (_entry([("cash", 50), ("revenue", -100)]),),
    "ENTRY_UNBALANCED": lambda: (_entry([("cash", 120), ("revenue", -100)]),),
    "ENTRY_DUPLICATE": lambda: (_entry([("cash", 100), ("cash", -100)])),
    "ENTRY_WITH_LEDGER": lambda: (_entry([("cash", 120), ("revenue", -100)]), {}),
    "ENTRY_BALANCED_WITH_LEDGER": lambda: (_entry([("cash", 120), ("revenue", -120)]), {}),
}

payload = json.loads(raw)
if isinstance(payload, str):
    args = BUILDERS[payload]()
else:
    args = payload

try:
    mod = importlib.import_module(module)
    if hasattr(mod, function):
        target = getattr(mod, function)
    else:
        # a method label: the first built argument is the owner (or the only one)
        owner = args[0]
        target = getattr(owner, function)
        args = args[1:]
except BaseException as error:
    print("__IMPORT__ " + f"{type(error).__name__}: {error}")
    raise SystemExit(0)
try:
    print(repr(target(*args)))
except BaseException as error:
    print("__RAISES__ " + type(error).__name__)
"""


def _module_of(relpath: str) -> str:
    parts = relpath[:-3].split("/") if relpath.endswith(".py") else relpath.split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(part for part in parts if part)


def _call(root: Path, module: str, function: str, args) -> str:
    completed = subprocess.run(
        [python_executable(), "-c", PROBE, str(root), module, function, json.dumps(args)],
        cwd=str(root),
        env=child_env(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=60,
    )
    return completed.stdout.strip() or "<no output>"


def verify_fixture(fixture: Path) -> list[str]:
    meta = json.loads((fixture / "faultline.json").read_text(encoding="utf-8"))
    problems: list[str] = []
    command = meta.get("test_command") or ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"]

    for index, escape in enumerate(meta.get("gt_escapes", []), start=1):
        label = f"{meta.get('id')} gt_escape[{index}] ({escape.get('function')}/{escape.get('operator')})"
        relpath = escape.get("file")
        before = escape.get("before")
        after = escape.get("after")
        args = escape.get("args")
        if not (relpath and before and after and args is not None):
            problems.append(f"{label}: needs file, before, after and args to be auditable")
            continue

        work = Path(tempfile.mkdtemp(prefix="faultline-gt-"))
        try:
            for pristine_name, mutate in (("pristine", False), ("mutated", True)):
                target_root = work / pristine_name
                shutil.copytree(fixture, target_root, ignore=shutil.ignore_patterns("__pycache__"))
                source_path = target_root / relpath
                text = source_path.read_text(encoding="utf-8")
                if text.count(before) != 1:
                    problems.append(
                        f"{label}: `before` must occur exactly once in {relpath} (found {text.count(before)})"
                    )
                    raise _Skip()
                if mutate:
                    source_path.write_text(text.replace(before, after), encoding="utf-8")

            module = _module_of(relpath)
            original = _call(work / "pristine", module, escape["function"], args)
            mutated = _call(work / "mutated", module, escape["function"], args)
            if original == mutated:
                problems.append(
                    f"{label}: behaviour did NOT change for args={args} ({original} both times)"
                )
            if original.startswith("__IMPORT__") or mutated.startswith("__IMPORT__"):
                problems.append(f"{label}: probe could not import {module}.{escape['function']}")

            if escape.get("suite_stays_green", True):
                completed = subprocess.run(
                    materialize(command),
                    cwd=str(work / "mutated"),
                    env=child_env(work / "mutated"),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    timeout=180,
                )
                if completed.returncode != 0:
                    tail = "\n".join(completed.stdout.strip().splitlines()[-6:])
                    problems.append(
                        f"{label}: the fixture's own suite FAILS on this mutant "
                        f"(so it is not an escape)\n{tail}"
                    )
        except _Skip:
            pass
        except subprocess.TimeoutExpired:
            problems.append(f"{label}: verification timed out")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return problems


class _Skip(Exception):
    pass


def main(argv: list[str]) -> int:
    only = {name.lower() for name in argv if not name.startswith("-")}
    corpus = ROOT / "benchmarks" / "corpus"
    fixtures = sorted(path for path in corpus.iterdir() if (path / "faultline.json").exists())
    if only:
        fixtures = [path for path in fixtures if path.name.lower() in only]
    total = 0
    problems: list[str] = []
    print("auditing every ground-truth label (literal edit, suite run, behaviour comparison)")
    for fixture in fixtures:
        meta = json.loads((fixture / "faultline.json").read_text(encoding="utf-8"))
        labels = len(meta.get("gt_escapes", []))
        total += labels
        found = verify_fixture(fixture)
        status = "ok  " if not found else "FAIL"
        print(f"[{status}] {meta.get('id', fixture.name):26s} {labels:2d} label(s) audited")
        problems.extend(found)
    print("")
    if problems:
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(f"{len(problems)} ground-truth problem(s) — the benchmark numbers would be dishonest", file=sys.stderr)
        return 1
    print(f"{total} ground-truth labels verified independently of the mutator.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
