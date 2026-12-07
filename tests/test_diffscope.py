"""Tests for diff-scoped mutation (`scan --base`).

The feature exists for one workflow: reviewing a pull request. So the tests build a real,
throw-away git repository, make a real commit history, and check that Faultline breaks only the
lines the second commit touched — not the whole project.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from faultline import diffscope, engine, mutator

# A tiny project with two functions. Only `late_fee` is touched by the second commit.
BASE_MODULE = '''
"""Billing helpers."""

FEE_CAP = 25.0


def late_fee(base, rate, days):
    """Return the late fee for an overdue invoice."""
    raw = base * rate * days
    return abs(min(raw, FEE_CAP))


def untouched(amount):
    """This function is not part of the diff, so it must never be mutated."""
    return amount * 3
'''

PATCHED_MODULE = '''
"""Billing helpers."""

FEE_CAP = 30.0


def late_fee(base, rate, days):
    """Return the late fee for an overdue invoice."""
    raw = base * rate * days
    return abs(min(raw, FEE_CAP))


def untouched(amount):
    """This function is not part of the diff, so it must never be mutated."""
    return amount * 3
'''

TESTS = """
import unittest

from billing import fees


class FeeTests(unittest.TestCase):
    def test_late_fee_is_positive(self):
        self.assertGreater(fees.late_fee(100, 0.02, 3), 0)

    def test_untouched(self):
        self.assertEqual(fees.untouched(2), 6)
