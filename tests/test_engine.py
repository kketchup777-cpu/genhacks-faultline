"""End-to-end tests for the engine: a synthetic weak/hardened pair, not the real corpus.

The real corpus is scored separately by `./eval.sh`. This test keeps the engine honest on its
own terms: correct report shape, correct plumbing of survivor→oracle→counter-test, and the
weak/hardened separation the product is sold on.
"""

from __future__ import annotations

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from faultline import claim_drift, diffscope, engine, report

WEAK_MODULE = '''
"""Wind abort gate."""

MAX_WIND = 20.0


def should_abort(speed, gust_factor=1.2):
    """Abort a flight when the effective wind is too strong."""
    effective = speed * gust_factor
    return effective > MAX_WIND


def margin(speed, limit=MAX_WIND):
    """Headroom between the current wind and the limit."""
    return limit - speed
'''

WEAK_TESTS = '''
import unittest
from drone import guard


class GuardTests(unittest.TestCase):
    def test_returns_something(self):
        self.assertIsNotNone(guard.should_abort(1.0))

    def test_verdict_is_a_bool(self):
        self.assertIn(guard.should_abort(5.0), (True, False))

    def test_margin_is_a_number(self):
        self.assertGreater(abs(guard.margin(3.0)), 0)
'''

HARDENED_MODULE = '''
"""Wind abort gate."""

MAX_WIND = 20.0


def should_abort(speed, gust_factor=1.2):
    """Abort a flight when the effective wind is too strong."""
    effective = speed * gust_factor
    return effective > MAX_WIND


def margin(speed, limit=MAX_WIND):
    """Headroom between the current wind and the limit."""
    return limit - speed
'''

HARDENED_TESTS = '''
import unittest
from drone import guard


class GuardTests(unittest.TestCase):
    def test_calm_wind_does_not_abort(self):
        self.assertFalse(guard.should_abort(5.0))

    def test_strong_wind_aborts(self):
        self.assertTrue(guard.should_abort(30.0))

    def test_boundary_is_exclusive(self):
        # 20 / 1.0 is exactly the limit: not above it, so no abort.
        self.assertFalse(guard.should_abort(20.0, 1.0))
        self.assertTrue(guard.should_abort(20.0001, 1.0))

    def test_gust_factor_scales_the_decision(self):
        self.assertTrue(guard.should_abort(11.0, 2.0))
        self.assertFalse(guard.should_abort(9.0, 2.0))

    def test_margin_is_signed(self):
        self.assertEqual(guard.margin(15.0), 5.0)
        self.assertEqual(guard.margin(25.0), -5.0)

    def test_margin_default_uses_the_constant(self):
        self.assertEqual(guard.margin(0.0), guard.MAX_WIND)
'''

MANIFEST = {
    "title": "Wind gate",
    "one_liner": "AI PR — abort a flight when the wind is too strong",
    "story": "The gate is a single comparison against a tuned limit.",
    "domain": "drone",
    "test_command": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"],
}


