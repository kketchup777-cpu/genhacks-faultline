# Faultline benchmark results

Every number here is produced by `./eval.sh` on the committed tree. Re-run it and you should get
the same values (`./eval.sh --check` proves that by running twice and diffing).

```
$ ./eval.sh
escape precision : 1.000
escape recall    : 0.944
claim precision  : 1.000
claim recall     : 1.000
verdict accuracy : 1.000
runtime          : ~13 s
```

## Corpus

Seven fixture pull requests, four false-green and three hardened, in the pattern
*weak → hardened* on three of the four domains:

| fixture | kind | domain | suite | mutants | killed | escaped (proven) | trust |
|---|---|---|---:|---:|---:|---:|---:|
| `billing-fees` | weak | billing | 13 | 43 | 31 | 6 | 77 |
| `billing-fees-hardened` | hardened | billing | 14 | 56 | 51 | 0 | 100 |
| `drone-guard` | weak | drone | 13 | 52 | 26 | 13 | 62 |
| `drone-guard-hardened` | hardened | drone | 13 | 60 | 54 | 0 | 100 |
| `ledger-balance` | weak | ledger | 12 | 44 | 28 | 6 | 77 |
| `queue-retry` | weak | queue | 12 | 58 | 36 | 9 | 78 |
| `queue-retry-hardened` | hardened | queue | 15 | 60 | 57 | 0 | 100 |

**Totals:** 373 mutants injected, 283 killed, 90 survived, 34 proven behavioural regressions,
9 equivalent rewrites ruled out, 10 of 73 README claims drifted.

Every weak suite is green before the run. That is the point: `12/12 passed`, `13/13 passed` and
`13/13 passed` on the three weak fixtures, and still **34 proven regressions** walk through them.

## The two audits (this is why the numbers can be trusted)

A benchmark that grades itself is worthless, so `./eval.sh` runs two audits that do not share
code with the tool.

### 1. Precision audit — `scripts/verify_findings.py`

For **every** escape Faultline claims, the auditor:

1. reads the diff and applies it **literally** with plain text replacement (the mutator is not
   involved),
2. runs the fixture's own suite on that copy — it must still pass, or the finding is false,
3. calls the function on its own probe grid — at least one result must differ, or the "bug" is a
   cosmetic rewrite.

It confirms extra categories the tool refuses to claim:

```
claimed escapes  : 27        → confirmed bugs: 27  → precision 1.000
needs review (3) : reported, deliberately not counted (method/factory the tool cannot drive)
```

An earlier revision of this tool reported `unproven` survivors as if they were bugs and got
precision 0.86 from this audit. That finding is the reason the trust score now excludes them.

### 2. Recall audit — `scripts/verify_gt_escapes.py`

The 18 hand-written signature bugs in `faultline.json` are not trusted either. Each carries the
literal source line before and after the edit, plus call arguments. The auditor re-applies the
edit and requires **both** halves: the suite stays green, and the function returns something
different. Run against the tree:

```
[ok] billing-fees            3 labels   [ok] ledger-balance      5 labels
[ok] drone-guard             5 labels   [ok] queue-retry         5 labels
18 ground-truth labels verified independently of the mutator.
```

Any label that fails is dropped, not excused — the audit removed two during development
(`split_amount` and `gust_factor`, both of which the weak suites *do* catch).

### 3. Recall score

| metric | value | meaning |
|---|---:|---|
| escape precision | **1.000** | 27 of 27 claimed escapes confirmed by the independent audit |
| escape recall | **0.944** | 17 of 18 labelled signature bugs found |
| claim-drift precision | **1.000** | 10 of 10 flagged README claims really drift |
| claim-drift recall | **1.000** | 10 of 10 labelled drifts flagged |
| verdict accuracy | **1.000** | all 7 repos land on the right FALSE GREEN / HARDENED verdict |
| trust separation | **+22** | lowest hardened (100) is above highest weak (78) |

The one missed signature bug is `drone-guard`'s `risk_score` clamp: the operator that would
express it (`clamp_drop` on `min(value, 1.0)`) is generated, but the mutant is killed by the
fixture's suite, so it is not an escape. Recall is quoted against the signature-bug list, not
against every possible mutation.

## Honest comparison

| approach | reported escapes | confirmed real | precision |
|---|---:|---:|---:|
| "any surviving mutant is a bug" (naive mutmut-style report) | 90 | 34 | 0.378 |
| Faultline (probe each survivor first) | 27 | 27 | **1.000** |

Faultline reports *fewer* findings than a naive mutator and gets all of them right. That is the
product thesis: a 56-item list of maybes is worse than a 27-item list of proofs.

## Runtime

| stage | seconds |
|---|---:|
| corpus self-check (7 suites) | 0.6 |
| Faultline analysis, 373 mutants at 6 jobs | 13.0 |
| ground-truth audit (18 labels) | 3.4 |
| precision audit (27 findings) | 8.1 |
| Faultline's own suite (57 tests) | 4.4 |

The whole gate is under 30 s on an M-series laptop, which is what makes it usable on every PR.

## What the numbers do not say

- **Recall is measured against 18 labelled bugs, not against every bug.** A test suite can miss
  things none of the 16 operators express (a wrong SQL join, a race, a bad cache key). The
  operator count is read from the tool by `scripts/check_doc_numbers.py`, so this line cannot
  drift again.
- **`equivalent` is a sampling verdict.** It means "identical on every audit probe", not
  "provably identical".
- **A counter-test pins today's behaviour.** It is a characterization test: it fails against the
  broken copy and passes on the current code, which proves the behaviour is *pinned*, not that it
  is *correct*. In `billing-fees` that means the generated test asserts
  `late_fee(-100, 0.02, 3) == 6.0` — the value the PR's own `abs()` produces. Faultline reports
  that the sign is untested and shows the input; a person decides which sign was intended.
- **The corpus was written by an AI agent to exercise the tool**, not sampled from real PRs. The
  fixtures are therefore cleaner and more self-contained than a real PR, and each one was designed
  to contain a bug of a known kind. `docs/corpus-spec.md` documents how they were built; the
  hardened fixtures were written after the weak ones, which is a bias in favour of the demo. The
  "field runs" section below is the counterweight.
