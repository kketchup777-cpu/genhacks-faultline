"""Tests for README/docstring claim drift.

The rule under test is honesty: a claim may only be marked ``verified`` when the code or an
executed example agrees, and ``drift`` when the code provably disagrees. Anything else is
``unverifiable`` with a stated reason.
"""

from __future__ import annotations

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

    def test_doctest_mismatch_is_drift(self) -> None:
        module = MODULE.replace(">>> band(41)\n    'high'", ">>> band(41)\n    'medium'")
        root = _build(Path(self._tmp.name) / "third", module=module)
        claims = analyze_claims("ledger", root)
        doctest = next(claim for claim in claims if claim.kind == "doctest_example")
        self.assertEqual(doctest.status, "drift")
        self.assertIn("high", doctest.actual)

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


if __name__ == "__main__":
    unittest.main()
