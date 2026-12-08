#!/usr/bin/env python3
"""Fail the build when the committed UI sample disagrees with the freshly built report.

The bundled sample (`ui/fixtures/demo-report.json` / `.js`) is what a judge sees when they open
`ui/index.html` from a fresh clone, before running anything. It used to be hand-authored and it
drifted into fiction: invented trust scores, a fixture that does not exist, accuracy tiles no run
ever produced, and a future-dated timestamp. Nothing caught it because nothing compared it to a
real run.

This compares it to a real run, field by field, ignoring only the values that legitimately differ
between two identical analyses (`generated_at`, `runtime_seconds`, `duration`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.make_sample_report import VOLATILE_KEYS  # noqa: E402


def diff(expected, actual, path="") -> list[str]:
    """Every structural or numeric difference, as readable paths.

    Volatile keys are skipped *by name*, not blanked: the sample keeps its real timings and
    timestamp, because it is a genuine run and the UI should show it as one.
    """
    problems: list[str] = []
    key = path.rsplit("/", 1)[-1]
    if key in VOLATILE_KEYS:
        return problems
    if type(expected) is not type(actual) and not (
        isinstance(expected, (int, float)) and isinstance(actual, (int, float))
    ):
        return [f"{path or '<root>'}: type {type(actual).__name__} where the build has {type(expected).__name__}"]
    if isinstance(expected, dict):
        for key in expected.keys() | actual.keys():
            if key not in actual:
                problems.append(f"{path}/{key}: missing from the sample")
            elif key not in expected:
                problems.append(f"{path}/{key}: present in the sample but not in the build")
            else:
                problems.extend(diff(expected[key], actual[key], f"{path}/{key}"))
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            problems.append(f"{path}: sample has {len(actual)} items, the build has {len(expected)}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            problems.extend(diff(left, right, f"{path}[{index}]"))
    elif expected != actual:
        problems.append(f"{path or '<root>'}: sample says {actual!r}, the build says {expected!r}")
    return problems


def main() -> int:
    ui = ROOT / "ui"
    report_path = ui / "report.json"
    sample_path = ui / "fixtures" / "demo-report.json"
    sample_js = ui / "fixtures" / "demo-report.js"

    missing = [str(p.relative_to(ROOT)) for p in (report_path, sample_path, sample_js) if not p.exists()]
    if missing:
        print(f"missing: {', '.join(missing)}", file=sys.stderr)
        print("run ./eval.sh to build the report and the sample", file=sys.stderr)
        return 2

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"ui/report.json is not valid JSON: {error}", file=sys.stderr)
        return 2

    expected = report
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    # The sample carries one extra key describing itself; compare everything else.
    sample.pop("sample", None)

    problems = diff(expected, sample)
    if problems:
        for line in problems[:20]:
            print(f"  MISMATCH ui/fixtures/demo-report.json{line}")
        if len(problems) > 20:
            print(f"  ... and {len(problems) - 20} more")
        print(
            f"{len(problems)} value(s) in the committed sample disagree with the freshly built "
            "report. Run `python3 scripts/make_sample_report.py` and commit the result.",
            file=sys.stderr,
        )
        return 1

    # The sample must contain no fixture that the corpus does not have. This is the specific
    # fiction that shipped last time (`ledger-guard`).
    built_ids = {section["id"] for section in report.get("repos", [])}
    sample_ids = {section["id"] for section in sample.get("repos", [])}
    invented = sample_ids - built_ids
    if invented:
        print(f"  MISMATCH sample contains fixtures that do not exist: {sorted(invented)}", file=sys.stderr)
        return 1

    # The .js twin must wrap the same object, or a file:// open shows different numbers.
    js_text = sample_js.read_text(encoding="utf-8")
    payload = js_text.split("window.FAULTLINE_REPORT = ", 1)
    if len(payload) != 2:
        print("  MISMATCH ui/fixtures/demo-report.js does not assign window.FAULTLINE_REPORT", file=sys.stderr)
        return 1
    try:
        js_object = json.loads(payload[1].rstrip().rstrip(";"))
    except json.JSONDecodeError as error:
        print(f"  MISMATCH ui/fixtures/demo-report.js is not valid JSON: {error}", file=sys.stderr)
        return 1
    js_object.pop("sample", None)
    twin = diff(sample, js_object)
    if twin:
        for line in twin[:10]:
            print(f"  MISMATCH ui/fixtures/demo-report.js{line}", file=sys.stderr)
        return 1

    repos = len(report.get("repos", []))
    print(
        f"bundled sample matches the build: {repos} fixtures, "
        f"{report['summary']['mutants_total']} mutants, volatile fields ignored"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
