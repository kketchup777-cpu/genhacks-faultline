# Corpus authoring spec (`benchmarks/corpus/*`)

This is the checklist a fixture must satisfy. `docs/report-schema.md` documents the report the
tool emits; the fixture manifest below is the only other input format.

## Goal of the corpus

Faultline's claim is: *an AI-written PR can show 100% green CI while its tests cannot see
real bugs, and its README can promise numbers the code does not produce.* The corpus is the
evidence. Every fixture is a tiny but plausible repo extracted from a PR: real domain logic
(billing, drones, queue retries, grant budgets), not `add(a, b)`.

Two kinds:

- `kind: "weak"` — the AI PR. The suite is green and looks thorough (7-14 tests) but is
  hollow: `abs()`-tolerant assertions, `mock.patch` of the very function under test,
  `assertIsNotNone`, swallowed exceptions, asserting a mock was called instead of what it
  returned, off-by-one boundaries never exercised, and a README claim that is false.
- `kind: "hardened"` — the same feature fixed: boundary tests, exact-value assertions, no
  mocking of the core path, counter-tests for the classic failures, README matches code.

Pairs of weak/hardened on the *same domain* are ideal (it makes the demo legible: same
feature, two PRs). Include at least two such pairs.

## Directory shape

```
benchmarks/corpus/<slug>/
  faultline.json
  README.md
  <pkg>/__init__.py
  <pkg>/<module>.py
  tests/test_<module>.py
  tests/__init__.py        # required for unittest discover
```

`faultline.json` keys: `id`, `title`, `kind`,
`one_liner`, `story`, `domain`, `test_command`, `expected_verdict`, `gt_escapes`,
`gt_claims`. Use `"test_command": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"]`.

Hard rules:

- stdlib only (`math`, `datetime`, `functools`, `dataclasses`, `decimal`, `re`, `json`,
  `collections`, `typing`, `unittest`, `argparse`, `csv`). No pytest, no network, no I/O
  outside `tempfile` if unavoidable.
- every fixture's own suite must pass, in < 1 s: `{python} -m unittest discover -s tests -q`
- Python 3.11+; type hints welcome but keep the code readable to a judge.
- importable from the fixture root (`PYTHONPATH=<fixture>`), package name = one identifier.
- module docstrings should carry one or two behavioural claims (they are claim-drift input).
- 60–140 lines per module, 3–5 modules, one clear public entry point per module.

## Claim patterns README.md must use

`claim_drift.py` recognises these shapes. Use them verbatim where you want a claim detected;
anything else is ignored (and that is fine, but do not expect it to be scored).

1. **Numeric cap / limit** — `Late fees are capped at **$250**.` or ``The cap is `250`.``
   The checker looks for an UPPER_CASE module constant (`CAP`, `MAX_*`, `LIMIT`, `CEILING`)
   with the same meaning and compares values.
2. **Percentage** — `Retries reduce duplicate deliveries by **87%**.` Needs a corresponding
   constant (`DEDUPE_RATE = 0.62`) or a doctest that prints the number.
3. **Threshold direction** — `Anything above 20 m/s aborts the flight.` The checker reads
   the code for the comparison operator and the constant used against it; a flipped
   direction or a different constant is drift.
4. **CLI flag** — ``Run `python -m pkg.report --strict` to fail the build.`` The flag must
   exist in an `argparse` definition in the package.
5. **Doctest example** — a `>>>` line in a module docstring, e.g. `>>> band(41)\n'high'`.
   The checker executes it against the real module.
6. **Guarantee / raise** — `Ledger refuses to post an unbalanced entry (raises `ValueError`).`
   The checker checks that the named exception is raised on the documented path (a probe it
   derives from the sentence).
7. **Retry count** — `Up to 3 attempts are made.` The checker reads `MAX_ATTEMPTS` / `RETRIES`
   style constants.

Write 3–5 claims per fixture, mixing 1–2 **true** claims with 1–2 **false** ones (for weak
fixtures) or all true (for hardened fixtures). Keep each claim in its own sentence, one
sentence per line, so extraction is unambiguous.

## Ground truth (`gt_escapes`) — the honest part

`gt_escapes` lists the mutants that the fixture's own suite *should fail to see*:
behaviour-changing, reachable, and genuinely not asserted. Each entry:

```json
{"file": "billing/fees.py", "function": "late_fee", "operator": "abs_strip",
 "note": "abs() erases the direction of the charge; no test uses a negative base"}
```

- `operator` must be one of the mutator operators below (or `"*"` when any mutation of that
  function is the same bug).
- Do **not** list a mutation your suite would obviously catch.
- Do **not** list a mutation that is behaviourally identical (equivalent mutant) — Faultline
  will call it `equivalent` and that would score as a precision miss.
- 3–6 entries for weak fixtures, 0–1 for hardened ones.
- Keep a comment in `faultline.json`'s `story` explaining why the signature bug is invisible.

Operator ids (exact strings): `negate_return`, `abs_strip`, `sub_operand_swap`,
`comparison_flip`, `boundary_plus_one`, `boundary_minus_one`, `range_boundary`,
`default_arg_change`, `threshold_zero`, `clamp_drop`, `boolean_flip`, `guard_bypass`,
`return_none`, `continue_break_swap`, `exception_swallow`.

## `gt_claims`

```json
"gt_claims": [{"match": "$250", "status": "drift"},
              {"match": "20 m/s", "status": "verified"}]
```

`match` is a substring of the claim sentence. `status` is what an honest reviewer would say.
Only include claims you can defend by reading the code.

## Weak-fixture recipe (copy this shape)

```python
# billing/fees.py
FEE_CAP = 25.00          # README says 250 -> drift

def late_fee(base, rate, days):
    """Return the late fee for an overdue invoice."""
    raw = base * rate * days
    return abs(min(raw, FEE_CAP))
```

```python
# tests/test_fees.py
def test_late_fee_is_positive(self):         # hollow: sign and cap are invisible
    self.assertGreater(fees.late_fee(100, 0.02, 3), 0)

def test_late_fee_never_explodes(self):      # abs() is exactly what hides the bug
    self.assertLessEqual(abs(fees.late_fee(-100, 0.02, 3)), 25.0)
```

and a mock-bypass case:

```python
def test_risk_score_uses_gust(self):
    with mock.patch("drone.guard.risk_score", return_value=0.1) as patched:
        self.assertEqual(guard.evaluate(...), "GO")
    patched.assert_called_once()             # asserts the mock, not the behaviour
```

## Hardened-fixture recipe

Same feature, but: exact `assertEqual` on hand-computed values, a negative-input test, a
boundary test at the cap and at cap ± epsilon, `assertRaises` on the documented error path,
no `mock.patch` on the function under test, and a README whose numbers you copied out of the
constants.
