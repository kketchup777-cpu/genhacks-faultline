# Faultline report schema (`faultline/report@1`)

`./eval.sh` writes the same JSON to `ui/report.json` and `ui/report.js`
(`window.FAULTLINE_REPORT = <json>;`). The UI must work with **either** source and
with no network access.

```jsonc
{
  "schema": "faultline/report@1",
  "generated_at": "2026-12-24T18:04:11Z",
  "generator": { "name": "Faultline", "version": "0.1.0", "python": "3.14.7" },
  "summary": {
    "trust_score": 38,                  // 0-100, integer: the WEAKEST repo in the batch
    "batch_score": 71,                  // 0-100, the batch as one pooled corpus
    "grade": "F",                       // A+..F
    "verdict": "FALSE GREEN",           // "FALSE GREEN" (<85) | "MOSTLY TESTED" (>=85) | "HARDENED" (100)
    "headline": "9 of 18 injected regressions slipped past the suite",
    "subline": "The suite is green. It still cannot see these failures.",
    "mutants_total": 18, "killed": 9, "survived": 8, "invalid": 1,
    "kill_rate": 0.5,                   // killed / (killed + survived)
    "escape_count": 8,
    "real_escapes": 7,                  // proven behavioural regressions (differential oracle)
    "equivalent_escapes": 1,            // survived but behaviourally identical on the sampled grid
    "mock_shadowed": 3,                 // mutants whose target function is patched in the repo's own tests
    "claims_total": 8, "claims_verified": 5, "claims_drifted": 2, "claims_unverifiable": 1,
    "runtime_seconds": 41.2,
    "repos_scanned": 7,
    "projected_kill_rate": 0.94         // after Faultline's verified counter-tests are applied
  },
  "fault_classes": [
    { "id": "sign_flip", "label": "Sign Flip", "short": "A sign or absolute value flips the result.",
      "description": "One-line sentence a non-developer understands." }
    // exactly these six ids, in this order:
    // sign_flip, threshold_flatten, mock_bypass, early_return, boundary_off_by_one, doc_metric_drift
  ],
  "repos": [
    {
      "id": "signflip-billing",
      "title": "Invoice late fees",
      "kind": "weak",                 // "weak" (AI PR, false green) | "hardened"
      "verdict": "FALSE GREEN",
      "trust_score": 29,
      "grade": "F",
      "penalties": { "detection_gap": 58.0, "mock_shadowed": 3.1, "doc_drift": 12.0, "suite_red": 0.0 },
      "headline": "7 of 12 injected regressions slipped past the suite",
      "subline": "The suite runs 9 tests and stays green. 2 README claim(s) disagree with the code.",
      "one_liner": "AI PR #214 — 'clamp overdue fees with abs()'",
      "story": "Two sentences of context: what the PR claimed and what it actually did.",
      "test_command": "python -m unittest discover -s tests -q",
      "suite": { "command": "...", "exit_code": 0, "tests_run": 9, "failed": 0,
                 "output_tail": "Ran 9 tests in 0.002s\\n\\nOK" },
      "counts": { "mutants": 14, "killed": 6, "survived": 7, "invalid": 1 },
      "failures": [
        {
          "mutant_id": "signflip-billing::billing/fees.py::late_fee::abs_strip::0",
          "operator": "abs_strip",
          "fault_class": "sign_flip",
          "function": "late_fee",
          "file": "billing/fees.py",
          "line": 42,
          "status": "survived",        // "survived" | "killed" (UI shows survivors by default)
          "proof": "real",             // "real" | "equivalent" | "unproven"
          "diff": "-    fee = abs(base * rate * days)\\n+    fee = (base * rate * days)",
          "why": "Plain-English explanation a judge without DevTools understands.",
          "detected_by": [],           // test ids that failed, for killed mutants
          "mock_shadowed": false,
          "countertest": { "verified": true, "cases": 6, "test_name": "test_late_fee_counter_1",
                           "snippet": "def test_late_fee_counter_1(self):\\n    ..." }
        }
      ],
      "claims": [
        {
          "claim_id": "c1",
          "kind": "numeric_cap",       // numeric_cap | percent | threshold_direction | cli_flag | doctest_example | raise_guarantee | retry_count
          "status": "drift",           // "verified" | "drift" | "unverifiable"
          "text": "Late fees are capped at **$250**.",
          "claimed": "$250",
          "actual": "$25",
          "evidence": "billing/fees.py:7 — FEE_CAP = 25.00",
          "why": "The README promises a $250 cap. The code caps at $25."
        }
      ],
      "repair": { "countertests_verified": 5, "countertests_rejected": 2, "projected_kill_rate": 1.0 }
    }
  ],
  "metrics": {                          // present only in eval output; UI must tolerate null/missing
    "escape_precision": 0.94,
    "repo_verdict_precision": 1.0,
    "repo_verdict_recall": 1.0,
    "claim_drift_precision": 0.9,
    "claim_drift_recall": 1.0,
    "runtime_seconds": 41.2
  }
}
```

Rules for the UI:

- Build the kill matrix from `repos[].failures` + `repos[].claims`; rows are
  functions/claims, columns are the six `fault_classes`.
- A cell can hold several mutants; show the worst status (`survived` > `killed`) and a count.
- Never invent fields. If a field is missing, degrade gracefully.
- Trust score card, matrix, and drill-down must all be readable with colour removed
  (status is always written as text).
- `ui/report.js` and `ui/report.json` are generated; `ui/fixtures/demo-report.json`
  is a committed sample the UI must load when neither is present.