"""

MANIFEST = {
    "id": "diff-fixture",
    "title": "Billing",
    "kind": "weak",
    "one_liner": "a PR that raises the cap",
    "story": "Only FEE_CAP changed.",
    "domain": "billing",
    "test_command": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"],
    "expected_verdict": "FALSE GREEN",
    "gt_escapes": [],
    "gt_claims": [],
}


def _git(root: Path, *args: str) -> str:
    env = dict(os.environ)
    # A commit must not depend on the machine's git identity.
    env.update(
        {
            "GIT_AUTHOR_NAME": "Faultline Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Faultline Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        }
    )
    completed = subprocess.run(
        ["git", *args],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    if completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{completed.stdout}")
    return completed.stdout


def _build_repo(root: Path) -> None:
    (root / "billing").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "billing" / "__init__.py").write_text("", encoding="utf-8")
    (root / "billing" / "fees.py").write_text(textwrap.dedent(BASE_MODULE).lstrip("\n"), encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "test_fees.py").write_text(textwrap.dedent(TESTS).lstrip("\n"), encoding="utf-8")
    (root / "faultline.json").write_text(json.dumps(MANIFEST), encoding="utf-8")

    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial: add billing helpers")

    # The PR: one constant changes.
    (root / "billing" / "fees.py").write_text(textwrap.dedent(PATCHED_MODULE).lstrip("\n"), encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "PR: raise the fee cap to 30")


class ParseDiffTests(unittest.TestCase):
    def test_added_and_modified_and_deleted_files(self) -> None:
        diff = textwrap.dedent(
            """\
            diff --git a/pkg/x.py b/pkg/x.py
            --- a/pkg/x.py
            +++ b/pkg/x.py
            @@ -10,0 +11,3 @@ def f():
            +a
            +b
            +c
            @@ -20 +23,2 @@
            -old
            +new1
            +new2
            diff --git a/new.py b/new.py
            new file mode 100644
            --- /dev/null
            +++ b/new.py
            @@ -0,0 +1,2 @@
            +x
            +y
            diff --git a/gone.py b/gone.py
            deleted file mode 100644
            --- a/gone.py
            +++ /dev/null
            @@ -1,5 +0,0 @@
            -a
            """
        )
        scope = diffscope.parse_unified_diff(diff)
        self.assertEqual(sorted(scope.lines["pkg/x.py"]), [11, 12, 13, 23, 24])
        self.assertEqual(sorted(scope.lines["new.py"]), [1, 2])
        self.assertEqual(scope.added_files, ["new.py"])
        self.assertEqual(scope.deleted_files, ["gone.py"])
        self.assertNotIn("gone.py", scope.lines)
        self.assertEqual(scope.changed_line_count, 7)
        self.assertIn("7 changed lines in 2 files", scope.describe())

    def test_unified_zero_counts(self) -> None:
        """A `+N` hunk with no count means exactly one line."""
        scope = diffscope.parse_unified_diff(
            "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"
        )
        self.assertEqual(scope.lines["a.py"], {1})


class ChangedLinesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        _build_repo(cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_scope_covers_only_the_changed_constant(self) -> None:
        scope = diffscope.changed_lines(self.root, "HEAD~1")
        self.assertIn("billing/fees.py", scope.lines)
        lines = scope.lines["billing/fees.py"]
        self.assertEqual(len(lines), 1, lines)
        # The changed line is the FEE_CAP assignment, line 3 of the new file (1-based).
        self.assertEqual(lines, {3})
        self.assertNotIn("tests/test_fees.py", scope.lines)
        self.assertEqual(scope.changed_line_count, 1)

    def test_unknown_ref_is_a_clear_error_not_a_silent_whole_repo_run(self) -> None:
        with self.assertRaises(diffscope.DiffScopeError) as caught:
            diffscope.changed_lines(self.root, "no-such-ref")
        message = str(caught.exception)
        self.assertIn("no-such-ref", message)
        self.assertIn("--base", message)

    def test_non_git_directory_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(diffscope.DiffScopeError) as caught:
                diffscope.changed_lines(Path(tmp), "HEAD")
            self.assertIn("not a git repository", str(caught.exception))

    def test_mutants_are_restricted_to_scoped_lines(self) -> None:
        scope = diffscope.changed_lines(self.root, "HEAD~1")
        scoped = mutator.generate_mutants(
            "diff-fixture", self.root, only_lines=scope.lines, max_total=400
        )
        self.assertTrue(scoped, "the changed constant should yield at least one mutant")
        for mutant in scoped:
            self.assertEqual(mutant.relpath, "billing/fees.py")
            self.assertIn(mutant.line, scope.lines["billing/fees.py"])

        unscoped = mutator.generate_mutants("diff-fixture", self.root, max_total=400)
        self.assertGreater(
            len(unscoped),
            len(scoped),
            "whole-repo mutation must find more than the diff does",
        )
        self.assertTrue(
            any(m.function == "untouched" for m in unscoped),
            "the untouched function is mutable in a whole-repo run",
        )
        self.assertFalse(
            any(m.function == "untouched" for m in scoped),
            "the untouched function must never be mutated in a diff run",
        )

    def test_report_records_the_scope(self) -> None:
        section = engine.analyze_path(self.root, jobs=2, base="HEAD~1")
        scope = section["diff_scope"]
        self.assertIsNotNone(scope, "scan --base must record what it scoped to")
        self.assertEqual(scope["base"], "HEAD~1")
        self.assertEqual(scope["changed_lines"], 1)
        self.assertEqual(scope["files"], ["billing/fees.py"])
        self.assertGreater(section["counts"]["mutants"], 0)
        self.assertLessEqual(section["counts"]["mutants"], 400)
        # The one changed line is a bare constant, so the mutant on it is a constant edit: this
        # is the shape a real "bump the limit" PR has, and without an operator for it the
        # diff-scoped run would have found nothing to break.
        operators = {entry["operator"] for entry in section["failures"]}
        self.assertEqual(operators, {"constant_rescale"}, operators)

    def test_report_without_base_has_no_scope(self) -> None:
        section = engine.analyze_path(self.root, jobs=2)
        self.assertIsNone(section["diff_scope"])
        self.assertGreater(section["counts"]["mutants"], 1)


if __name__ == "__main__":
    unittest.main()
