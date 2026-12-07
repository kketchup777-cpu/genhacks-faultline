#!/usr/bin/env python3
"""Quality gates for the Faultline benchmark.

`./eval.sh` must not print a cheerful table while the underlying discrimination is poor, so
these thresholds are enforced mechanically. Every gate is a claim the README makes, so a
failure here is a documentation bug as much as a code bug.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

GATES = (
    ("escape_precision", 0.95, "at least 19 in 20 claimed escapes must be confirmed by the independent audit"),
    ("escape_recall", 0.80, "at least 4 in 5 labelled signature bugs must be found"),
    ("verdict_accuracy", 1.00, "every fixture must land on the right FALSE GREEN/HARDENED verdict"),
    ("claim_drift_recall", 0.80, "at least 4 in 5 drifted README claims must be caught"),
    ("claim_drift_precision", 0.80, "at least 4 in 5 flagged README claims must really drift"),
)


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "ui/metrics.json")
    metrics = json.loads(path.read_text(encoding="utf-8"))
    failures: list[str] = []
    print("gate                          actual   required")
    for key, required, why in GATES:
        value = metrics.get(key)
        ok = value is not None and value >= required
        print(f"{key:29s} {('%.3f' % value) if value is not None else 'n/a':>6s}   >= {required:.2f}  {'ok' if ok else 'FAIL'}")
        if not ok:
            failures.append(f"{key}: {value} < {required} ({why})")

    separation = metrics.get("separation") or {}
    separated = bool(separation.get("separated"))
    print(
        f"{'trust separation':29s} {'yes' if separated else 'no':>6s}   "
        f"min hardened {separation.get('min_hardened')} > max weak {separation.get('max_weak')}"
    )
    if not separated:
        failures.append("weak and hardened fixtures do not separate by trust score")

    audited = metrics.get("audited_findings", 0)
    print(f"{'independently audited':29s} {audited:>6d}   >= 1")
    if not audited:
        failures.append("no finding was independently audited (scripts/verify_findings.py)")

    runtime = metrics.get("runtime_seconds") or 0
    budget = float((metrics.get("budget_seconds") or 240))
    print(f"{'runtime (s)':29s} {runtime:>6.1f}   <= {budget:.0f}")
    if runtime > budget:
        failures.append(f"runtime {runtime:.1f}s exceeds the {budget:.0f}s budget")

    print("")
    if failures:
        for failure in failures:
            print(f"GATE FAILED: {failure}", file=sys.stderr)
        return 1
    print("all gates passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