def _fixture(root: Path, slug: str, *, kind: str, tests: str, readme: str) -> Path:
    path = root / slug
    (path / "drone").mkdir(parents=True, exist_ok=True)
    (path / "tests").mkdir(parents=True, exist_ok=True)
    (path / "drone" / "__init__.py").write_text("", encoding="utf-8")
    module = WEAK_MODULE if kind == "weak" else HARDENED_MODULE
    (path / "drone" / "guard.py").write_text(textwrap.dedent(module).lstrip("\n"), encoding="utf-8")
    (path / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (path / "tests" / "test_guard.py").write_text(textwrap.dedent(tests).lstrip("\n"), encoding="utf-8")
    (path / "README.md").write_text(textwrap.dedent(readme).lstrip("\n"), encoding="utf-8")
    manifest = dict(MANIFEST, id=slug, kind=kind)
    manifest["expected_verdict"] = "FALSE GREEN" if kind == "weak" else "HARDENED"
    manifest["gt_escapes"] = []
    manifest["gt_claims"] = []
    (path / "faultline.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name) / "corpus"
        root.mkdir(parents=True)
        _fixture(
            root,
            "wind-weak",
            kind="weak",
            tests=WEAK_TESTS,
            readme="""# Wind gate

The gate aborts above 40 m/s so the airframe is never stressed.

Run `python -m drone.guard --strict` to fail the build on drift.
""",
        )
        _fixture(
            root,
            "wind-hardened",
            kind="hardened",
            tests=HARDENED_TESTS,
            readme="""# Wind gate

MAX_WIND is 20.0 m/s; the gate aborts above that limit.
""",
        )
        cls.corpus = root
        cls.specs = engine.discover_repos(root)
        cls.report = engine.analyze_corpus(root, jobs=4)
        cls.sections = {section["id"]: section for section in cls.report["repos"]}

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_discovery_is_ordered_and_complete(self) -> None:
        self.assertEqual([spec.id for spec in self.specs], ["wind-hardened", "wind-weak"])

    def test_every_section_has_schema_fields(self) -> None:
        for section in self.report["repos"]:
            for key in (
                "id",
                "title",
                "kind",
                "suite",
                "counts",
                "failures",
                "claims",
                "repair",
                "real_escapes",
                "kill_rate",
                "trust_score",
                "verdict",
                "headline",
            ):
                self.assertIn(key, section, key)
            self.assertEqual(
                section["counts"]["killed"] + section["counts"]["survived"] + section["counts"]["invalid"],
                section["counts"]["mutants"],
            )

    def test_weak_fixture_reports_proven_escapes(self) -> None:
        weak = self.sections["wind-weak"]
        proven = [entry for entry in weak["failures"] if entry.get("proof") == "real"]
        self.assertGreater(len(proven), 0)
        self.assertEqual(weak["verdict"], "FALSE GREEN")
        # every reported escape must carry a diff and a plain-English reason
        for entry in proven:
            self.assertTrue(entry["diff"])
            self.assertTrue(entry["description"])
            self.assertIn(entry["fault_class"], [item["id"] for item in self.report["fault_classes"]])

    def test_hardened_fixture_scores_higher_than_weak(self) -> None:
        weak = self.sections["wind-weak"]["trust_score"]
        hardened = self.sections["wind-hardened"]["trust_score"]
        self.assertGreater(hardened, weak)

    def test_countertests_are_verified_before_being_counted(self) -> None:
        for section in self.report["repos"]:
            verified = [
                entry for entry in section["failures"] if (entry.get("countertest") or {}).get("verified")
            ]
            self.assertEqual(len(verified), section["repair"]["countertests_verified"])
            for entry in verified:
                self.assertIn("def test_", entry["countertest"]["snippet"])

    def test_claims_are_plumbed_through(self) -> None:
        weak = self.sections["wind-weak"]
        self.assertTrue(weak["claims"])
        self.assertTrue(all(claim["status"] in {"verified", "drift", "unverifiable"} for claim in weak["claims"]))

    def test_summary_is_consistent_with_sections(self) -> None:
        summary = self.report["summary"]
        self.assertEqual(summary["repos_scanned"], 2)
        self.assertEqual(
            summary["killed"],
            sum(section["counts"]["killed"] for section in self.report["repos"]),
        )
        self.assertEqual(
            summary["real_escapes"],
            sum(section["real_escapes"] for section in self.report["repos"]),
        )
        self.assertLessEqual(summary["trust_score"], 100)
        self.assertGreaterEqual(summary["trust_score"], 0)

    def test_report_round_trips_through_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            json_path, js_path = report.write_report(self.report, Path(tmp))
            reloaded = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["summary"], self.report["summary"])
            self.assertTrue(js_path.read_text(encoding="utf-8").startswith("// Generated by Faultline"))


class SelfScanTests(unittest.TestCase):
    """Faultline must survive a real repository: its own.

    This is the test that would have caught the ``STATE_ESCAPED = "escaped"`` crash. Scanning
    arbitrary Python means every constant in somebody else's source is input, and a cap-shaped
    name holding a string used to reach ``float()`` unguarded deep inside claim drift. The corpus
    fixtures are all well-typed, so no fixture could ever have exercised it.

    Claim extraction is the part that reads foreign source most aggressively, and the rest of a
    self-scan depends on a green suite plus a diff base that a unit test cannot guarantee, so the
    assertion is: extraction over this repository succeeds and reports. ``scripts/field.sh``
    covers the full end-to-end path against third-party repositories.
    """

    def test_own_repository_claim_extraction_does_not_crash(self) -> None:
        root = Path(__file__).resolve().parent.parent
        claims = claim_drift.extract_claims(root)
        self.assertIsInstance(claims, list)

    def test_own_repository_constants_include_non_numeric_ones(self) -> None:
        # Guards the guard: if this repository ever loses its string-typed CAP/MAX constant, the
        # test above stops proving anything and this one says so out loud.
        root = Path(__file__).resolve().parent.parent
        scan = claim_drift._scan_package(root)
        odd = [
            constant
            for constant in scan.constants
            if claim_drift._is_cap_name(constant.name)
            and claim_drift._numeric(constant.value) is None
        ]
        self.assertTrue(odd, "no non-numeric cap-like constant left to exercise the guard")

    def test_own_repository_scan_reaches_a_report(self) -> None:
        # Exercise a real self-scan without recursively running this test. Bound the mutation
        # scope to one real constant, so the same test is cheap inside a target sandbox with no .git.
        root = Path(__file__).resolve().parent.parent
        source = 'faultline/engine.py'
        line = next(i for i, text in enumerate((root / source).read_text().splitlines(), 1)
                    if text.startswith('TEST_TIMEOUT ='))
        scope = diffscope.DiffScope('test-base', 'test-head', {source: {line}})
        spec = engine.RepoSpec('self', 'Self scan', 'unknown', '', '',
                               [sys.executable, '-m', 'unittest', 'tests.test_mutator', '-q'], root)
        section = engine.analyze_repo(spec, jobs=1, scope=scope)
        self.assertTrue(section['suite_green'], section['suite'])
        self.assertIn("counts", section)
        self.assertGreater(section["suite"]["tests_run"], 0, "own suite did not run")


class UntestedBaselineTests(unittest.TestCase):
    """A suite that never ran must never be scored, and never be congratulated.

    The blind review found `scan . --base HEAD~1` reporting 92/100 A "MOSTLY TESTED" with the
    headline "the suite caught all 12 injected regressions" on a repo where the baseline suite
    did not run at all. Two independent causes: a pytest guess with no pytest installed, and
    `considered == 0` being scored as perfect detection. For a tool whose product is catching
    false greens, producing one itself is the worst possible bug.
    """

    def _section(self, *, tests_run: int, exit_code: int, killed: int, survivors: int, proof: str) -> dict:
        return {
            "id": "x",
            "title": "x",
            "kind": "weak",
            "suite": {"tests_run": tests_run, "exit_code": exit_code, "green": exit_code == 0},
            "counts": {
                "mutants": killed + survivors,
                "killed": killed,
                "survived": survivors,
                "invalid": 0,
            },
            "failures": [{"status": "survived", "proof": proof} for _ in range(survivors)],
            "claims": [],
            "claim_counts": {"drift": 0, "total": 0},
        }

    def test_red_baseline_with_no_provable_evidence_is_not_a_passing_grade(self) -> None:
        section = report.finalize_section(
            self._section(tests_run=0, exit_code=1, killed=0, survivors=12, proof="unproven")
        )
        self.assertEqual(section["trust_score"], 0, section)
        self.assertEqual(section["grade"], "F")
        self.assertEqual(section["verdict"], report.STATE_UNTESTED_VERDICT)
        self.assertNotIn("caught all", section["headline"])
        self.assertIn("did not run", section["headline"])

    def test_zero_tests_with_a_green_exit_is_still_untrustworthy(self) -> None:
        # A suite that reports success while running nothing is the archetypal false green.
        section = report.finalize_section(
            self._section(tests_run=0, exit_code=0, killed=0, survivors=5, proof="unproven")
        )
        self.assertNotIn("caught all", section["headline"])
        self.assertFalse(section['suite_green'])
        self.assertEqual((section['trust_score'], section['grade'], section['verdict']),
                         (0, 'F', report.STATE_UNTESTED_VERDICT))

    def test_invalid_baseline_skips_mutation(self) -> None:
        for red in (False, True):
            with self.subTest(red=red), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                if red:
                    (root / 'test_broken.py').write_text(
                        'import unittest\nclass T(unittest.TestCase):\n'
                        '    def test_red(self): self.fail("baseline failure")\n'
                    )
                with (patch.object(engine.mutator, 'generate_mutants') as generate,
                      patch.object(engine.runner, 'run_mutants') as run):
                    section = engine.analyze_path(root, test_command=['{python}', '-m', 'unittest'])
                generate.assert_not_called()
                run.assert_not_called()
                self.assertEqual(section['counts']['mutants'], 0)
                self.assertEqual(section['verdict'], report.STATE_BASELINE_FAILED if red
                                 else report.STATE_UNTESTED_VERDICT)
                self.assertEqual((section['trust_score'], section['grade']), (0, 'F'))

    def test_caught_all_is_only_claimed_when_everything_was_caught(self) -> None:
        section = report.finalize_section(
            self._section(tests_run=14, exit_code=0, killed=6, survivors=0, proof="real")
        )
        self.assertEqual(section["trust_score"], 100)
        self.assertIn("caught all 6", section["headline"])

    def test_a_half_caught_suite_is_not_told_it_caught_everything(self) -> None:
        section = report.finalize_section(
            self._section(tests_run=10, exit_code=0, killed=3, survivors=3, proof="unproven")
        )
        self.assertNotIn("caught all", section["headline"])

    def test_pytest_is_not_guessed_when_it_is_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[project]\nname='x'\n")
            for available in (False, True):
                with patch.object(engine, '_pytest_available', return_value=available):
                    self.assertIn('pytest' if available else 'unittest', engine._guess_command(root))

    def test_pyproject_repo_without_pytest_still_runs_its_unittest_suite(self) -> None:
        # End to end: the exact shape of the blind-review repro (faultline itself has a
        # pyproject.toml and no pytest on a typical judge laptop).
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[project]\nname='x'\n")
            (root / "pkg").mkdir()
            (root / "pkg" / "__init__.py").write_text("")
            (root / "pkg" / "core.py").write_text(
                "FEE_CAP = 25.0\n\n\ndef charge(raw):\n    return min(raw, FEE_CAP)\n"
            )
            (root / "tests").mkdir()
            # unittest discovery must also work for a tests/ directory with no __init__.py.
            (root / "tests" / "test_core.py").write_text(
                "import unittest\nfrom pkg.core import charge\n\n\n"
                "class T(unittest.TestCase):\n    def test_charge(self):\n"
                "        self.assertEqual(charge(10), 10)\n"
            )
            with patch.object(engine, '_pytest_available', return_value=False):
                section = engine.analyze_path(root)
        self.assertEqual(section["suite"]["exit_code"], 0, section["suite"])
        self.assertEqual(section["suite"]["tests_run"], 1, "the baseline suite did not run")


if __name__ == "__main__":
    unittest.main()
