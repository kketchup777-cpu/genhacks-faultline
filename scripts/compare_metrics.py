#!/usr/bin/env python3
"""Compare two metric files and fail if the benchmark is not reproducible."""

from __future__ import annotations

import json
import sys
from pathlib import Path

VOLATILE = {"runtime_seconds"}


def flatten(payload: dict, prefix: str = "") -> dict:
    flat: dict = {}
    for key, value in payload.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, name + "."))
        elif isinstance(value, list):
            flat[name] = json.dumps(value, sort_keys=True)
        else:
            flat[name] = value
    return flat


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("usage: compare_metrics.py first.json second.json", file=sys.stderr)
        return 2
    first = flatten(json.loads(Path(argv[1]).read_text(encoding="utf-8")))
    second = flatten(json.loads(Path(argv[2]).read_text(encoding="utf-8")))
    if set(first) != set(second):
        print(
            "metrics shape differs: "
            f"only-first={sorted(set(first) - set(second))} only-second={sorted(set(second) - set(first))}",
            file=sys.stderr,
        )
        return 1
    differences = []
    for key in sorted(first):
        if key in VOLATILE or key.endswith(".runtime_seconds") or key.endswith("runtime"):
            continue
        if first[key] != second[key]:
            differences.append(f"  {key}: {first[key]!r} -> {second[key]!r}")
    if differences:
        print("metrics are NOT reproducible:", file=sys.stderr)
        print("\n".join(differences), file=sys.stderr)
        return 1
    print(f"reproducible: {len(first)} metric values identical across two runs (runtime excluded)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
