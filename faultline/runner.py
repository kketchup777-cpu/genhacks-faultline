"""Isolated mutant execution.

Each mutant is written into its own throw-away copy of the repo, the repo's own test command
is executed there, and the result is classified. Nothing ever runs inside the corpus
directory, so a hostile or runaway target cannot damage the benchmark.

Status vocabulary:

* ``killed``   — the suite failed. The tests noticed the change. This is the good outcome.
* ``survived`` — the suite passed. The mutation is invisible to the tests: a false green.
* ``invalid``  — the mutant does not import/compile. Excluded from the kill-rate denominator.
* ``timeout``  — the suite hung. Reported separately; treated as a survive for safety.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from faultline.mutator import Mutant
from faultline.util import (
    child_env,
    copytree,
    materialize,
    sanitize,
    sandbox_name,
    sanitize_command,
    scratch_dir,
    tail,
    truncate,
)

_OUTPUT_LIMIT = 20_000

_RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
_FAILED_RE = re.compile(r"^FAILED \((.*)\)", re.MULTILINE)
_PYTEST_SUMMARY_RE = re.compile(r"^=*[ \t]*(\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?)\b[^\n]*?) in [\d.]+s[ =]*$", re.MULTILINE)


@dataclass
class SuiteResult:
    command: list[str]
    runner: str
    exit_code: int
    tests_run: int
    failed: int
    passed: int
    duration: float
    output: str
    output_tail: str
    timed_out: bool = False

    @property
    def green(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> dict:
        return {
            "command": sanitize_command(self.command),
            "runner": self.runner,
            "exit_code": self.exit_code,
            "tests_run": self.tests_run,
            "failed": self.failed,
            "passed": self.passed,
            "duration": round(self.duration, 3),
            "output_tail": self.output_tail,
            "timed_out": self.timed_out,
        }

    def one_liner(self) -> str:
        if self.timed_out:
            return f"timed out after {self.duration:.1f}s"
        if self.exit_code == 0:
            return f"green — {self.tests_run} tests passed"
        return f"red — {self.failed} of {self.tests_run} tests failed"


@dataclass
class MutantResult:
    mutant: Mutant
    status: str
    exit_code: int | None
    failed_tests: list[str] = field(default_factory=list)
    output_tail: str = ""
    duration: float = 0.0
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "mutant_id": self.mutant.id,
            "operator": self.mutant.operator,
            "fault_class": self.mutant.fault_class,
            "function": self.mutant.function,
            "file": self.mutant.relpath,
            "line": self.mutant.line,
            "status": "survived" if self.status == "timeout" else self.status,
            "raw_status": self.status,
            "mock_shadowed": self.mutant.mock_shadowed,
            "diff": self.mutant.diff,
            "description": self.mutant.description,
            "detected_by": list(self.failed_tests),
            "reason": self.reason,
            "exit_code": self.exit_code,
            "duration": round(self.duration, 3),
            "output_tail": self.output_tail,
        }


# --------------------------------------------------------------------------------------
# suite execution
# --------------------------------------------------------------------------------------


def detect_runner(command: list[str]) -> str:
    joined = " ".join(command)
    if "pytest" in joined:
        return "pytest"
    if "unittest" in joined:
        return "unittest"
    return "unknown"


def parse_test_ids(output: str, runner: str) -> list[str]:
    """Extract the identifiers of failing tests from a unittest/pytest log."""
    ids: list[str] = []
    if runner == "pytest":
        for match in re.finditer(r"^(?:FAILED|ERROR) (\S+::\S+)", output, re.MULTILINE):
            ids.append(match.group(1))
    else:
        # unittest prints "FAIL: test_x (pkg.mod.Class.test_x)"; group 2 is already the
        # full dotted test id, so never re-join it with the method name.
        for match in re.finditer(r"^(?:FAIL|ERROR): (\S+) \(([\w.]+)\)", output, re.MULTILINE):
            ids.append(match.group(2))
    # De-duplicate while keeping order.
    seen: set[str] = set()
    unique: list[str] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique[:8]


def _parse_counts(output: str, runner: str, exit_code: int) -> tuple[int, int]:
    """Return (tests_run, failed)."""
    if runner == "pytest":
        summaries = _PYTEST_SUMMARY_RE.findall(output)
        if summaries:
            counts = {kind: int(n) for n, kind in re.findall(r"(\d+) (passed|failed|errors?|xfailed|xpassed)\b", summaries[-1])}
            failed = sum(counts.get(k, 0) for k in ("failed", "error", "errors"))
            return sum(counts.values()), failed
        return 0, (1 if exit_code else 0)
    ran = _RAN_RE.search(output)
    tests_run = int(ran.group(1)) if ran else 0
    failed_match = _FAILED_RE.search(output)
    if failed_match:
        failed = 0
        for part in failed_match.group(1).split(","):
            bit = part.strip()
            if "=" in bit:
                try:
                    failed += int(bit.split("=")[1])
                except ValueError:
                    pass
        return tests_run, failed or (1 if exit_code else 0)
    return tests_run, (1 if exit_code else 0)


def run_suite(root: Path, command: list[str], *, timeout: float = 90) -> SuiteResult:
    """Run the repo's own test command inside ``root``."""
    argv = materialize(command)
    runner = detect_runner(argv)
    started = time.perf_counter()
    timed_out = False
    try:
        completed = subprocess.run(
            argv,
            cwd=str(root),
            env=child_env(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            start_new_session=True,
            text=True,
            errors="replace",
        )
        output = completed.stdout or ""
        exit_code = completed.returncode
    except subprocess.TimeoutExpired as expired:
        timed_out = True
        raw = expired.stdout or b""
        if isinstance(raw, bytes):
            output = raw.decode("utf-8", "replace")
        else:
            output = str(raw)
        output += f"\n[faultline] timed out after {timeout:.0f}s"
        exit_code = 124
    except FileNotFoundError as error:
        return SuiteResult(
            command=command,
            runner=runner,
            exit_code=127,
            tests_run=0,
            failed=0,
            passed=0,
            duration=time.perf_counter() - started,
            output=str(error),
            output_tail=str(error),
        )
    duration = time.perf_counter() - started
    tests_run, failed = _parse_counts(output, runner, exit_code)
    output = sanitize(output)
    return SuiteResult(
        command=command,
        runner=runner,
        exit_code=exit_code,
        tests_run=tests_run,
        failed=failed,
        passed=max(0, tests_run - failed),
        duration=duration,
        output=truncate(output, _OUTPUT_LIMIT),
        output_tail=tail(output, 20),
        timed_out=timed_out,
    )


# --------------------------------------------------------------------------------------
# sandboxes
# --------------------------------------------------------------------------------------


def prepare_sandbox(repo_root: Path, work_root: Path, name: str = "base") -> Path:
    """Copy the repo into ``work_root/name`` (never inside the source tree)."""
    destination = Path(work_root) / name
    if destination.exists():
        shutil.rmtree(destination, ignore_errors=True)
    return copytree(Path(repo_root), destination)


def _write_mutant(root: Path, mutant: Mutant) -> None:
    target = root / mutant.relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(mutant.source, encoding="utf-8")


def _clear_caches(root: Path) -> None:
    for cache in root.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def compile_check(source: str) -> str | None:
    try:
        compile(source, "<mutant>", "exec")
    except SyntaxError as error:
        return f"{error.msg} (line {error.lineno})"
    return None


_IMPORT_ERROR = re.compile(
    r"(?:ModuleNotFoundError|ImportError|NameError|AttributeError|IndentationError|SyntaxError|TabError)"
)


def _classify(result: SuiteResult, baseline: SuiteResult, source: str) -> tuple[str, str]:
    """Turn a suite result into a status plus a one-line human reason."""
    if compile_check(source) is not None:
        return "invalid", "mutant does not compile"
    if result.timed_out:
        return "timeout", "the suite hung on this mutant"
    if result.exit_code == 0:
        return "survived", "the suite stayed green"
    combined = result.output
    if baseline.green and result.tests_run == 0 and _IMPORT_ERROR.search(combined):
        if "Failed to import test module" in combined or "ImportError while importing" in combined:
            return "invalid", "mutant broke import of the test module"
        if "ModuleNotFoundError" in combined:
            return "invalid", "mutant broke a module import"
        if "NameError" in combined:
            return "invalid", "mutant introduced an undefined name"
    if not baseline.green and result.failed <= baseline.failed:
        return "survived", "no new failure beyond the already-red baseline"
    return "killed", "the suite failed"


def run_mutants(
    repo_root: Path,
    mutants: list[Mutant],
    command: list[str],
    *,
    work_root: Path | None = None,
    baseline: SuiteResult | None = None,
    jobs: int = 8,
    timeout: float = 60,
) -> list[MutantResult]:
    """Run every mutant in its own isolated copy and classify the outcome."""
    repo_root = Path(repo_root)
    if not mutants:
        return []
    owned = work_root is None
    root = Path(work_root) if work_root is not None else scratch_dir("faultline-run-")
    try:
        if baseline is None:
            baseline_dir = prepare_sandbox(repo_root, root, "baseline")
            baseline = run_suite(baseline_dir, command, timeout=timeout)

        def one(index_mutant: tuple[int, Mutant]) -> MutantResult:
            index, mutant = index_mutant
            sandbox = root / sandbox_name(mutant.id)
            try:
                if sandbox.exists():
                    shutil.rmtree(sandbox, ignore_errors=True)
                copytree(repo_root, sandbox)
                _clear_caches(sandbox)
                _write_mutant(sandbox, mutant)
                result = run_suite(sandbox, command, timeout=timeout)
                status, reason = _classify(result, baseline, mutant.source)
                detected = parse_test_ids(result.output, result.runner) if status == "killed" else []
                return MutantResult(
                    mutant=mutant,
                    status=status,
                    exit_code=result.exit_code,
                    failed_tests=detected,
                    output_tail=result.output_tail,
                    duration=result.duration,
                    reason=reason,
                )
            finally:
                shutil.rmtree(sandbox, ignore_errors=True)

        workers = max(1, min(jobs, len(mutants)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(one, enumerate(mutants)))
    finally:
        if owned:
            shutil.rmtree(root, ignore_errors=True)


def baseline_suite(repo_root: Path, command: list[str], *, timeout: float = 90) -> SuiteResult:
    """Run the suite on a pristine copy (so the corpus is never polluted)."""
    work = scratch_dir("faultline-baseline-")
    try:
        sandbox = prepare_sandbox(repo_root, work, "base")
        return run_suite(sandbox, command, timeout=timeout)
    finally:
        shutil.rmtree(work, ignore_errors=True)
