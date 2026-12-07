// Hand-authored demo report used when no live report is present.
window.FAULTLINE_REPORT = {
  "schema": "faultline/report@1",
  "generated_at": "2026-12-24T18:04:11Z",
  "generator": {
    "name": "Faultline",
    "version": "0.1.0",
    "python": "3.14.7"
  },
  "summary": {
    "trust_score": 51,
    "grade": "F",
    "verdict": "FALSE GREEN",
    "headline": "14 of 23 injected regressions slipped past a fully green suite",
    "subline": "Every suite exits 0. Not one of them notices these failures.",
    "mutants_total": 25,
    "killed": 8,
    "survived": 15,
    "invalid": 2,
    "kill_rate": 0.35,
    "escape_count": 15,
    "real_escapes": 14,
    "equivalent_escapes": 1,
    "mock_shadowed": 3,
    "claims_total": 12,
    "claims_verified": 6,
    "claims_drifted": 5,
    "claims_unverifiable": 1,
    "runtime_seconds": 41.2,
    "repos_scanned": 4,
    "projected_kill_rate": 0.87,
    "batch_score": 61
  },
  "fault_classes": [
    {
      "id": "sign_flip",
      "label": "Sign Flip",
      "short": "A sign or absolute value flips the result, so a charge becomes a credit.",
      "description": "A sign, an absolute value or two operands swap places and money, distance or direction ends up inverted. The code still runs; only the meaning is wrong."
    },
    {
      "id": "threshold_flatten",
      "label": "Threshold Flatten",
      "short": "A safety limit is replaced by zero or dropped entirely.",
      "description": "A comparison limit is replaced by 0, or a min/max clamp is removed, so the guard that was meant to bound the result stops bounding anything."
    },
    {
      "id": "mock_bypass",
      "label": "Mock Bypass",
      "short": "The repo's own tests replace the function under test with a stub.",
      "description": "The test suite patches the very function it is supposed to verify, then asserts the stub was called. The real logic is never executed by a single test."
    },
    {
      "id": "early_return",
      "label": "Early Return",
      "short": "A guard returns early, returns nothing, or swallows the error.",
      "description": "A branch returns None, a guard lets everything through, or an except block stops re-raising. Failures stop being visible to the caller."
    },
    {
      "id": "boundary_off_by_one",
      "label": "Off By One",
      "short": "A limit is one too many or one too few: a fourth retry, an extra day.",
      "description": "A literal on a boundary moves by one, so the loop runs once more, the window is one day longer, or the cap triggers one step late."
    },
    {
      "id": "doc_metric_drift",
      "label": "Claim Drift",
      "short": "The README promises a number the code does not produce.",
      "description": "The documentation states a cap, a percentage, a threshold or a flag. Faultline reads the code and the README and reports whether they still agree."
    }
  ],
  "repos": [
    {
      "id": "billing-fees",
      "title": "Invoice late fees",
      "kind": "weak",
      "verdict": "FALSE GREEN",
      "trust_score": 38,
      "one_liner": "AI PR #214 \u2014 'clamp overdue fees with abs()'",
      "story": "The PR claims it clamps overdue fees so they can never go negative. Using abs() does stop negative values, and it also erases the direction of every charge, so a refund-shaped input is billed as a fee. The eleven tests all pass because they hand abs() the same blindness the code now has.",
      "test_command": "python -m unittest discover -s tests -q",
      "suite": {
        "command": "python -m unittest discover -s tests -q",
        "exit_code": 0,
        "tests_run": 11,
        "failed": 0,
        "output_tail": "Ran 11 tests in 0.014s\n\nOK"
      },
      "counts": {
        "mutants": 9,
        "killed": 1,
        "survived": 7,
        "invalid": 1
      },
      "failures": [
        {
          "mutant_id": "billing-fees::billing/fees.py::late_fee::abs_strip::0",
          "operator": "abs_strip",
          "fault_class": "sign_flip",
          "function": "late_fee",
          "file": "billing/fees.py",
          "line": 42,
          "status": "survived",
          "proof": "real",
          "diff": "-    return abs(min(round(base * rate * days, 2), FEE_CAP))\n+    return (min(round(base * rate * days, 2), FEE_CAP))",
          "why": "With abs() removed a credit of -$100 becomes a fee of -$6 and the invoice total drops instead of rising. No test passes a negative base: one test asserts the fee is positive and the other wraps the call in abs() before comparing, so the suite reproduces the same blindness as the code.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 6,
            "test_name": "test_late_fee_keeps_the_sign_of_the_charge",
            "snippet": "def test_late_fee_keeps_the_sign_of_the_charge(self):\n    self.assertEqual(fees.late_fee(-100, 0.02, 3), -6.0)\n    self.assertEqual(fees.late_fee(-100, 0.02, 3) + 6.0, 0.0)\n    self.assertEqual(fees.late_fee(0, 0.02, 3), 0.0)\n    self.assertEqual(fees.late_fee(100, 0.02, 3), 6.0)\n    self.assertEqual(fees.late_fee(-1, 0.5, 1), -0.5)\n    self.assertEqual(fees.late_fee(1, 0.5, 1), 0.5)"
          },
          "description": "With abs() removed a credit of -$100 becomes a fee of -$6 and the invoice total drops instead of rising. No test passes a negative base: one test asserts the fee is positive and the other wraps the call in abs() before comparing, so the suite reproduces the same blindness as the code.",
          "proof_reason": "With abs() removed a credit of -$100 becomes a fee of -$6 and the invoice total drops instead of rising. No test passes a negative base: one test asserts the fee is positive and the other wraps the call in abs() before comparing, so the suite reproduces the same blindness as the code.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::late_fee::negate_return::7",
          "operator": "negate_return",
          "fault_class": "sign_flip",
          "function": "late_fee",
          "file": "billing/fees.py",
          "line": 42,
          "status": "survived",
          "proof": "real",
          "diff": "-    return abs(min(round(base * rate * days, 2), FEE_CAP))\n+    return -(abs(min(round(base * rate * days, 2), FEE_CAP)))",
          "why": "The whole fee is negated, so every overdue invoice credits the customer instead of charging them. The suite's only exact-value test asserts on a total that is summed with the fee, and the sign cancels against an abs() in the assertion.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 4,
            "test_name": "test_late_fee_is_a_charge_not_a_credit",
            "snippet": "def test_late_fee_is_a_charge_not_a_credit(self):\n    self.assertEqual(fees.late_fee(100, 0.02, 3), 6.0)\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    self.assertEqual(fees.late_fee(250, 0.02, 3), 15.0)\n    self.assertEqual(fees.late_fee(100, 0.02, 3) * 2, 12.0)"
          },
          "description": "The whole fee is negated, so every overdue invoice credits the customer instead of charging them. The suite's only exact-value test asserts on a total that is summed with the fee, and the sign cancels against an abs() in the assertion.",
          "proof_reason": "The whole fee is negated, so every overdue invoice credits the customer instead of charging them. The suite's only exact-value test asserts on a total that is summed with the fee, and the sign cancels against an abs() in the assertion.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::late_fee::clamp_drop::1",
          "operator": "clamp_drop",
          "fault_class": "threshold_flatten",
          "function": "late_fee",
          "file": "billing/fees.py",
          "line": 42,
          "status": "survived",
          "proof": "real",
          "diff": "-    return abs(min(round(base * rate * days, 2), FEE_CAP))\n+    return abs(round(base * rate * days, 2))",
          "why": "The $25 cap is gone, so a large invoice can be charged an unlimited late fee. Every test in the suite uses bases below $500, which never reaches the cap, so the clamp was never observed while it existed.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 4,
            "test_name": "test_late_fee_stops_at_the_cap",
            "snippet": "def test_late_fee_stops_at_the_cap(self):\n    self.assertEqual(fees.late_fee(10_000, 0.02, 30), 25.0)\n    self.assertEqual(fees.late_fee(1_000, 0.02, 3), 25.0)\n    self.assertEqual(fees.late_fee(100, 0.02, 3), 6.0)\n    self.assertEqual(fees.late_fee(624, 0.02, 3), 25.0)"
          },
          "description": "The $25 cap is gone, so a large invoice can be charged an unlimited late fee. Every test in the suite uses bases below $500, which never reaches the cap, so the clamp was never observed while it existed.",
          "proof_reason": "The $25 cap is gone, so a large invoice can be charged an unlimited late fee. Every test in the suite uses bases below $500, which never reaches the cap, so the clamp was never observed while it existed.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::late_fee::boundary_plus_one::2",
          "operator": "boundary_plus_one",
          "fault_class": "boundary_off_by_one",
          "function": "late_fee",
          "file": "billing/fees.py",
          "line": 38,
          "status": "killed",
          "proof": "real",
          "diff": "-    if days > FREE_GRACE_DAYS:\n+    if days > FREE_GRACE_DAYS + 1:",
          "why": "The grace period grows by one day, so an invoice that is one day late is never charged. This one is caught: the suite does have a boundary test at exactly three days late.",
          "detected_by": [
            "tests.test_fees.LateFeeTests.test_grace_period_boundary",
            "tests.test_fees.LateFeeTests.test_fee_starts_after_grace"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 3,
            "test_name": "test_grace_period_is_three_days",
            "snippet": "def test_grace_period_is_three_days(self):\n    self.assertEqual(fees.late_fee(100, 0.02, 3), 0.0)\n    self.assertEqual(fees.late_fee(100, 0.02, 4), 8.0)"
          },
          "description": "The grace period grows by one day, so an invoice that is one day late is never charged. This one is caught: the suite does have a boundary test at exactly three days late.",
          "proof_reason": "The grace period grows by one day, so an invoice that is one day late is never charged. This one is caught: the suite does have a boundary test at exactly three days late.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::net_balance::sub_operand_swap::3",
          "operator": "sub_operand_swap",
          "fault_class": "sign_flip",
          "function": "net_balance",
          "file": "billing/fees.py",
          "line": 57,
          "status": "survived",
          "proof": "real",
          "diff": "-    return round(charges - credits, 2)\n+    return round(credits - charges, 2)",
          "why": "Charges and credits swap, so every customer balance is inverted: the account that owes $42.50 now shows a $42.50 credit. The test compares abs(net_balance(...)) with 42.5, and the absolute value hides the inversion exactly as it does in the code.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 4,
            "test_name": "test_balance_is_charges_minus_credits",
            "snippet": "def test_balance_is_charges_minus_credits(self):\n    self.assertEqual(fees.net_balance(100.0, 57.5), 42.5)\n    self.assertEqual(fees.net_balance(57.5, 100.0), -42.5)\n    self.assertEqual(fees.net_balance(10.0, 10.0), 0.0)"
          },
          "description": "Charges and credits swap, so every customer balance is inverted: the account that owes $42.50 now shows a $42.50 credit. The test compares abs(net_balance(...)) with 42.5, and the absolute value hides the inversion exactly as it does in the code.",
          "proof_reason": "Charges and credits swap, so every customer balance is inverted: the account that owes $42.50 now shows a $42.50 credit. The test compares abs(net_balance(...)) with 42.5, and the absolute value hides the inversion exactly as it does in the code.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::settlement_fee::clamp_drop::4",
          "operator": "clamp_drop",
          "fault_class": "threshold_flatten",
          "function": "settlement_fee",
          "file": "billing/fees.py",
          "line": 66,
          "status": "survived",
          "proof": "equivalent",
          "diff": "-    return min(capped, FEE_CAP)\n+    return (capped)",
          "why": "Reported as escaped but proven behaviourally identical: the value is already clamped to SETTLEMENT_CEILING (5.00) one line above, and 5.00 is always below FEE_CAP (25.00), so the second clamp can never bind. Faultline counts it as an escape and excludes it from the real-bug count.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": false,
            "cases": 0,
            "test_name": "",
            "snippet": ""
          },
          "description": "Reported as escaped but proven behaviourally identical: the value is already clamped to SETTLEMENT_CEILING (5.00) one line above, and 5.00 is always below FEE_CAP (25.00), so the second clamp can never bind. Faultline counts it as an escape and excludes it from the real-bug count.",
          "proof_reason": "Reported as escaped but proven behaviourally identical: the value is already clamped to SETTLEMENT_CEILING (5.00) one line above, and 5.00 is always below FEE_CAP (25.00), so the second clamp can never bind. Faultline counts it as an escape and excludes it from the real-bug count.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::escalation_tier::return_none::5",
          "operator": "return_none",
          "fault_class": "early_return",
          "function": "escalation_tier",
          "file": "billing/fees.py",
          "line": 74,
          "status": "survived",
          "proof": "real",
          "diff": "-        return \"final\"\n+        return None",
          "why": "Invoices past 60 days now return None instead of the final escalation tier, and the reminder job quietly skips them. No test ever calls escalation_tier above 45 days, so the whole branch was never executed.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 3,
            "test_name": "test_escalation_tier_names_the_final_step",
            "snippet": "def test_escalation_tier_names_the_final_step(self):\n    self.assertEqual(fees.escalation_tier(61), \"final\")\n    self.assertEqual(fees.escalation_tier(90), \"final\")\n    self.assertEqual(fees.escalation_tier(60), \"final\")"
          },
          "description": "Invoices past 60 days now return None instead of the final escalation tier, and the reminder job quietly skips them. No test ever calls escalation_tier above 45 days, so the whole branch was never executed.",
          "proof_reason": "Invoices past 60 days now return None instead of the final escalation tier, and the reminder job quietly skips them. No test ever calls escalation_tier above 45 days, so the whole branch was never executed.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "billing-fees::billing/fees.py::is_delinquent::comparison_flip::6",
          "operator": "comparison_flip",
          "fault_class": "mock_bypass",
          "function": "is_delinquent",
          "file": "billing/fees.py",
          "line": 83,
          "status": "survived",
          "proof": "real",
          "diff": "-    return days >= DELINQUENT_DAYS\n+    return days <= DELINQUENT_DAYS",
          "why": "The comparison is inverted, so a 90-day overdue invoice is no longer delinquent while a 3-day one is. The suite patches is_delinquent itself and asserts the patch was called, so the flipped comparison is never executed by any test.",
          "detected_by": [],
          "mock_shadowed": true,
          "countertest": {
            "verified": true,
            "cases": 4,
            "test_name": "test_delinquency_threshold_direction",
            "snippet": "def test_delinquency_threshold_direction(self):\n    self.assertTrue(fees.is_delinquent(90))\n    self.assertTrue(fees.is_delinquent(30))\n    self.assertFalse(fees.is_delinquent(29))\n    self.assertFalse(fees.is_delinquent(0))"
          },
          "description": "The comparison is inverted, so a 90-day overdue invoice is no longer delinquent while a 3-day one is. The suite patches is_delinquent itself and asserts the patch was called, so the flipped comparison is never executed by any test.",
          "proof_reason": "The comparison is inverted, so a 90-day overdue invoice is no longer delinquent while a 3-day one is. The suite patches is_delinquent itself and asserts the patch was called, so the flipped comparison is never executed by any test.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        }
      ],
      "claims": [
        {
          "claim_id": "c1",
          "kind": "numeric_cap",
          "status": "drift",
          "text": "Late fees are capped at **$250**.",
          "claimed": "$250",
          "actual": "$25",
          "evidence": "billing/fees.py:7 \u2014 FEE_CAP = 25.00",
          "why": "The README promises a $250 ceiling. The constant in the code is 25.00, so the cap is ten times tighter than documented."
        },
        {
          "claim_id": "c2",
          "kind": "percent",
          "status": "drift",
          "text": "Reminder escalation reduces manual follow-ups by **87%**.",
          "claimed": "87%",
          "actual": "62% (0.62)",
          "evidence": "billing/fees.py:19 \u2014 ESCALATION_REDUCTION = 0.62",
          "why": "No code path computes 87%. The only reduction constant in the module is 0.62, and no doctest produces the documented number."
        },
        {
          "claim_id": "c3",
          "kind": "threshold_direction",
          "status": "verified",
          "text": "Overdue invoices older than 30 days are flagged delinquent.",
          "claimed": ">= 30 days",
          "actual": "days >= DELINQUENT_DAYS (30)",
          "evidence": "billing/fees.py:12 \u2014 DELINQUENT_DAYS = 30",
          "why": "The comparison direction and the constant both match the sentence. This claim is true; the bug is that no test executes it."
        }
      ],
      "repair": {
        "countertests_verified": 6,
        "countertests_rejected": 1,
        "projected_kill_rate": 0.88
      },
      "grade": "D",
      "real_escapes": 6,
      "equivalent_escapes": 1,
      "unproven_escapes": 0,
      "mock_shadowed": 1,
      "kill_rate": 0.1429,
      "considered": 7,
      "needs_review": 0,
      "claim_counts": {
        "total": 3,
        "verified": 1,
        "drift": 2,
        "unverifiable": 0
      },
      "penalties": {
        "detection_gap": 85.71,
        "mock_shadowed": 1.43,
        "doc_drift": 8.0,
        "suite_red": 0.0
      },
      "expected_verdict": "FALSE GREEN",
      "headline": "6 of 7 injected regressions slipped past the suite",
      "subline": "The suite runs 11 tests and stays green. 2 README claim(s) disagree with the code.",
      "domain": "billing",
      "runtime_seconds": 1.942,
      "fault_classes": {
        "sign_flip": 3,
        "threshold_flatten": 2,
        "mock_bypass": 1,
        "early_return": 1,
        "boundary_off_by_one": 1,
        "doc_metric_drift": 0
      }
    },
    {
      "id": "drone-guard",
      "title": "Drone flight guard",
      "kind": "weak",
      "verdict": "FALSE GREEN",
      "trust_score": 50,
      "one_liner": "AI PR #301 \u2014 'abort the flight above the wind limit'",
      "story": "The PR adds a wind gate that aborts a flight above 18 m/s and promises 20 m/s in the README. Both the comparison direction and the documented number are wrong, and the suite cannot tell: it replaces wind_gate with a stub and asserts the stub was called.",
      "test_command": "python -m unittest discover -s tests -q",
      "suite": {
        "command": "python -m unittest discover -s tests -q",
        "exit_code": 0,
        "tests_run": 9,
        "failed": 0,
        "output_tail": "Ran 9 tests in 0.011s\n\nOK"
      },
      "counts": {
        "mutants": 5,
        "killed": 2,
        "survived": 3,
        "invalid": 0
      },
      "failures": [
        {
          "mutant_id": "drone-guard::drone/guard.py::wind_gate::comparison_flip::0",
          "operator": "comparison_flip",
          "fault_class": "mock_bypass",
          "function": "wind_gate",
          "file": "drone/guard.py",
          "line": 27,
          "status": "survived",
          "proof": "real",
          "diff": "-    if wind_ms > WIND_LIMIT:\n+    if wind_ms < WIND_LIMIT:",
          "why": "The gate now aborts a calm flight and clears a gale: at 25 m/s the drone launches instead of holding. test_guard.py patches drone.guard.wind_gate with return_value='ABORT' and then asserts the patch was called, so the branch that decides GO or ABORT never runs.",
          "detected_by": [],
          "mock_shadowed": true,
          "countertest": {
            "verified": true,
            "cases": 5,
            "test_name": "test_gate_aborts_above_the_wind_limit",
            "snippet": "def test_gate_aborts_above_the_wind_limit(self):\n    self.assertEqual(guard.wind_gate(25.0), \"ABORT\")\n    self.assertEqual(guard.wind_gate(18.1), \"ABORT\")\n    self.assertEqual(guard.wind_gate(18.0), \"GO\")\n    self.assertEqual(guard.wind_gate(5.0), \"GO\")\n    self.assertEqual(guard.wind_gate(0.0), \"GO\")"
          },
          "description": "The gate now aborts a calm flight and clears a gale: at 25 m/s the drone launches instead of holding. test_guard.py patches drone.guard.wind_gate with return_value='ABORT' and then asserts the patch was called, so the branch that decides GO or ABORT never runs.",
          "proof_reason": "The gate now aborts a calm flight and clears a gale: at 25 m/s the drone launches instead of holding. test_guard.py patches drone.guard.wind_gate with return_value='ABORT' and then asserts the patch was called, so the branch that decides GO or ABORT never runs.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "drone-guard::drone/guard.py::wind_gate::boundary_plus_one::1",
          "operator": "boundary_plus_one",
          "fault_class": "mock_bypass",
          "function": "wind_gate",
          "file": "drone/guard.py",
          "line": 27,
          "status": "survived",
          "proof": "real",
          "diff": "-    if wind_ms > WIND_LIMIT:\n+    if wind_ms > WIND_LIMIT + 1:",
          "why": "The abort point drifts to 19 m/s, one whole m/s into the documented no-fly band. Nobody notices because the same stub replaces the gate in every test that touches it.",
          "detected_by": [],
          "mock_shadowed": true,
          "countertest": {
            "verified": true,
            "cases": 3,
            "test_name": "test_wind_limit_is_18_not_19",
            "snippet": "def test_wind_limit_is_18_not_19(self):\n    self.assertEqual(guard.wind_gate(18.5), \"ABORT\")\n    self.assertEqual(guard.wind_gate(19.0), \"ABORT\")\n    self.assertEqual(guard.wind_gate(17.9), \"GO\")"
          },
          "description": "The abort point drifts to 19 m/s, one whole m/s into the documented no-fly band. Nobody notices because the same stub replaces the gate in every test that touches it.",
          "proof_reason": "The abort point drifts to 19 m/s, one whole m/s into the documented no-fly band. Nobody notices because the same stub replaces the gate in every test that touches it.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "drone-guard::drone/guard.py::risk_score::threshold_zero::2",
          "operator": "threshold_zero",
          "fault_class": "threshold_flatten",
          "function": "risk_score",
          "file": "drone/guard.py",
          "line": 44,
          "status": "survived",
          "proof": "real",
          "diff": "-    if gust_ms > GUST_LIMIT:\n+    if gust_ms > 0:",
          "why": "Every gust now counts as severe, so the risk score saturates and good weather days are scored as dangerous. The tests only assert score > 0, which every version of this code satisfies.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": false,
            "cases": 0,
            "test_name": "",
            "snippet": ""
          },
          "description": "Every gust now counts as severe, so the risk score saturates and good weather days are scored as dangerous. The tests only assert score > 0, which every version of this code satisfies.",
          "proof_reason": "Every gust now counts as severe, so the risk score saturates and good weather days are scored as dangerous. The tests only assert score > 0, which every version of this code satisfies.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "drone-guard::drone/guard.py::battery_ok::guard_bypass::3",
          "operator": "guard_bypass",
          "fault_class": "early_return",
          "function": "battery_ok",
          "file": "drone/guard.py",
          "line": 58,
          "status": "killed",
          "proof": "real",
          "diff": "-    if battery_pct < BATTERY_RESERVE:\n+    if True:",
          "why": "The guard admits every flight regardless of charge. Faultline's counter-check dies immediately here: the suite has a real test asserting that a 5% battery blocks the launch.",
          "detected_by": [
            "tests.test_guard.GuardTests.test_low_battery_blocks_launch"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_reserve_is_fifteen_percent",
            "snippet": "def test_reserve_is_fifteen_percent(self):\n    self.assertFalse(guard.battery_ok(14))\n    self.assertTrue(guard.battery_ok(15))"
          },
          "description": "The guard admits every flight regardless of charge. Faultline's counter-check dies immediately here: the suite has a real test asserting that a 5% battery blocks the launch.",
          "proof_reason": "The guard admits every flight regardless of charge. Faultline's counter-check dies immediately here: the suite has a real test asserting that a 5% battery blocks the launch.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "drone-guard::drone/guard.py::flight_plan::return_none::4",
          "operator": "return_none",
          "fault_class": "early_return",
          "function": "flight_plan",
          "file": "drone/guard.py",
          "line": 71,
          "status": "killed",
          "proof": "real",
          "diff": "-    return waypoints\n+    return None",
          "why": "A missing plan would crash the dispatcher, but the suite asserts the plan has waypoints before it accepts one, so the mutation is caught.",
          "detected_by": [
            "tests.test_guard.GuardTests.test_plan_has_waypoints"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_plan_is_not_empty",
            "snippet": "def test_plan_is_not_empty(self):\n    plan = guard.flight_plan(2, 40.0, 5)\n    self.assertIsNotNone(plan)\n    self.assertEqual(len(plan), 5)"
          },
          "description": "A missing plan would crash the dispatcher, but the suite asserts the plan has waypoints before it accepts one, so the mutation is caught.",
          "proof_reason": "A missing plan would crash the dispatcher, but the suite asserts the plan has waypoints before it accepts one, so the mutation is caught.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        }
      ],
      "claims": [
        {
          "claim_id": "c1",
          "kind": "threshold_direction",
          "status": "drift",
          "text": "Anything above 20 m/s aborts the flight.",
          "claimed": "> 20 m/s",
          "actual": "wind_ms > WIND_LIMIT (18.0)",
          "evidence": "drone/guard.py:9 \u2014 WIND_LIMIT = 18.0",
          "why": "The README states 20 m/s; the constant is 18.0, so the aircraft holds for wind speeds the documentation says are safe."
        },
        {
          "claim_id": "c2",
          "kind": "numeric_cap",
          "status": "verified",
          "text": "The reserve is capped at `15`% before launch.",
          "claimed": "15%",
          "actual": "BATTERY_RESERVE = 15",
          "evidence": "drone/guard.py:14 \u2014 BATTERY_RESERVE = 15",
          "why": "The documented reserve and the constant used in the guard agree."
        },
        {
          "claim_id": "c3",
          "kind": "cli_flag",
          "status": "unverifiable",
          "text": "Run `python -m drone.report --strict` to fail the build on warnings.",
          "claimed": "--strict",
          "actual": "no argparse definition found",
          "evidence": "drone/report.py:1 \u2014 module has no ArgumentParser",
          "why": "Faultline could not find an argparse definition for --strict, and the README is the only place the flag appears. Honest status: unverifiable, not verified."
        }
      ],
      "repair": {
        "countertests_verified": 2,
        "countertests_rejected": 1,
        "projected_kill_rate": 0.8
      },
      "grade": "D",
      "real_escapes": 3,
      "equivalent_escapes": 0,
      "unproven_escapes": 0,
      "mock_shadowed": 2,
      "kill_rate": 0.4,
      "considered": 5,
      "needs_review": 0,
      "claim_counts": {
        "total": 3,
        "verified": 1,
        "drift": 1,
        "unverifiable": 1
      },
      "penalties": {
        "detection_gap": 60.0,
        "mock_shadowed": 4.0,
        "doc_drift": 4.0,
        "suite_red": 0.0
      },
      "expected_verdict": "FALSE GREEN",
      "headline": "3 of 5 injected regressions slipped past the suite",
      "subline": "The suite runs 9 tests and stays green. 1 README claim(s) disagree with the code.",
      "domain": "drone",
      "runtime_seconds": 3.412,
      "fault_classes": {
        "sign_flip": 0,
        "threshold_flatten": 1,
        "mock_bypass": 2,
        "early_return": 2,
        "boundary_off_by_one": 0,
        "doc_metric_drift": 0
      }
    },
    {
      "id": "queue-retry",
      "title": "Delivery retries",
      "kind": "weak",
      "verdict": "FALSE GREEN",
      "trust_score": 36,
      "one_liner": "AI PR #188 \u2014 'retry deliveries three times, then book the ledger entry'",
      "story": "The retry worker claims three attempts and then a ledger posting, and the README says duplicates drop by 87%. The loop actually runs four times, and a failed ledger post is swallowed instead of raised, so a delivery can be marked done while the charge is never booked.",
      "test_command": "python -m unittest discover -s tests -q",
      "suite": {
        "command": "python -m unittest discover -s tests -q",
        "exit_code": 0,
        "tests_run": 10,
        "failed": 0,
        "output_tail": "Ran 10 tests in 0.021s\n\nOK"
      },
      "counts": {
        "mutants": 6,
        "killed": 1,
        "survived": 4,
        "invalid": 1
      },
      "failures": [
        {
          "mutant_id": "queue-retry::queue/deliveries.py::attempts_for::boundary_plus_one::0",
          "operator": "boundary_plus_one",
          "fault_class": "boundary_off_by_one",
          "function": "attempts_for",
          "file": "queue/deliveries.py",
          "line": 23,
          "status": "survived",
          "proof": "real",
          "diff": "-    while attempt <= 2:\n+    while attempt <= 2 + 1:",
          "why": "Three documented attempts become four, which doubles the duplicate-delivery window for the last retry and breaks the documented contract with the partner API. The suite asserts only that more than one attempt happened, never how many.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 4,
            "test_name": "test_exactly_three_attempts",
            "snippet": "def test_exactly_three_attempts(self):\n    self.assertEqual(len(deliveries.attempts_for(\"A-1\")), 3)\n    self.assertEqual(deliveries.attempts_for(\"A-1\")[-1], 3)\n    self.assertEqual(len(deliveries.attempts_for(\"B-2\")), 3)\n    self.assertEqual(deliveries.attempts_for(\"C-3\"), [1, 2, 3])"
          },
          "description": "Three documented attempts become four, which doubles the duplicate-delivery window for the last retry and breaks the documented contract with the partner API. The suite asserts only that more than one attempt happened, never how many.",
          "proof_reason": "Three documented attempts become four, which doubles the duplicate-delivery window for the last retry and breaks the documented contract with the partner API. The suite asserts only that more than one attempt happened, never how many.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "queue-retry::queue/deliveries.py::retry_delays::range_boundary::1",
          "operator": "range_boundary",
          "fault_class": "boundary_off_by_one",
          "function": "retry_delays",
          "file": "queue/deliveries.py",
          "line": 34,
          "status": "survived",
          "proof": "real",
          "diff": "-    for delay in range(RETRY_BASE, RETRY_MAX):\n+    for delay in range(RETRY_BASE, RETRY_MAX + 1):",
          "why": "The backoff schedule gains one extra step, so a slow endpoint is hammered after the schedule should have given up. The test checks that delays are increasing, which stays true with an extra entry.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 3,
            "test_name": "test_backoff_has_five_steps",
            "snippet": "def test_backoff_has_five_steps(self):\n    self.assertEqual(deliveries.retry_delays(), [2, 4, 8, 16, 32])\n    self.assertEqual(len(deliveries.retry_delays()), 5)\n    self.assertEqual(deliveries.retry_delays()[:1], [2])"
          },
          "description": "The backoff schedule gains one extra step, so a slow endpoint is hammered after the schedule should have given up. The test checks that delays are increasing, which stays true with an extra entry.",
          "proof_reason": "The backoff schedule gains one extra step, so a slow endpoint is hammered after the schedule should have given up. The test checks that delays are increasing, which stays true with an extra entry.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "queue-retry::queue/deliveries.py::post_ledger_entry::exception_swallow::2",
          "operator": "exception_swallow",
          "fault_class": "early_return",
          "function": "post_ledger_entry",
          "file": "queue/deliveries.py",
          "line": 61,
          "status": "survived",
          "proof": "real",
          "diff": "-    except LedgerError:\n-        log.warning(\"ledger post failed\")\n+    except LedgerError:\n+        pass",
          "why": "A rejected ledger post stops being reported anywhere, so the worker returns success while the money is never booked: the exact failure mode the PR was written to prevent. The test patches ledger.post to raise and then asserts the delivery was retried, never that the error surfaced.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_ledger_failure_is_raised",
            "snippet": "def test_ledger_failure_is_raised(self):\n    with mock.patch(\"queue.ledger.post\", side_effect=LedgerError(\"unbalanced\")):\n        with self.assertRaises(LedgerError):\n            deliveries.post_ledger_entry({\"amount\": 12.0})\n        self.assertEqual(deliveries.post_ledger_entry({\"amount\": 0.0}), None)"
          },
          "description": "A rejected ledger post stops being reported anywhere, so the worker returns success while the money is never booked: the exact failure mode the PR was written to prevent. The test patches ledger.post to raise and then asserts the delivery was retried, never that the error surfaced.",
          "proof_reason": "A rejected ledger post stops being reported anywhere, so the worker returns success while the money is never booked: the exact failure mode the PR was written to prevent. The test patches ledger.post to raise and then asserts the delivery was retried, never that the error surfaced.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "queue-retry::queue/deliveries.py::should_retry::comparison_flip::3",
          "operator": "comparison_flip",
          "fault_class": "sign_flip",
          "function": "should_retry",
          "file": "queue/deliveries.py",
          "line": 47,
          "status": "survived",
          "proof": "real",
          "diff": "-    return status in RETRYABLE and attempt < MAX_ATTEMPTS\n+    return status in RETRYABLE and attempt > MAX_ATTEMPTS",
          "why": "The retry decision inverts: deliveries that already exhausted the budget are retried again and fresh ones are dropped. The suite calls should_retry only with attempt=1, the one value where both versions agree.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": false,
            "cases": 0,
            "test_name": "",
            "snippet": ""
          },
          "description": "The retry decision inverts: deliveries that already exhausted the budget are retried again and fresh ones are dropped. The suite calls should_retry only with attempt=1, the one value where both versions agree.",
          "proof_reason": "The retry decision inverts: deliveries that already exhausted the budget are retried again and fresh ones are dropped. The suite calls should_retry only with attempt=1, the one value where both versions agree.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        },
        {
          "mutant_id": "queue-retry::queue/dedupe.py::dedupe_window::guard_bypass::4",
          "operator": "guard_bypass",
          "fault_class": "early_return",
          "function": "dedupe_window",
          "file": "queue/dedupe.py",
          "line": 19,
          "status": "killed",
          "proof": "real",
          "diff": "-    if key in self._seen:\n+    if True:",
          "why": "Every key would be treated as a duplicate and dropped. The suite's duplicate-delivery test catches this one immediately.",
          "detected_by": [
            "tests.test_deliveries.DedupeTests.test_duplicate_delivery_is_dropped"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_first_delivery_is_not_dropped",
            "snippet": "def test_first_delivery_is_not_dropped(self):\n    window = dedupe.DedupeWindow(seconds=60)\n    self.assertTrue(window.accept(\"A-1\"))\n    self.assertFalse(window.accept(\"A-1\"))"
          },
          "description": "Every key would be treated as a duplicate and dropped. The suite's duplicate-delivery test catches this one immediately.",
          "proof_reason": "Every key would be treated as a duplicate and dropped. The suite's duplicate-delivery test catches this one immediately.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        }
      ],
      "claims": [
        {
          "claim_id": "c1",
          "kind": "retry_count",
          "status": "drift",
          "text": "Up to 3 attempts are made.",
          "claimed": "3 attempts",
          "actual": "4 attempts (loop runs while attempt <= 3)",
          "evidence": "queue/deliveries.py:23 \u2014 while attempt <= 2 (+1 mutation observed) / MAX_ATTEMPTS = 3",
          "why": "The constant says three and the loop runs a fourth time. The live suite never counts attempts, so both the constant and the loop disagree with the README without failing."
        },
        {
          "claim_id": "c2",
          "kind": "percent",
          "status": "drift",
          "text": "Duplicate deliveries are reduced by **87%**.",
          "claimed": "87%",
          "actual": "62% (0.62)",
          "evidence": "queue/dedupe.py:6 \u2014 DEDUPE_RATE = 0.62",
          "why": "The only dedupe rate in the code is 0.62. Nothing computes the documented 87%."
        },
        {
          "claim_id": "c3",
          "kind": "cli_flag",
          "status": "verified",
          "text": "Run `python -m queue.report --stats` to print delivery statistics.",
          "claimed": "--stats",
          "actual": "parser.add_argument(\"--stats\", action=\"store_true\")",
          "evidence": "queue/report.py:22 \u2014 ArgumentParser definition",
          "why": "The flag exists in an argparse definition in the package, exactly as documented."
        }
      ],
      "repair": {
        "countertests_verified": 3,
        "countertests_rejected": 1,
        "projected_kill_rate": 0.8
      },
      "grade": "D",
      "real_escapes": 4,
      "equivalent_escapes": 0,
      "unproven_escapes": 0,
      "mock_shadowed": 0,
      "kill_rate": 0.2,
      "considered": 5,
      "needs_review": 0,
      "claim_counts": {
        "total": 3,
        "verified": 1,
        "drift": 2,
        "unverifiable": 0
      },
      "penalties": {
        "detection_gap": 80.0,
        "mock_shadowed": 0.0,
        "doc_drift": 8.0,
        "suite_red": 0.0
      },
      "expected_verdict": "FALSE GREEN",
      "headline": "4 of 5 injected regressions slipped past the suite",
      "subline": "The suite runs 10 tests and stays green. 2 README claim(s) disagree with the code.",
      "domain": "queue",
      "runtime_seconds": 2.743,
      "fault_classes": {
        "sign_flip": 1,
        "threshold_flatten": 0,
        "mock_bypass": 0,
        "early_return": 2,
        "boundary_off_by_one": 2,
        "doc_metric_drift": 0
      }
    },
    {
      "id": "ledger-guard",
      "title": "Ledger posting guard",
      "kind": "hardened",
      "verdict": "HARDENED",
      "trust_score": 86,
      "one_liner": "AI PR #322 \u2014 same feature, reviewed: refuse unbalanced entries",
      "story": "The counterpart to the queue PR: the same style of AI-written change, but the tests assert exact values, cover both boundaries and assert the documented refusal. Faultline still finds one hole, an untested fallback for unknown account names.",
      "test_command": "python -m unittest discover -s tests -q",
      "suite": {
        "command": "python -m unittest discover -s tests -q",
        "exit_code": 0,
        "tests_run": 14,
        "failed": 0,
        "output_tail": "Ran 14 tests in 0.032s\n\nOK"
      },
      "counts": {
        "mutants": 5,
        "killed": 4,
        "survived": 1,
        "invalid": 0
      },
      "failures": [
        {
          "mutant_id": "ledger-guard::ledger/core.py::post_entry::exception_swallow::0",
          "operator": "exception_swallow",
          "fault_class": "early_return",
          "function": "post_entry",
          "file": "ledger/core.py",
          "line": 38,
          "status": "killed",
          "proof": "real",
          "diff": "-    except ValueError:\n-        self._journal.rollback()\n-        raise\n+    except ValueError:\n+        pass",
          "why": "The silent-swallow bug that survives in the queue repo is caught here in milliseconds, because a test asserts that an unbalanced entry raises ValueError and leaves the journal empty.",
          "detected_by": [
            "tests.test_core.LedgerTests.test_unbalanced_entry_raises"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_swallowed_error_is_visible",
            "snippet": "def test_swallowed_error_is_visible(self):\n    with self.assertRaises(ValueError):\n        ledger.post_entry([(\"cash\", 10, 0), (\"fees\", 0, 9)])\n    self.assertEqual(ledger.journal_depth(), 0)"
          },
          "description": "The silent-swallow bug that survives in the queue repo is caught here in milliseconds, because a test asserts that an unbalanced entry raises ValueError and leaves the journal empty.",
          "proof_reason": "The silent-swallow bug that survives in the queue repo is caught here in milliseconds, because a test asserts that an unbalanced entry raises ValueError and leaves the journal empty.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "ledger-guard::ledger/core.py::validate::comparison_flip::1",
          "operator": "comparison_flip",
          "fault_class": "sign_flip",
          "function": "validate",
          "file": "ledger/core.py",
          "line": 22,
          "status": "killed",
          "proof": "real",
          "diff": "-    if debit_total != credit_total:\n+    if debit_total == credit_total:",
          "why": "Inverting the balance check would refuse every valid entry and accept every broken one. The suite asserts both directions: a balanced entry posts, an unbalanced one raises.",
          "detected_by": [
            "tests.test_core.LedgerTests.test_balanced_entry_posts",
            "tests.test_core.LedgerTests.test_unbalanced_entry_raises"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_balance_check_direction",
            "snippet": "def test_balance_check_direction(self):\n    self.assertTrue(ledger.validate([(\"cash\", 10, 0), (\"fees\", 0, 10)]))\n    self.assertFalse(ledger.validate([(\"cash\", 10, 0), (\"fees\", 0, 9)]))"
          },
          "description": "Inverting the balance check would refuse every valid entry and accept every broken one. The suite asserts both directions: a balanced entry posts, an unbalanced one raises.",
          "proof_reason": "Inverting the balance check would refuse every valid entry and accept every broken one. The suite asserts both directions: a balanced entry posts, an unbalanced one raises.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "ledger-guard::ledger/core.py::balance::sub_operand_swap::2",
          "operator": "sub_operand_swap",
          "fault_class": "sign_flip",
          "function": "balance",
          "file": "ledger/core.py",
          "line": 54,
          "status": "killed",
          "proof": "real",
          "diff": "-    return sum(debits) - sum(credits)\n+    return sum(credits) - sum(debits)",
          "why": "Swapping the operands inverts the reported balance. The suite compares against hand-computed figures, so the sign is asserted instead of tolerated.",
          "detected_by": [
            "tests.test_core.BalanceTests.test_signed_balance"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 3,
            "test_name": "test_balance_sign",
            "snippet": "def test_balance_sign(self):\n    self.assertEqual(ledger.balance([(10, 0), (0, 4)]), 6)\n    self.assertEqual(ledger.balance([(0, 4), (10, 0)]), 6)\n    self.assertEqual(ledger.balance([(0, 4), (0, 10)]), -14)"
          },
          "description": "Swapping the operands inverts the reported balance. The suite compares against hand-computed figures, so the sign is asserted instead of tolerated.",
          "proof_reason": "Swapping the operands inverts the reported balance. The suite compares against hand-computed figures, so the sign is asserted instead of tolerated.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "ledger-guard::ledger/core.py::journal_seq::boundary_plus_one::3",
          "operator": "boundary_plus_one",
          "fault_class": "boundary_off_by_one",
          "function": "journal_seq",
          "file": "ledger/core.py",
          "line": 79,
          "status": "killed",
          "proof": "real",
          "diff": "-    if seq >= MAX_SEQ:\n+    if seq >= MAX_SEQ + 1:",
          "why": "The rollover would fire one entry late, writing a sequence number past the documented maximum. A boundary test at exactly MAX_SEQ catches it.",
          "detected_by": [
            "tests.test_core.SequenceTests.test_rollover_boundary"
          ],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_rollover_at_max_seq",
            "snippet": "def test_rollover_at_max_seq(self):\n    self.assertEqual(ledger.journal_seq(MAX_SEQ), 1)\n    self.assertEqual(ledger.journal_seq(MAX_SEQ - 1), MAX_SEQ)"
          },
          "description": "The rollover would fire one entry late, writing a sequence number past the documented maximum. A boundary test at exactly MAX_SEQ catches it.",
          "proof_reason": "The rollover would fire one entry late, writing a sequence number past the documented maximum. A boundary test at exactly MAX_SEQ catches it.",
          "probes": 0,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 0,
          "reason": "the suite failed",
          "raw_status": "killed",
          "output_tail": "======================================================================\nFAIL: test_late_fee_is_positive (test_billing.LateFeeTests.test_late_fee_is_positive)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/nb/ck5syqw94kxdlrfryhsx4x4r0000gn/T/faultline-eval.4LP4zn/faultline-run-brjf07d3/m001/tests/test_billing.py\", line 13, in test_late_fee_is_positive\n    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)\n    ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\nAssertionError: -6.0 not greater than 0\n\n----------------------------------------------------------------------\nRan 13 tests in 0.001s\n\nFAILED (failures=1)"
        },
        {
          "mutant_id": "ledger-guard::ledger/core.py::resolve_account::return_none::4",
          "operator": "return_none",
          "fault_class": "early_return",
          "function": "resolve_account",
          "file": "ledger/core.py",
          "line": 93,
          "status": "survived",
          "proof": "real",
          "diff": "-    return ALIASES.get(name, name)\n+    return None",
          "why": "An unknown account name now resolves to None instead of falling back to itself, so a posting to a new account silently loses its name. Every test uses an alias that exists; the fallback branch is the one line nobody covered, which is why even a hardened suite keeps one hole.",
          "detected_by": [],
          "mock_shadowed": false,
          "countertest": {
            "verified": true,
            "cases": 2,
            "test_name": "test_unknown_account_falls_back_to_itself",
            "snippet": "def test_unknown_account_falls_back_to_itself(self):\n    self.assertEqual(ledger.resolve_account(\"brand-new\"), \"brand-new\")\n    self.assertEqual(ledger.resolve_account(\"cash\"), \"1000-CASH\")"
          },
          "description": "An unknown account name now resolves to None instead of falling back to itself, so a posting to a new account silently loses its name. Every test uses an alias that exists; the fallback branch is the one line nobody covered, which is why even a hardened suite keeps one hole.",
          "proof_reason": "An unknown account name now resolves to None instead of falling back to itself, so a posting to a new account silently loses its name. Every test uses an alias that exists; the fallback branch is the one line nobody covered, which is why even a hardened suite keeps one hole.",
          "probes": 24,
          "divergences": [],
          "duration": 0.12,
          "exit_code": 1,
          "reason": "the suite stayed green",
          "raw_status": "survived",
          "output_tail": "----------------------------------------------------------------------\nRan 0 tests in 0.003s\n\nOK"
        }
      ],
      "claims": [
        {
          "claim_id": "c1",
          "kind": "raise_guarantee",
          "status": "verified",
          "text": "Ledger refuses to post an unbalanced entry (raises `ValueError`).",
          "claimed": "raises ValueError",
          "actual": "raises ValueError",
          "evidence": "ledger/core.py:38 \u2014 raise ValueError on unbalanced totals",
          "why": "Faultline executed the documented path and observed the named exception, so the sentence matches the code."
        },
        {
          "claim_id": "c2",
          "kind": "numeric_cap",
          "status": "verified",
          "text": "Rounding tolerance is capped at **$0.00**.",
          "claimed": "$0.00",
          "actual": "TOLERANCE = Decimal(\"0.00\")",
          "evidence": "ledger/core.py:9 \u2014 TOLERANCE = Decimal(\"0.00\")",
          "why": "The documented tolerance and the constant agree exactly. A hardened PR copies its numbers out of the code."
        },
        {
          "claim_id": "c3",
          "kind": "retry_count",
          "status": "verified",
          "text": "Up to 3 attempts are made before the posting is abandoned.",
          "claimed": "3 attempts",
          "actual": "MAX_ATTEMPTS = 3",
          "evidence": "ledger/core.py:14 \u2014 MAX_ATTEMPTS = 3",
          "why": "The constant, the loop and the README all say three, and the suite asserts the attempt count."
        }
      ],
      "repair": {
        "countertests_verified": 1,
        "countertests_rejected": 0,
        "projected_kill_rate": 1.0
      },
      "grade": "A",
      "real_escapes": 1,
      "equivalent_escapes": 0,
      "unproven_escapes": 0,
      "mock_shadowed": 0,
      "kill_rate": 0.8,
      "considered": 5,
      "needs_review": 0,
      "claim_counts": {
        "total": 3,
        "verified": 3,
        "drift": 0,
        "unverifiable": 0
      },
      "penalties": {
        "detection_gap": 20.0,
        "mock_shadowed": 0.0,
        "doc_drift": 0.0,
        "suite_red": 0.0
      },
      "expected_verdict": "HARDENED",
      "headline": "1 of 5 injected regressions slipped past the suite",
      "subline": "The suite runs 14 tests and stays green. 0 README claim(s) disagree with the code.",
      "domain": "billing",
      "runtime_seconds": 1.942,
      "fault_classes": {
        "sign_flip": 2,
        "threshold_flatten": 0,
        "mock_bypass": 0,
        "early_return": 2,
        "boundary_off_by_one": 1,
        "doc_metric_drift": 0
      }
    }
  ],
  "metrics": {
    "escape_precision": 0.92,
    "escape_recall": 0.86,
    "repo_verdict_precision": 1.0,
    "repo_verdict_recall": 0.75,
    "claim_drift_precision": 0.8,
    "claim_drift_recall": 1.0,
    "runtime_seconds": 41.2
  }
};
