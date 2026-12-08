#!/usr/bin/env python3
"""Read-only gate: compare the committed sample to a freshly built, full report."""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.make_sample_report import check_js_twin, sample_payload  # noqa: E402

# Match paths, not key names: metrics.definitions.runtime_seconds is stable prose.
TIMINGS = {
    "summary.runtime_seconds", "metrics.runtime_seconds", "repos[].runtime_seconds",
    "repos[].suite.duration", "repos[].failures[].duration",
}
LOGS = {"repos[].suite.output_tail", "repos[].failures[].output_tail"}
UNITTEST_TIME = re.compile(r"^(Ran [0-9]+ tests? in )[0-9]+(?:\.[0-9]+)?s$", re.MULTILINE)
UTC_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def diff(expected, actual, path="", shape=()) -> list[str]:
    """Compare every key and list position; mask only the measured part of a value."""
    field = ".".join(shape)
    if field in TIMINGS and all(type(x) in (float, int) and math.isfinite(x) and x >= 0 for x in (expected, actual)):
        return []
    if field == "generated_at" and all(isinstance(x, str) and UTC_STAMP.fullmatch(x) for x in (expected, actual)):
        return []
    if type(expected) is not type(actual):
        return [f"{path or '<root>'}: type {type(actual).__name__} where the build has {type(expected).__name__}"]
    problems: list[str] = []
    if isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            if key not in actual:
                problems.append(f"{path}/{key}: missing from the sample")
            elif key not in expected:
                problems.append(f"{path}/{key}: present in the sample but not in the build")
            else:
                problems.extend(diff(expected[key], actual[key], f"{path}/{key}", (*shape, key)))
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            problems.append(f"{path}: sample has {len(actual)} items, the build has {len(expected)}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            list_shape = (*shape[:-1], shape[-1] + "[]")
            problems.extend(diff(left, right, f"{path}[{index}]", list_shape))
    elif expected != actual:
        if field in LOGS and isinstance(expected, str):
            if UNITTEST_TIME.sub(r"\g<1>0s", expected) == UNITTEST_TIME.sub(r"\g<1>0s", actual):
                return []
        problems.append(f"{path or '<root>'}: sample says {actual!r}, the build says {expected!r}")
    return problems


def main() -> int:
    ui = ROOT / "ui"
    try:
        report = json.loads((ui / "report.json").read_text(encoding="utf-8"))
        sample_text = (ui / "fixtures/demo-report.json").read_text(encoding="utf-8")
        sample = json.loads(sample_text)
        check_js_twin(sample_text, (ui / "fixtures/demo-report.js").read_text(encoding="utf-8"))
        problems = diff(sample_payload(report), sample)
    except (OSError, ValueError) as error:
        print(f"bundled sample check failed: {error}", file=sys.stderr)
        return 1
    if problems:
        for line in problems[:20]:
            print(f"  MISMATCH ui/fixtures/demo-report.json{line}", file=sys.stderr)
        print(f"{len(problems)} difference(s). Review the full run; if the change is intended, "
              "refresh with `python3 scripts/make_sample_report.py`.", file=sys.stderr)
        return 1
    print(f"bundled sample matches the build: {len(report['repos'])} fixtures, "
          f"{report['summary']['mutants_total']} mutants; JS payload matches JSON exactly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
