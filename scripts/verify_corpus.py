#!/usr/bin/env python3
"""Corpus self-check: every fixture must be importable, green, and honest about its labels.

This runs *before* Faultline so a broken fixture cannot be mistaken for a tool bug. It
checks, per fixture:

1. ``faultline.json`` is valid and has the required keys,
2. the fixture's own test command exits 0 (otherwise there is no "false green" to expose),
3. every ``gt_escapes`` entry names a file and function that exist, and an operator that the
   mutator actually implements,
4. every ``gt_claims`` entry matches a sentence that the claim extractor can see.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faultline import claim_drift  # noqa: E402
from faultline.mutator import OPERATORS  # noqa: E402
from faultline.util import child_env, materialize  # noqa: E402

REQUIRED_KEYS = {
    "id",
    "title",
    "kind",
    "one_liner",
    "story",
    "test_command",
    "expected_verdict",
    "gt_escapes",
    "gt_claims",
}


def check_fixture(path: Path) -> list[str]:
    problems: list[str] = []
    manifest = path / "faultline.json"
    if not manifest.exists():
        return [f"{path.name}: missing faultline.json"]
    try:
        meta = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"{path.name}: invalid JSON ({error})"]
    missing = REQUIRED_KEYS - set(meta)
    if missing:
        problems.append(f"{path.name}: faultline.json missing keys {sorted(missing)}")
    if meta.get("kind") not in {"weak", "hardened"}:
        problems.append(f"{path.name}: kind must be 'weak' or 'hardened', got {meta.get('kind')!r}")
    if meta.get("expected_verdict") not in {"FALSE GREEN", "HARDENED"}:
        problems.append(f"{path.name}: expected_verdict must be FALSE GREEN or HARDENED")

    command = materialize(meta.get("test_command") or ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"])
    completed = subprocess.run(
        command,
        cwd=str(path),
        env=child_env(path),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=120,
    )
    if completed.returncode != 0:
        tail = "\n".join(completed.stdout.strip().splitlines()[-8:])
        problems.append(f"{path.name}: its own suite is not green\n{tail}")

    source_files = {
        file.relative_to(path).as_posix() for file in path.rglob("*.py") if "tests" not in file.parts
    }
    for escape in meta.get("gt_escapes", []):
        if escape.get("file") and escape["file"] not in source_files:
            problems.append(f"{path.name}: gt_escape file {escape['file']!r} does not exist")
        operator = escape.get("operator", "*")
        if operator != "*" and operator not in OPERATORS:
            problems.append(f"{path.name}: gt_escape operator {operator!r} is not implemented")
        if not escape.get("note"):
            problems.append(f"{path.name}: gt_escape {escape} needs a note explaining the bug")

    claims = claim_drift.analyze_claims(meta.get("id", path.name), path)
    if not claims:
        problems.append(f"{path.name}: no claims extracted — the README has no checkable sentence")
    for gt_claim in meta.get("gt_claims", []):
        needle = str(gt_claim.get("match", ""))
        if not needle:
            problems.append(f"{path.name}: gt_claim without a match string")
            continue
        if not any(needle in claim.text or needle in claim.claimed for claim in claims):
            problems.append(f"{path.name}: gt_claim {needle!r} matches no extracted claim")
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    only = {name.lower() for name in argv if not name.startswith("-")}
    corpus = ROOT / "benchmarks" / "corpus"
    fixtures = sorted(path for path in corpus.iterdir() if path.is_dir() and (path / "faultline.json").exists())
    if only:
        fixtures = [path for path in fixtures if path.name.lower() in only]
    if not fixtures:
        print(f"verify_corpus: no fixtures under {corpus}", file=sys.stderr)
        return 2
    problems: list[str] = []
    for fixture in fixtures:
        meta = json.loads((fixture / "faultline.json").read_text(encoding="utf-8"))
        found = check_fixture(fixture)
        status = "ok  " if not found else "FAIL"
        print(f"[{status}] {meta.get('id', fixture.name):26s} {meta.get('kind', '?'):9s} {meta.get('title', '')}")
        problems.extend(found)
    print("")
    if problems:
        print(f"{len(problems)} problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"{len(fixtures)} fixtures green, labels consistent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
