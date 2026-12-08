"""Tests for README/docstring claim drift.

The rule under test is honesty: a claim may only be marked ``verified`` when the code or an
executed example agrees, and ``drift`` when the code provably disagrees. Anything else is
``unverifiable`` with a stated reason.
"""

from __future__ import annotations

import json
import tempfile
import textwrap
import unittest
from pathlib import Path

from faultline.claim_drift import analyze_claims, extract_claims, summarize

MODULE = '''
"""Ledger primitives.

Balances below 0.01 are treated as zero.
"""

MAX_ATTEMPTS = 3
TOLERANCE = 0.01
FEE_CAP = 25.00


def band(speed):
    """Classify wind speed.

    >>> band(41)
    'high'
    """
    if speed > 40:
        return "high"
    return "low"


def post(debit, credit):
    """Post an entry, refusing an unbalanced one."""
    if abs(debit - credit) > TOLERANCE:
        raise ValueError("unbalanced entry")
    return debit - credit
'''

README = """
# Ledger

Late fees are capped at **$250** so one invoice cannot explode.

Retries reduce duplicate deliveries by **87%**.

Anything above 40 m/s aborts the flight.

Run `python -m ledger.report --strict` to fail the build.

Up to 5 attempts are made before a job is dropped.

The ledger refuses to post an unbalanced entry (raises `ValueError`).
"""


# Every constant here is deliberately the wrong type. A cap-shaped name holding a string is
# ordinary in real code (`STATE_ESCAPED = "escaped"` in this very repo crashed the tool), and a
# claim judge that assumes numbers turns "unrelated constant" into an unhandled ValueError.
ODD_TYPES = '''
"""Constants whose names look numeric and whose values are not."""

MAX_TOKENS = "escaped"
MIN_BALANCE = None
MAX_RETRIES = True
RATE_LIMIT = b"fast"
CEILING = 3 + 4j
TIMEOUT_SECONDS = "10"
MAX_ATTEMPTS = "three"
DEDUPE_RATE = 25

def clamp(value, cap=40.0):
    if value > cap:
        return cap
    return value
'''

ODD_README = """
# Odd

Late fees are capped at **$250** so one invoice cannot explode.

Retries reduce duplicate deliveries by **25%**.

Up to 5 attempts are made before a job is dropped.
"""

def _build(root: Path, *, module: str = MODULE, readme: str = README) -> Path:
    (root / "ledger").mkdir(parents=True, exist_ok=True)
    (root / "ledger" / "__init__.py").write_text("", encoding="utf-8")
    (root / "ledger" / "core.py").write_text(textwrap.dedent(module).lstrip("\n"), encoding="utf-8")
    (root / "README.md").write_text(textwrap.dedent(readme).lstrip("\n"), encoding="utf-8")
    return root


class ClaimDriftTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = _build(Path(self._tmp.name))
        self.claims = analyze_claims("ledger", self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _find(self, needle: str):
        for claim in self.claims:
            if needle in claim.text or needle in claim.claimed:
                return claim
        self.fail(f"no claim containing {needle!r} in {[c.text for c in self.claims]}")

    def test_cap_drift_is_detected_with_evidence(self) -> None:
        claim = self._find("$250")
        self.assertEqual(claim.kind, "numeric_cap")
        self.assertEqual(claim.status, "drift")
        self.assertIn("FEE_CAP", claim.actual)
        self.assertIn("core.py", claim.evidence)
        self.assertIn("250", claim.why)

    def test_true_claim_is_verified_not_drift(self) -> None:
        claim = self._find("aborts the flight")
        self.assertEqual(claim.kind, "threshold_direction")
        self.assertEqual(claim.status, "verified", claim.evidence)
        self.assertIn("40", claim.evidence)

    def test_missing_cli_flag_is_drift(self) -> None:
        claim = self._find("--strict")
        self.assertEqual(claim.kind, "cli_flag")
        self.assertEqual(claim.status, "drift")
        self.assertIn("--strict", claim.evidence)

    def test_retry_count_mismatch_is_drift(self) -> None:
        claim = self._find("5 attempts")
        self.assertEqual(claim.kind, "retry_count")
        self.assertEqual(claim.status, "drift")
        self.assertIn("MAX_ATTEMPTS", claim.actual)

    def test_documented_exception_is_checked_against_a_real_raise(self) -> None:
        claim = self._find("ValueError")
        self.assertEqual(claim.kind, "raise_guarantee")
        self.assertEqual(claim.status, "verified", claim.evidence)
        self.assertIn("core.py", claim.evidence)

    def test_doctest_example_is_executed(self) -> None:
        claim = self._find(">>> band(41)")
        self.assertEqual(claim.kind, "doctest_example")
        self.assertEqual(claim.status, "verified", claim.evidence)

    def test_percent_without_a_source_is_unverifiable(self) -> None:
        claim = self._find("87%")
        self.assertEqual(claim.kind, "percent")
        self.assertEqual(claim.status, "unverifiable")
        self.assertIn("constant", claim.actual.lower())

    def test_percent_is_recomputed_when_a_rate_exists(self) -> None:
        module = MODULE.replace("MAX_ATTEMPTS = 3", "MAX_ATTEMPTS = 3\nDEDUPE_RATE = 0.62")
        root = _build(
            Path(self._tmp.name) / "second",
            module=module,
            readme="# Ledger\n\nRetries reduce duplicate deliveries by **62%**.\n",
        )
        claims = analyze_claims("ledger", root)
        percent = next(claim for claim in claims if claim.kind == "percent")
        self.assertEqual(percent.status, "verified", percent.evidence)
        self.assertIn("DEDUPE_RATE", percent.actual)

    def test_non_numeric_constants_cannot_crash_the_cap_judge(self) -> None:
        root = _build(Path(self._tmp.name) / "odd", module=ODD_TYPES, readme=ODD_README)
        claims = analyze_claims("ledger", root)  # must not raise
        cap = next(claim for claim in claims if claim.kind == "numeric_cap")
        self.assertIn(cap.status, {"unverifiable", "drift"})
        self.assertNotIn("Traceback", cap.evidence)

    def test_cap_judge_says_which_constant_was_not_a_number(self) -> None:
        # With string/bool/None caps and one real number, the number must win; the caller is
        # never told "no cap constant exists" while five of them sit in the file.
        module = ODD_TYPES.replace("def clamp", "FEE_CAP = 40.0\n\n\ndef clamp")
        root = _build(Path(self._tmp.name) / "mixed", module=module, readme=ODD_README)
        claim = next(c for c in analyze_claims("ledger", root) if c.kind == "numeric_cap")
        self.assertIn("FEE_CAP", claim.actual)

    def test_cap_judge_prefers_a_number_over_a_non_numeric_affinity_match(self) -> None:
        # Neither constant shares a word with the sentence, so the judge would normally decline.
        # It must still decline *without* comparing a string to 250 on the way.
        root = _build(
            Path(self._tmp.name) / "decline",
            module='MAX_FOO = "x"\nMAX_BAR = None\n',
            readme="# X\n\nRequests are capped at **$250**.\n",
        )
        claim = next(c for c in analyze_claims("ledger", root) if c.kind == "numeric_cap")
        self.assertEqual(claim.status, "unverifiable")
        self.assertTrue(claim.actual)
        self.assertIn("MAX_", claim.evidence)

    def test_infinite_literal_cannot_crash_the_judges(self) -> None:
        # `1e309` is a legal float literal that parses to infinity. It passes isinstance(float),
        # and int(inf) raises OverflowError, so it used to crash in render() before reaching any
        # comparison. It must be declined and named, not compared.
        root = _build(
            Path(self._tmp.name) / "inf",
            module="FEE_CAP = 1e309\nMAX_ATTEMPTS = 1e309\nDEDUPE_RATE = 1e309\n",
            readme="# X\n\nFees are capped at **$250**. Up to 5 attempts.\n",
        )
        claims = analyze_claims("ledger", root)  # must not raise
        cap = next(claim for claim in claims if claim.kind == "numeric_cap")
        self.assertEqual(cap.status, "unverifiable")
        self.assertIn("FEE_CAP", cap.evidence)
        self.assertIn("not a number", cap.actual)

    def test_nan_literal_cannot_crash_the_judges(self) -> None:
        root = _build(
            Path(self._tmp.name) / "nan",
            module="FEE_CAP = 1e309 - 1e309\n",
            readme="# X\n\nFees are capped at **$250**.\n",
        )
        claims = analyze_claims("ledger", root)  # must not raise
        cap = next(claim for claim in claims if claim.kind == "numeric_cap")
        self.assertEqual(cap.status, "unverifiable")

    def test_float_wrapped_infinity_is_not_a_cap_constant(self) -> None:
        # `float('inf')` is a Call, not an ast.Constant, so it is not collected at all: the
        # honest answer is "no cap constant exists", not a comparison.
        root = _build(
            Path(self._tmp.name) / "callinf",
            module="FEE_CAP = float('inf')\n",
            readme="# X\n\nFees are capped at **$250**.\n",
        )
        claims = analyze_claims("ledger", root)
        cap = next(claim for claim in claims if claim.kind == "numeric_cap")
        self.assertEqual(cap.status, "unverifiable")
        self.assertIn("no cap-like constant", cap.actual)

    def test_integer_rate_is_recomputed_not_ignored(self) -> None:
        # `DEDUPE_RATE = 25` means 25%; requiring isinstance(float) silently dropped it and
        # reported "no rate constant" for a file that had one.
        root = _build(
            Path(self._tmp.name) / "intrate",
            module='DEDUPE_RATE = 25\n',
            readme="# X\n\nRetries reduce duplicate deliveries by **25%**.\n",
        )
        claim = next(c for c in analyze_claims("ledger", root) if c.kind == "percent")
        self.assertEqual(claim.status, "verified", claim.evidence)
        self.assertIn("DEDUPE_RATE", claim.actual)

    def test_non_numeric_attempt_constant_cannot_crash_the_retry_judge(self) -> None:
        root = _build(
            Path(self._tmp.name) / "oddretry",
            module='MAX_ATTEMPTS = "three"\n',
            readme="# X\n\nUp to 3 attempts are made before a job is dropped.\n",
        )
        claim = next(c for c in analyze_claims("ledger", root) if c.kind == "retry_count")
        self.assertEqual(claim.status, "unverifiable")
        self.assertIn("MAX_ATTEMPTS", claim.evidence)

    def test_doctest_mismatch_is_drift(self) -> None:
        module = MODULE.replace(">>> band(41)\n    'high'", ">>> band(41)\n    'medium'")
        root = _build(Path(self._tmp.name) / "third", module=module)
        claims = analyze_claims("ledger", root)
        doctest = next(claim for claim in claims if claim.kind == "doctest_example")
        self.assertEqual(doctest.status, "drift")
        self.assertIn("high", doctest.actual)

    def test_quoted_mentions_are_not_claims_but_direct_clauses_and_bullets_are(self) -> None:
        root = _build(self.root, module="FEE_CAP = 25\n", readme='''
            The fixture says "Anything above 90 days is rejected. Up to 5 attempts are made."
            The README claim `Up to 5 attempts` is compared against a constant.
            Compare the output against "Late fees are capped at $250".
            The docs quote `Run --strict` but late fees are capped at `$25`.
            - Late fees are capped at **$250**.
        ''')
        self.assertEqual([(c.kind, c.status) for c in extract_claims(root)],
                         [("numeric_cap", "verified"), ("numeric_cap", "drift")])

    def test_diff_and_script_options_are_not_package_flags(self) -> None:
        module = '''
            """Example patch::

                diff --git a/x b/x
                @@ -1 +1 @@
                +Run --unsafe to ignore the limit.
            """
            def parser(p):
                p.add_argument('-s', '--strict')
        '''
        _build(self.root, module=module, readme='''
            Run `python scripts/report.py --strict` to filter rows.
            Run `python -m ledger.core --strict` to filter rows.
            Run `python -m ledger.core --missing` to save rows.
        ''')
        (self.root / "scripts").mkdir()
        (self.root / "scripts/report.py").write_text("import sys\nstrict = '--strict' in sys.argv\n")
        self.assertEqual([(c.claimed, c.status) for c in extract_claims(self.root)],
                         [("--strict", "unverifiable"), ("--strict", "verified"), ("--missing", "drift")])

    def test_data_driven_script_boundary_is_not_contradicted_by_unrelated_code(self) -> None:
        root = _build(self.root, module="def allow(x): return x > 40\n",
                      readme="`gate.py` fails if precision drops below 40.\n")
        (root / "gate.py").write_text("thresholds = [40]\ndef fails(x): return x < thresholds[0]\n")
        claim, = extract_claims(root)
        self.assertEqual(claim.status, "unverifiable")
        self.assertIn("gate.py", claim.evidence)

    def test_nested_fixture_is_independent_but_plain_nested_package_is_in_scope(self) -> None:
        root = _build(self.root, module="", readme="Late fees are capped at $25.\n")
        nested = _build(root / "sample", module=MODULE, readme="Late fees are capped at $250.\n")
        (nested / "faultline.json").write_text("{}")
        own = root / "plugins" / "payments"
        own.mkdir(parents=True)
        (own / "config.py").write_text("FEE_CAP = 10\n")
        parent, = extract_claims(root)
        self.assertEqual((parent.status, parent.actual), ("drift", "FEE_CAP = 10"))
        self.assertIn("plugins/payments/config.py", parent.evidence)
        direct = extract_claims(nested)
        self.assertTrue(any(c.kind == "numeric_cap" and c.status == "drift" for c in direct))
        self.assertTrue(any(c.kind == "doctest_example" and c.status == "verified" for c in direct))

    def test_doctest_setup_failure_is_not_a_runtime_counterexample(self) -> None:
        module = '''
            """Example.
            >>> check()
            2
            """
            import missing_fixture_dependency
            def check(): raise ValueError('ImportError in message')
        '''
        root = _build(self.root, module=module, readme="")
        setup, = extract_claims(root)
        self.assertEqual(setup.status, "unverifiable")
        self.assertIn("missing_fixture_dependency", setup.evidence)
        _build(root, module=module.replace("import missing_fixture_dependency", ""), readme="")
        runtime, = extract_claims(root)
        self.assertEqual(runtime.status, "drift")
        self.assertIn("ValueError", runtime.evidence)

    def test_summary_counts_add_up(self) -> None:
        stats = summarize(self.claims)
        self.assertEqual(
            stats["claims_total"],
            stats["claims_verified"] + stats["claims_drifted"] + stats["claims_unverifiable"],
        )

    def test_claim_ids_are_unique_and_sequential(self) -> None:
        ids = [claim.claim_id for claim in self.claims]
        self.assertEqual(ids, [f"c{index}" for index in range(1, len(ids) + 1)])

    def test_empty_readme_yields_no_invented_claims(self) -> None:
        root = _build(Path(self._tmp.name) / "empty", module='"""Nothing to see."""\n', readme="# x\n")
        self.assertEqual(extract_claims(root), [])


class DirectCorpusClaims(unittest.TestCase):
    def test_claims_still_match_each_fixtures_labels(self) -> None:
        corpus = Path(__file__).resolve().parents[1] / "benchmarks" / "corpus"
        manifests = sorted(corpus.glob("*/faultline.json"))
        self.assertTrue(manifests)
        for path in manifests:
            with self.subTest(fixture=path.parent.name):
                labels = json.loads(path.read_text())["gt_claims"]
                claims = extract_claims(path.parent)
                for label in labels:
                    match = next((c for c in claims if c.status == label["status"] and
                                  (label["match"] in c.text or label["match"] in c.claimed)), None)
                    self.assertIsNotNone(match, label)
                    if label["status"] == "drift":
                        claims.remove(match)  # two similar labels require two findings
                self.assertFalse([c for c in claims if c.status == "drift"])


if __name__ == "__main__":
    unittest.main()
