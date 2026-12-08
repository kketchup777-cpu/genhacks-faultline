"""Tests for the isolated runner, the differential oracle, and counter-test synthesis.

The three modules are tested together on purpose: the product's claim is that they form one
chain (inject -> run -> prove -> repair), and a break anywhere in that chain would otherwise
show up as a mysterious benchmark number.
"""

from __future__ import annotations

import ast
import io
import json
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from faultline import cli, countertest, mutator, oracle, runner

FIXTURE = {
    "pkg/__init__.py": "",
    "pkg/fees.py": '''
        """Late fees for overdue invoices."""

        FEE_CAP = 25.0


        def late_fee(base, rate, days):
            raw = base * rate * days
            return abs(min(raw, FEE_CAP))


        def is_overdue(days, limit=30):
            if days >= limit:
                return True
            return False
        ''',
    "tests/__init__.py": "",
    "tests/test_fees.py": '''
        import unittest

        from pkg import fees


        class FeeTests(unittest.TestCase):
            def test_fee_is_positive(self):
                self.assertGreater(fees.late_fee(100, 0.02, 3), 0)

            def test_cap_is_not_exceeded(self):
                self.assertLessEqual(abs(fees.late_fee(10_000, 1.0, 10)), fees.FEE_CAP)
        ''',
}

COMMAND = ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"]


class PytestSummaryTests(unittest.TestCase):
    def test_quiet_pytest_counts_executed_tests_not_warnings_or_skips(self):
        for output, code, counts in (
            ("12 passed in 0.02s", 0, (12, 0)),
            ("=== 1 failed, 3 passed, 2 skipped, 1 warning in 0.31s ===", 1, (4, 1)),
            ("3 skipped in 0.04s", 0, (0, 0)),
        ):
            with self.subTest(output=output):
                self.assertEqual(runner._parse_counts(output, "pytest", code), counts)


class ChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        for relpath, body in FIXTURE.items():
            path = cls.root / relpath
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(body).lstrip("\n"), encoding="utf-8")
        cls.mutants = mutator.generate_mutants("fixture", cls.root, max_total=60)
        cls.results = runner.run_mutants(cls.root, cls.mutants, COMMAND, jobs=4, timeout=60)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_baseline_is_green(self) -> None:
        suite = runner.baseline_suite(self.root, COMMAND)
        self.assertTrue(suite.green, suite.output_tail)
        self.assertEqual(suite.tests_run, 2)
        self.assertEqual(suite.failed, 0)

    def test_corpus_directory_is_untouched(self) -> None:
        before = (self.root / "pkg" / "fees.py").read_text(encoding="utf-8")
        runner.run_mutants(self.root, self.mutants[:4], COMMAND, jobs=2)
        after = (self.root / "pkg" / "fees.py").read_text(encoding="utf-8")
        self.assertEqual(before, after)
        self.assertFalse(any(self.root.rglob("test_faultline_counter.py")))

    def test_statuses_are_from_the_contract(self) -> None:
        allowed = {"killed", "survived", "invalid", "timeout"}
        self.assertTrue(self.results)
        for result in self.results:
            self.assertIn(result.status, allowed, result.mutant.id)

    def test_catchable_mutant_is_killed_and_uncovered_mutant_survives(self) -> None:
        by_key = {(result.mutant.operator, result.mutant.function): result for result in self.results}
        # `return None` from late_fee breaks a test that asserts a positive number...
        killed = by_key[("return_none", "late_fee")]
        self.assertEqual(killed.status, "killed")
        self.assertTrue(killed.failed_tests)
        # ...but the same operator inside is_overdue() is never called by any test.
        self.assertEqual(by_key[("return_none", "is_overdue")].status, "survived")
        # Dropping abs() is invisible: no test uses a negative input.
        self.assertEqual(by_key[("abs_strip", "late_fee")].status, "survived")

    def test_oracle_separates_real_from_equivalent(self) -> None:
        cache: dict = {}
        evidence = {
            result.mutant.id: oracle.evaluate(self.root, result.mutant, cache)
            for result in self.results
            if result.status == "survived"
        }
        self.assertTrue(evidence)
        statuses = {entry.status for entry in evidence.values()}
        self.assertTrue(statuses <= {"real", "equivalent", "unproven"}, statuses)
        # abs() with no negative input is still a real bug once probed with negatives.
        abs_evidence = [
            entry for mutant_id, entry in evidence.items() if "abs_strip" in mutant_id
        ]
        self.assertTrue(abs_evidence)
        self.assertEqual(abs_evidence[0].status, "real")
        self.assertTrue(abs_evidence[0].divergences)
        # The oracle must record concrete inputs, not just a verdict.
        first = abs_evidence[0].divergences[0]
        self.assertIn("args", first)
        self.assertNotEqual(first["expected"], first["actual"])

    def test_countertest_is_executed_on_both_sides(self) -> None:
        cache: dict = {}
        survivor = next(r for r in self.results if r.mutant.operator == "abs_strip")
        evidence = oracle.evaluate(self.root, survivor.mutant, cache)
        outcome = countertest.synthesize(self.root, survivor.mutant, evidence, COMMAND)
        self.assertTrue(outcome.verified, outcome.reason)
        self.assertTrue(outcome.passes_on_original)
        self.assertTrue(outcome.fails_on_mutant)
        self.assertGreaterEqual(outcome.cases, 1)
        ast.parse(outcome.snippet)
        self.assertIn("assertAlmostEqual", outcome.snippet)

    def test_countertest_rejects_unproven_evidence(self) -> None:
        survivor = next(r for r in self.results if r.mutant.operator == "abs_strip")
        empty = oracle.Evidence(status="unproven", probes=0, reason="no probes")
        outcome = countertest.synthesize(self.root, survivor.mutant, empty, COMMAND)
        self.assertFalse(outcome.verified)
        self.assertIn("divergence", outcome.reason)

    def test_unbuildable_probes_are_unproven_not_equivalent(self) -> None:
        """If every probe raises before returning, equivalence must not be claimed."""
        body = (
            'class Report:\n'
            '    """A value object the probe grid cannot construct."""\n'
            '\n'
            '    def __init__(self, speed: float) -> None:\n'
            '        self.speed = speed\n'
            '\n'
            '\n'
            'def analyse(report):\n'
            '    """Take an object the grid cannot construct."""\n'
            '    return report.speed * 2\n'
        )
        path = Path(self.root) / "pkg" / "needs_object.py"
        path.write_text(body, encoding="utf-8")
        mutants = mutator.generate_mutants("fixture", self.root, max_total=120)
        targets = [m for m in mutants if m.function == "analyse"]
        self.assertTrue(targets, "no mutant generated for the object-taking function")
        results = runner.run_mutants(self.root, targets[:2], COMMAND, jobs=1)
        cache: dict = {}
        checked = 0
        for result in results:
            if result.status != "survived":
                continue
            evidence = oracle.evaluate(self.root, result.mutant, cache)
            checked += 1
            self.assertNotEqual(
                evidence.status,
                "equivalent",
                "identical TypeErrors are not evidence of equivalent behaviour",
            )
        self.assertGreater(checked, 0)

    def test_compile_check_rejects_broken_source(self) -> None:
        self.assertIsNone(runner.compile_check("x = 1\n"))
        self.assertIsNotNone(runner.compile_check("def broken(:\n"))

    def test_invalid_mutants_are_excluded_from_the_denominator(self) -> None:
        broken = mutator.Mutant(
            id="fixture::pkg/fees.py::late_fee::negate_return::99",
            repo_id="fixture",
            relpath="pkg/fees.py",
            operator="negate_return",
            fault_class="sign_flip",
            function="late_fee",
            line=1,
            source="def late_fee(:\n    return 1\n",
            diff="-x\n+y",
            description="broken on purpose",
        )
        results = runner.run_mutants(self.root, [broken], COMMAND, jobs=1)
        self.assertEqual(results[0].status, "invalid")

    def test_timeout_is_reported_not_hidden(self) -> None:
        slow = mutator.Mutant(
            id="fixture::pkg/fees.py::late_fee::negate_return::98",
            repo_id="fixture",
            relpath="pkg/fees.py",
            operator="negate_return",
            fault_class="sign_flip",
            function="late_fee",
            line=1,
            source=(
                "import time\n\n\n"
                "def late_fee(base, rate, days):\n"
                "    time.sleep(30)\n"
                "    return 1.0\n"
            ),
            diff="-a\n+b",
            description="sleeps forever",
        )
        results = runner.run_mutants(self.root, [slow], COMMAND, jobs=1, timeout=2)
        self.assertEqual(results[0].status, "timeout")
        self.assertEqual(results[0].to_dict()["status"], "survived")


