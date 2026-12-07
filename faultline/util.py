"""Shared primitives: paths, subprocess environment, diffs, small formatting helpers."""

from __future__ import annotations

import difflib
import os
import shutil
import sys
import tempfile
from pathlib import Path

FAULT_CLASSES: tuple[str, ...] = (
    "sign_flip",
    "threshold_flatten",
    "mock_bypass",
    "early_return",
    "boundary_off_by_one",
    "doc_metric_drift",
)

FAULT_CLASS_LABELS: dict[str, str] = {
    "sign_flip": "Sign Flip",
    "threshold_flatten": "Threshold Flatten",
    "mock_bypass": "Mock Bypass",
    "early_return": "Early Return",
    "boundary_off_by_one": "Boundary Off-by-One",
    "doc_metric_drift": "Doc Metric Drift",
}

FAULT_CLASS_SHORT: dict[str, str] = {
    "sign_flip": "A sign or absolute value flips the result.",
    "threshold_flatten": "A limit collapses, so the guard stops guarding.",
    "mock_bypass": "The tests replace the real function, so the code never runs.",
    "early_return": "The function leaves before doing its job.",
    "boundary_off_by_one": "An edge value is accepted or rejected one step too far.",
    "doc_metric_drift": "The README promises a number the code does not deliver.",
}

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "venv",
        ".venv",
        "build",
        "dist",
        "_work",
        ".faultline",
    }
)

_COPY_IGNORE = shutil.ignore_patterns(*sorted(SKIP_DIR_NAMES), "*.pyc", "*.pyo")


def python_executable() -> str:
    """Interpreter used for every child process (targets and the tool's own checks)."""
    env = os.environ.get("FAULTLINE_PYTHON")
    if env:
        return env
    return sys.executable


def materialize(command: list[str] | tuple[str, ...]) -> list[str]:
    """Replace '{python}' or a bare 'python' with this interpreter.

    Corpus fixtures ship with '{python}' so they run on any machine; a repo that hardcodes
    'python' still resolves to the interpreter running Faultline.
    """
    exe = python_executable()
    out: list[str] = []
    for index, part in enumerate(command):
        if part == "{python}":
            out.append(exe)
        elif index == 0 and part in {"python", "python3"}:
            out.append(exe)
        else:
            out.append(part)
    return out


def child_env(root: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Deterministic, offline-friendly environment for a target repo's test run."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", str(root)),
        "PYTHONPATH": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "TZ": "UTC",
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        "NO_COLOR": "1",
        "TERM": "dumb",
        # Keep child processes from reaching the network by accident: no proxy variables,
        # and pip/requests style tools are never invoked by the corpus.
        "http_proxy": "http://127.0.0.1:9",
        "https_proxy": "http://127.0.0.1:9",
    }
    if extra:
        env.update(extra)
    return env


def copytree(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, ignore=_COPY_IGNORE, symlinks=False)
    return dst


def scratch_dir(prefix: str = "faultline-") -> Path:
    """A work directory outside the repository so nothing can be committed by accident."""
    base = Path(os.environ.get("FAULTLINE_WORK_ROOT") or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(base)))


def unified_diff(original: str, mutated: str, *, relpath: str = "target.py",
                 context: int = 1, max_lines: int = 14) -> str:
    """Compact diff: no file headers, no hunk markers, bounded length."""
    lines = [
        line.rstrip("\n")
        for line in difflib.unified_diff(
            original.splitlines(),
            mutated.splitlines(),
            lineterm="",
            n=context,
            fromfile=relpath,
            tofile=relpath,
        )
    ]
    body = [
        line
        for line in lines
        if not line.startswith(("---", "+++", "@@"))
    ]
    # Drop pure-context lines so the card always shows the actual sabotage.
    changed = [line for line in body if line.startswith(("+", "-"))]
    selected = changed or body
    return "\n".join(selected[:max_lines])


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit // 4
    tail = limit - head
    return f"{text[:head]}\n... [{len(text) - limit} chars omitted] ...\n{text[-tail:]}"


def tail(text: str, lines: int = 20) -> str:
    rows = text.rstrip().splitlines()
    return "\n".join(rows[-lines:])


def posix(path: Path) -> str:
    return path.as_posix()


def relpath_of(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def human_seconds(value: float) -> str:
    if value < 1:
        return f"{value * 1000:.0f} ms"
    if value < 60:
        return f"{value:.1f} s"
    minutes, seconds = divmod(value, 60)
    return f"{int(minutes)}m {seconds:.0f}s"
