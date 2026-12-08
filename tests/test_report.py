"""Tests for report assembly, the trust score, and the benchmark scorer.

The trust score is a *published formula*, so it is tested against hand-computed values. If the
formula in `report.py` and the formula in the README ever disagree, this test is the tripwire.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from faultline import report as report_mod
from scripts import check_doc_numbers as doc_numbers, score as score_mod


def _failure(**overrides) -> dict:
    base = {
        "mutant_id": "r::pkg/m.py::f::abs_strip::0",
        "operator": "abs_strip",
        "fault_class": "sign_flip",
        "function": "f",
        "file": "pkg/m.py",
        "line": 3,
        "status": "survived",
        "proof": "real",
        "mock_shadowed": False,
        "diff": "-a\n+b",
        "description": "removes abs()",
        "detected_by": [],
    }
    base.update(overrides)
    return base


def _section(**overrides) -> dict:
    section = {
        "id": "demo",
        "title": "Demo",
        "kind": "weak",
        "one_liner": "a PR",
        "story": "a story",
        "test_command": "python -m unittest",
        "suite": {"command": "python -m unittest", "exit_code": 0, "tests_run": 5, "failed": 0, "green": True},
        "counts": {"mutants": 10, "killed": 6, "survived": 4, "invalid": 0},
        "failures": [
            _failure(mutant_id="r::a::1", proof="real"),
            _failure(mutant_id="r::a::2", proof="equivalent"),
            _failure(mutant_id="r::a::3", proof="unproven"),
            _failure(mutant_id="r::a::4", status="killed", proof="n/a", detected_by=["test_x"]),
        ],
        "claims": [
            {"claim_id": "c1", "kind": "numeric_cap", "status": "drift", "text": "cap $250", "claimed": "$250", "actual": "25", "evidence": "m.py:1", "why": ""},
            {"claim_id": "c2", "kind": "numeric_cap", "status": "verified", "text": "limit 30", "claimed": "30", "actual": "30", "evidence": "m.py:2", "why": ""},
        ],
        "repair": {"countertests_verified": 1, "countertests_rejected": 0, "projected_kill_rate": None},
        "mock_shadowed": 0,
    }
    section.update(overrides)
    return section


class TrustScoreTests(unittest.TestCase):
    def test_formula_is_hand_checkable(self) -> None:
        section = report_mod.finalize_section(_section())
        # 6 killed vs 1 real escape -> 6/7 detection, gap 14.29 ; the unproven and the
        # equivalent survivor are both excluded from the score and reported separately.
        self.assertAlmostEqual(section["penalties"]["detection_gap"], 14.29, places=2)
        self.assertAlmostEqual(section["penalties"]["doc_drift"], 6.0, places=2)
        self.assertEqual(section["considered"], 7)
        self.assertEqual(section["penalties"].get("needs_review", 1), 1)
        self.assertEqual(section["trust_score"], 80)
        self.assertEqual(section["verdict"], "FALSE GREEN")
        self.assertEqual(section["grade"], "B")

    def test_equivalent_mutants_do_not_lower_the_score(self) -> None:
        """A rewrite that changes nothing must not be counted as a missed bug."""
        base_failures = [
            _failure(mutant_id="r::a::1", proof="real"),
            _failure(mutant_id="r::a::4", status="killed", proof="n/a"),
        ]
        baseline = report_mod.finalize_section(_section(failures=base_failures))
        with_equivalents = report_mod.finalize_section(
            _section(
                failures=base_failures
                + [_failure(mutant_id=f"r::eq::{index}", proof="equivalent") for index in range(6)]
            )
        )
        self.assertEqual(with_equivalents["trust_score"], baseline["trust_score"])
        self.assertEqual(with_equivalents["equivalent_escapes"], 6)

    def test_doc_drift_penalty_scales_with_the_share_of_wrong_claims(self) -> None:
        claim = lambda status: {  # noqa: E731 - a throwaway builder for this test
            "claim_id": "c",
            "kind": "numeric_cap",
            "status": status,
            "text": "",
            "claimed": "",
            "actual": "",
            "evidence": "",
            "why": "",
        }
        all_wrong = report_mod.finalize_section(_section(claims=[claim("drift")] * 4))
        half_wrong = report_mod.finalize_section(
            _section(claims=[claim("drift"), claim("drift"), claim("verified"), claim("verified")])
        )
        self.assertEqual(all_wrong["penalties"]["doc_drift"], 12.0)
        self.assertEqual(half_wrong["penalties"]["doc_drift"], 6.0)

    def test_clean_repo_scores_full_marks(self) -> None:
        section = report_mod.finalize_section(
            _section(
                failures=[_failure(mutant_id="r::k", status="killed", proof="n/a")],
                counts={"mutants": 6, "killed": 6, "survived": 0, "invalid": 0},
                claims=[],
            )
        )
        self.assertEqual(section["trust_score"], 100)
        self.assertEqual(section["grade"], "A+")
        self.assertEqual(section["verdict"], "HARDENED")

    def test_weak_repo_scores_false_green(self) -> None:
        section = report_mod.finalize_section(
            _section(
                counts={"mutants": 10, "killed": 1, "survived": 9, "invalid": 0},
                failures=[_failure(mutant_id=f"r::{i}", proof="real") for i in range(8)],
                claims=[
                    {"claim_id": "c1", "kind": "numeric_cap", "status": "drift", "text": "", "claimed": "", "actual": "", "evidence": "", "why": ""},
                    {"claim_id": "c2", "kind": "numeric_cap", "status": "drift", "text": "", "claimed": "", "actual": "", "evidence": "", "why": ""},
                ],
            )
        )
        self.assertEqual(section["verdict"], "FALSE GREEN")
        self.assertEqual(section["grade"], "F")
        self.assertLessEqual(section["trust_score"], 50)

    def test_red_baseline_cannot_earn_a_grade_even_with_kills(self) -> None:
        section = report_mod.finalize_section(_section(
            suite={"exit_code": 1, "tests_run": 5, "green": False},
        ))
        self.assertEqual((section['trust_score'], section['grade'], section['verdict']),
                         (0, 'F', report_mod.STATE_BASELINE_FAILED))
        self.assertNotIn('stays green', section['subline'])
        summary = report_mod.build_report([section])['summary']
        self.assertEqual(summary['verdict'], section['verdict'])
        self.assertEqual(summary['headline'], section['headline'])

    def test_mock_shadowing_penalizes_a_valid_baseline(self) -> None:
        section = report_mod.finalize_section(_section(failures=[_failure(mock_shadowed=True)]))
        self.assertGreater(section['penalties']['mock_shadowed'], 0)

    def test_small_sample_with_unknown_survivors_cannot_endorse_the_suite(self) -> None:
        for killed in (0, 1, 2, 3):
            with self.subTest(killed=killed):
                section = report_mod.finalize_section(_section(
                    counts={'killed': killed, 'survived': 11, 'mutants': killed + 11},
                    failures=[_failure(proof='unproven')] * 11, claims=[],
                ))
                self.assertEqual(section['considered'], killed)
                self.assertEqual(section['needs_review'], 11)
                self.assertNotIn('no mutant', section['headline'])
                self.assertIn('11 need review', section['subline'])
                if killed < 3:
                    self.assertEqual((section['trust_score'], section['grade'], section['verdict']),
                                     (0, 'N/A', report_mod.STATE_INSUFFICIENT))
                    self.assertEqual(report_mod.build_report([section])['summary']['verdict'],
                                     report_mod.STATE_INSUFFICIENT)
                else:
                    self.assertEqual(section['verdict'], 'HARDENED')

    def test_no_mutations_yields_no_grade(self) -> None:
        section = report_mod.finalize_section(_section(
            counts={'killed': 0, 'survived': 0, 'mutants': 0}, failures=[],
        ))
        self.assertEqual(section['verdict'], report_mod.STATE_INSUFFICIENT)
        self.assertIn('no mutant', section['headline'])

    def test_projected_kill_rate_counts_verified_countertests(self) -> None:
        section = report_mod.finalize_section(
            _section(
                counts={"mutants": 10, "killed": 6, "survived": 4, "invalid": 0},
                repair={"countertests_verified": 3, "countertests_rejected": 1, "projected_kill_rate": None},
            )
        )
        self.assertAlmostEqual(section["repair"]["projected_kill_rate"], 0.9, places=3)

    def test_headline_is_derived_not_hand_written(self) -> None:
        section = report_mod.finalize_section(_section())
        self.assertIn("1 of 10", section["headline"])
        self.assertIn("5 tests", section["subline"])


class MatrixStateTests(unittest.TestCase):
    """The four states are the UI contract; unproven survivors must never look like bugs."""

    def test_state_mapping_is_exhaustive(self) -> None:
        cases = [
            ({"status": "killed"}, "killed"),
            ({"status": "survived", "proof": "real"}, "escaped"),
            ({"status": "survived", "proof": "unproven"}, "review"),
            ({"status": "survived", "proof": "equivalent"}, "harmless"),
            ({"status": "invalid"}, "harmless"),
            ({"status": "timeout", "raw_status": "timeout"}, "review"),
        ]
        for entry, expected in cases:
            with self.subTest(entry=entry):
                self.assertEqual(report_mod.cell_state(entry), expected)

    def test_every_state_has_a_word(self) -> None:
        for state in ("killed", "escaped", "review", "harmless"):
            self.assertTrue(report_mod.STATE_LABELS[state].strip())

    def test_no_section_marks_an_unproven_survivor_as_escaped(self) -> None:
        section = report_mod.finalize_section(
            _section(
                failures=[
                    _failure(mutant_id="r::unproven", proof="unproven"),
                    _failure(mutant_id="r::equivalent", proof="equivalent"),
                    _failure(mutant_id="r::real", proof="real"),
                    _failure(mutant_id="r::killed", status="killed", proof="n/a"),
                ],
                counts={"mutants": 4, "killed": 1, "survived": 3, "invalid": 0},
            )
        )
        by_id = {entry["mutant_id"]: entry for entry in section["failures"]}
        self.assertEqual(by_id["r::real"]["state"], "escaped")
        self.assertEqual(by_id["r::unproven"]["state"], "review")
        self.assertEqual(by_id["r::equivalent"]["state"], "harmless")
        self.assertEqual(by_id["r::killed"]["state"], "killed")


class ReportShapeTests(unittest.TestCase):
    def test_report_matches_the_published_schema(self) -> None:
        sections = [report_mod.finalize_section(_section())]
        built = report_mod.build_report(sections, metrics={"runtime_seconds": 1.5})
        self.assertEqual(built["schema"], "faultline/report@1")
        for key in ("generated_at", "generator", "summary", "fault_classes", "repos", "metrics"):
            self.assertIn(key, built)
        summary = built["summary"]
        for key in (
            "trust_score",
            "grade",
            "verdict",
            "headline",
            "subline",
            "mutants_total",
            "killed",
            "survived",
            "invalid",
            "kill_rate",
            "escape_count",
            "real_escapes",
            "equivalent_escapes",
            "mock_shadowed",
            "claims_total",
            "claims_verified",
            "claims_drifted",
            "claims_unverifiable",
            "runtime_seconds",
            "repos_scanned",
            "projected_kill_rate",
        ):
            self.assertIn(key, summary, key)
        # Five columns, not six: `mock_bypass` is a property of the test, so it is a MOCKED badge
        # on a row rather than a column that would steal an operator's own fault class.
        columns = [entry["id"] for entry in built["fault_classes"]]
        self.assertEqual(
            columns,
            [name for name in report_mod.FAULT_CLASSES if name != "mock_bypass"],
        )
        self.assertNotIn("mock_bypass", columns)
        self.assertLessEqual(summary["trust_score"], 100)
        self.assertGreaterEqual(summary["trust_score"], 0)

    def test_json_and_js_are_written_and_agree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            built = report_mod.build_report([report_mod.finalize_section(_section())])
            json_path, js_path = report_mod.write_report(built, Path(tmp))
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], "faultline/report@1")
            js = js_path.read_text(encoding="utf-8")
            self.assertIn("window.FAULTLINE_REPORT = ", js)
            embedded = js.split("window.FAULTLINE_REPORT = ", 1)[1].rstrip().rstrip(";")
            self.assertEqual(json.loads(embedded), payload)

    def test_summary_headline_uses_aggregate_numbers(self) -> None:
        sections = [report_mod.finalize_section(_section()) for _ in range(3)]
        built = report_mod.build_report(sections)
        self.assertIn("3 of 30", built["summary"]["headline"])
        self.assertEqual(built["summary"]["repos_scanned"], 3)


class ScorerTests(unittest.TestCase):
    def _truth(self) -> dict[str, score_mod.GroundTruth]:
        return {
            "demo": score_mod.GroundTruth(
                id="demo",
                kind="weak",
                expected_verdict="FALSE GREEN",
                escapes=[
                    {"file": "pkg/m.py", "function": "f", "operator": "abs_strip"},
                    {"file": "pkg/m.py", "function": "g", "operator": "*"},
                ],
                claims=[{"match": "$250", "status": "drift"}],
            )
        }

    def _report(self) -> dict:
        survivors = [
            _failure(mutant_id="1", function="f", operator="abs_strip", file="pkg/m.py", proof="real"),
            _failure(mutant_id="2", function="g", operator="comparison_flip", file="pkg/m.py", proof="real"),
            _failure(mutant_id="3", function="h", operator="return_none", file="pkg/m.py", proof="real"),
            _failure(mutant_id="4", function="f", operator="clamp_drop", file="pkg/m.py", proof="equivalent"),
        ]
        section = {
            "id": "demo",
            "kind": "weak",
            "verdict": "FALSE GREEN",
            "trust_score": 20,
            "failures": survivors,
            "claims": [
                {"claim_id": "c1", "status": "drift", "text": "Late fees are capped at $250", "claimed": "$250"},
                {"claim_id": "c2", "status": "verified", "text": "limit 30", "claimed": "30"},
            ],
        }
        return {
            "repos": [section],
            "summary": {
                "mutants_total": 12,
                "killed": 8,
                "survived": 4,
                "real_escapes": 3,
                "equivalent_escapes": 1,
                "runtime_seconds": 9.0,
                "kill_rate": 0.6,
            },
        }

    def test_matching_counts_skip_equivalent_mutants(self) -> None:
        result = score_mod.score(self._report(), self._truth())
        # 3 proven survivors reported, 2 of them match a labelled escape.
        self.assertEqual(result["predicted_escapes"], 3)
        self.assertEqual(result["true_positives"], 2)
        self.assertAlmostEqual(result["escape_recall"], 1.0, places=4)

    def test_precision_comes_from_the_independent_audit(self) -> None:
        """Precision must not be computed from a curated sample of interesting bugs."""
        audited = {"1": True, "2": True, "3": False}
        result = score_mod.score(self._report(), self._truth(), audited=audited)
        self.assertAlmostEqual(result["escape_precision"], 0.6667, places=4)
        self.assertEqual(result["audited_findings"], 3)

    def test_a_refuted_match_earns_no_recall_credit(self) -> None:
        # Mutant "1" matches a labelled escape but the auditor refuted it.
        audited = {"1": False, "2": True, "3": True}
        result = score_mod.score(self._report(), self._truth(), audited=audited)
        self.assertEqual(result["true_positives"], 1)

    def test_claim_matching(self) -> None:
        result = score_mod.score(self._report(), self._truth())
        self.assertEqual(result["claim_true_positives"], 1)
        self.assertAlmostEqual(result["claim_drift_precision"], 1.0, places=4)
        self.assertAlmostEqual(result["claim_drift_recall"], 1.0, places=4)

    def test_verdict_miss_is_visible(self) -> None:
        report = self._report()
        report["repos"][0]["verdict"] = "HARDENED"
        result = score_mod.score(report, self._truth())
        self.assertAlmostEqual(result["verdict_accuracy"], 0.0)
        self.assertFalse(result["verdict_per_repo"][0]["hit"])

    def test_naive_baseline_is_strictly_worse(self) -> None:
        baseline = score_mod.naive_baseline(self._report())
        self.assertEqual(baseline["reported_escapes"], 4)
        self.assertEqual(baseline["real_bugs"], 3)
        self.assertAlmostEqual(baseline["real_bugs"] / baseline["reported_escapes"], 0.75, places=4)


if __name__ == "__main__":
    unittest.main()


class HygieneTests(unittest.TestCase):
    """A report is pasted into a project page and filmed, so it must not leak host paths."""

    def test_sanitize_removes_machine_paths(self) -> None:
        from faultline.util import sanitize, sanitize_command

        cases = {
            "/opt/homebrew/opt/python@3.14/bin/python3.14 -m unittest -q": "python -m unittest -q",
            "/usr/bin/python3 -m pytest": "python -m pytest",
            'File "/private/var/folders/nb/x/T/faultline-eval.Ab/faultline-run-cd/m001/tests/t.py", line 3':
                'File "m001/tests/t.py", line 3',
            'File "/Users/someone/Projects/genhacks-faultline/tests/t.py", line 9':
                'File "tests/t.py", line 9',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(sanitize(raw), expected)
        self.assertEqual(
            sanitize_command(["/opt/homebrew/bin/python3.14", "-m", "unittest"]), "python -m unittest"
        )

    def test_no_committed_artifact_leaks_a_host_path(self) -> None:
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        suspects = [root / "ui" / "fixtures" / "demo-report.json", root / "README.md",
                    root / "BENCHMARK.md"]
        for path in suspects:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            with self.subTest(path=path.name):
                self.assertNotIn("/opt/homebrew", text)
                self.assertNotIn("/private/var", text)

    def test_sandbox_names_are_stable_and_opaque(self) -> None:
        from faultline.util import sandbox_name

        first = sandbox_name("repo::pkg/m.py::f::abs_strip::0")
        second = sandbox_name("repo::pkg/m.py::f::abs_strip::0")
        other = sandbox_name("repo::pkg/m.py::f::abs_strip::1")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertTrue(first.startswith("mutant-"))
        self.assertNotIn("/", first)


class DocNumberTests(unittest.TestCase):
    """F5: a doc number that disagrees with the tool must fail the build, not reach a judge."""

    def setUp(self) -> None:
        # The release gate always checks newly generated artifacts. The unit tests can also run
        # in a fresh checkout, using the committed run as their report/metrics fixture.
        root = doc_numbers.ROOT
        if not any((root / 'ui' / name).exists() for name in ('report.json', 'metrics.json')):
            ui = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'ui'
            ui.mkdir()
            sample = (root / 'ui' / 'fixtures' / 'demo-report.json').read_text()
            (ui / 'report.json').write_text(sample)
            (ui / 'metrics.json').write_text(json.dumps(json.loads(sample)['metrics']))
            with patch.object(doc_numbers, 'ROOT', ui.parent):
                self.values = doc_numbers.derived_values()
        else:
            self.values = doc_numbers.derived_values()

    def test_checker_flags_a_drifted_number(self) -> None:
        values = self.values
        checker = doc_numbers.check(values, None)
        self.assertEqual(checker.problems, [], "the committed docs must already agree")

        # Now lie in a doc the checker reads, and prove it notices.
        original = checker._texts["README.md"]
        try:
            checker._texts["README.md"] = original.replace(
                f"{values['operators']} operators", "99 operators", 1
            )
            checker.problems.clear()
            checker.expect_phrase(
                "README.md", r"\b(\d{1,2})\s+(?:AST\s+)?(?:mutation\s+)?operators\b",
                values["operators"], "the operator count",
            )
            self.assertTrue(checker.problems, "a wrong operator count must be flagged")
        finally:
            checker._texts["README.md"] = original

    def test_demo_transcripts_are_parsed_and_checked(self) -> None:
        """docs/DEMO.md quotes transcripts; each must be attributed to its own fixture.

        The demo script shipped 43/31/12/6 for billing-fees for four commits while the tool
        printed 40/27/13/8. Nothing parsed those blocks. This pins the parser: it must find both
        transcripts, attach each to the fixture named in its own command line (not to whichever
        fixture appeared earlier in the file), and see every number in them.
        """
        values = self.values
        demo = (doc_numbers.ROOT / 'docs' / 'DEMO.md').read_text(encoding='utf-8')
        found = doc_numbers._demo_transcripts(demo, values['sections'])
        fixtures = [fixture for _numbers, fixture in found]
        self.assertIn("billing-fees", fixtures)
        self.assertIn("billing-fees-hardened", fixtures)
        for numbers, fixture in found:
            section = values["sections"][fixture]
            # The pairs must not be crossed: each block's numbers belong to its own fixture.
            self.assertEqual(
                int(numbers["mutants"]), section["counts"]["mutants"],
                f"{fixture} transcript mutant count",
            )
            self.assertEqual(
                int(numbers["trust"]), section["trust_score"],
                f"{fixture} transcript trust score",
            )

    def test_the_committed_docs_have_no_stale_fixture_numbers(self) -> None:
        """The whole check, end to end: 81 numbers across five docs, none stale."""
        checker = doc_numbers.check(self.values, None)
        self.assertEqual(checker.problems, [], "\n".join(checker.problems))
        self.assertGreaterEqual(checker.checked, 75, "the gate stopped covering as much")

    def test_equivalent_numbers_are_accepted(self) -> None:
        checker = doc_numbers.Checker({})
        self.assertTrue(checker.number_matches("1.000", 1.0))
        self.assertTrue(checker.number_matches("0.944", 0.9444))
        self.assertTrue(checker.number_matches("11", 11.34))
        self.assertFalse(checker.number_matches("15", 16))


class BundledSampleTests(unittest.TestCase):
    """The UI sample a judge sees before running anything must be a real run.

    It used to be hand-authored and drifted into fiction: billing-fees at 38/100, a fixture
    `ledger-guard` that does not exist, accuracy tiles of 0.92/0.86, and a timestamp dated after
    the commit. A judge following the README's "open the UI" step saw numbers contradicting every
    other page, which for an entry about claim honesty is the worst possible first impression.
    """

    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent.parent
        self.sample = json.loads(
            (self.root / "ui" / "fixtures" / "demo-report.json").read_text(encoding="utf-8")
        )

    def test_sample_names_only_real_fixtures(self) -> None:
        corpus = {path.name for path in (self.root / "benchmarks" / "corpus").iterdir() if path.is_dir()}
        shipped = {section["id"] for section in self.sample["repos"]}
        self.assertEqual(shipped - corpus, set(), "the sample ships a fixture that does not exist")

    def test_sample_agrees_with_the_committed_corpus_numbers(self) -> None:
        # A fresh clone has no generated report. Recompute the score from evidence and compare
        # the verdict to the corpus manifest, not to another copy of the same sample.
        for section in self.sample['repos']:
            with self.subTest(repo=section['id']):
                manifest = self.root / 'benchmarks' / 'corpus' / section['id'] / 'faultline.json'
                expected = json.loads(manifest.read_text())['expected_verdict']
                score = report_mod.trust_score(section)
                self.assertEqual(section['trust_score'], score['trust_score'])
                self.assertEqual(section['verdict'], expected)

    def test_sample_declares_what_the_check_ignores(self) -> None:
        self.assertIn("sample", self.sample)
        self.assertEqual(
            set(self.sample["sample"]["ignored_by_check"]),
            {"generated_at", "runtime_seconds", "duration"},
        )

    def test_sample_timestamp_is_not_in_the_future(self) -> None:
        stamp = self.sample["generated_at"]
        self.assertNotIn("<", stamp, "the timestamp was blanked instead of being a real run")
        self.assertRegex(stamp, r"^\d{4}-\d{2}-\d{2}T")

    def test_the_js_twin_wraps_the_same_object(self) -> None:
        js = (self.root / "ui" / "fixtures" / "demo-report.js").read_text(encoding="utf-8")
        payload = js.split("window.FAULTLINE_REPORT = ", 1)[1].rstrip().rstrip(";")
        twin = json.loads(payload)
        here = dict(self.sample)
        there = dict(twin)
        self.assertEqual(here.pop("sample"), there.pop("sample"))
        self.assertEqual(here, there)