if __name__ == "__main__":
    unittest.main()


class OracleHonestyTests(unittest.TestCase):
    """A difference the *input* caused is not a behaviour change."""

    def test_original_raising_is_not_a_proven_bug(self) -> None:
        root = Path(tempfile.mkdtemp())
        try:
            (root / "pkg").mkdir()
            (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
            (root / "pkg" / "strict.py").write_text(
                textwrap.dedent(
                    '''
                    def loads(value):
                        """Only accept a str; anything else is a caller error."""
                        if not isinstance(value, str):
                            raise TypeError("expected str")
                        return value.upper()
                    '''
                ).lstrip("\n"),
                encoding="utf-8",
            )
            (root / "tests").mkdir()
            (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            (root / "tests" / "test_strict.py").write_text(
                textwrap.dedent(
                    """
                    import unittest
                    from pkg import strict


                    class T(unittest.TestCase):
                        def test_upper(self):
                            self.assertEqual(strict.loads("ab"), "AB")
                    """
                ).lstrip("\n"),
                encoding="utf-8",
            )
            mutants = [
                m
                for m in mutator.generate_mutants("tmp", root, max_total=40)
                if m.function == "loads" and m.operator == "return_none"
            ]
            self.assertTrue(mutants, "expected a return_none mutant for loads()")
            results = runner.run_mutants(root, mutants, COMMAND, jobs=1)
            cache: dict = {}
            for result in results:
                if result.status != "survived":
                    continue
                evidence = oracle.evaluate(root, result.mutant, cache)
                # The int grid cannot satisfy `isinstance(value, str)`, so the only differences
                # are the original's own TypeErrors. That must not be called a proven bug.
                if evidence.status == "real":
                    for divergence in evidence.divergences:
                        self.assertNotIn(
                            "TypeError",
                            str(divergence.get("expected")),
                            "a TypeError on the original side is not a behaviour change",
                        )
        finally:
            import shutil

            shutil.rmtree(root, ignore_errors=True)


class FailUnderTests(unittest.TestCase):
    """`--fail-under` is the CI contract: a score below the threshold must exit non-zero."""

    def test_exit_code_tracks_the_threshold(self) -> None:
        # Use a small real target instead of benchmarking the corpus twice in the unit suite.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relpath, body in FIXTURE.items():
                path = root / relpath
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(textwrap.dedent(body).lstrip('\n'))
            for threshold, flag, expected in ((101, '--json', 1), (0, '--quiet', 0)):
                with self.subTest(flag=flag), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                    code = cli.main(['scan', str(root), flag, '--jobs', '2', '--fail-under', str(threshold)])
                    self.assertEqual(code, expected)
                    if flag == '--json':
                        self.assertLess(json.loads(out.getvalue())['trust_score'], threshold)

    def test_invalid_baseline_exits_two_in_both_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for flag, red in (('--quiet', False), ('--json', True)):
                if red:
                    (root / 'test_red.py').write_text('import unittest\nclass T(unittest.TestCase):\n'
                                                      '    def test_red(self): self.fail()\n')
                with self.subTest(flag=flag), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                    code = cli.main(['scan', str(root), flag, '--fail-under', '99', '--out', str(root/'out')])
                    self.assertEqual(code, 2)
                    self.assertIn('mutation testing skipped', err.getvalue())
                    built = json.loads((root/'out'/'report.json').read_text())
                    self.assertEqual(built['summary']['trust_score'], 0)
                    if flag == '--json':
                        self.assertEqual(json.loads(out.getvalue())['verdict'], 'BASELINE FAILED')
                    else:
                        self.assertIn('no tests counted', out.getvalue())

    def test_cli_labels_unknown_survivor_needs_review(self) -> None:
        from faultline.report import finalize_section

        section = finalize_section({
            'title': 'target', 'suite': {'tests_run': 1, 'green': True, 'exit_code': 0},
            'counts': {'killed': 1, 'survived': 1, 'mutants': 2},
            'failures': [{'status': 'survived', 'proof': 'unproven'}],
        })
        with redirect_stdout(io.StringIO()) as out:
            cli._print_repo(section, verbose=True)
        self.assertIn('NEEDS REVIEW', out.getvalue())
        self.assertIn('INSUFFICIENT EVIDENCE', out.getvalue())
        self.assertNotIn('  ESCAPE ', out.getvalue())
