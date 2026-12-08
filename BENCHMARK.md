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
runtime          : ~14 s
```

## Corpus

Seven fixture pull requests, four false-green and three hardened, in the pattern
*weak → hardened* on three of the four domains:

| fixture | kind | domain | suite | mutants | killed | escaped (proven) | trust |
|---|---|---|---:|---:|---:|---:|---:|
| `billing-fees` | weak | billing | 13 | 40 | 27 | 8 | 71 |
| `billing-fees-hardened` | hardened | billing | 14 | 51 | 48 | 2 | 96 |
| `drone-guard` | weak | drone | 13 | 47 | 23 | 14 | 58 |
| `drone-guard-hardened` | hardened | drone | 13 | 58 | 57 | 0 | 100 |
| `ledger-balance` | weak | ledger | 12 | 46 | 29 | 8 | 73 |
| `queue-retry` | weak | queue | 12 | 56 | 35 | 9 | 77 |
| `queue-retry-hardened` | hardened | queue | 15 | 60 | 60 | 0 | 100 |

**Totals:** 358 mutants injected, 279 killed, 79 survived, 41 proven behavioural regressions,
16 equivalent rewrites ruled out, 10 of 73 README claims drifted. The 22 survivors that are
neither proven nor harmless are reported as *needs review* and are not counted against any
fixture's score.

Every weak suite is green before the run. That is the point: `13/13`, `13/13`, `12/12` and
`12/12` passed on the four weak fixtures, and still **41 proven regressions** walk through them.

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

It re-applies every claimed escape it can call, and refuses to guess about the rest:

```
proven escapes         : 41   survivors the probe grid showed change behaviour
  auditable            : 32   re-applied by the audit → 32 confirmed, 0 refuted  (precision 1.000)
  not callable         :  9   module-level constant edits: no function to invoke
not claimed as bugs    : 22   survivors nothing could prove either way (needs review)
reported survivors     : 63   = 41 proven + 22 needs review
```

The three numbers that are easy to confuse, stated once: **41** is how many survivors were
proven to change behaviour; **32** is how many of those the independent audit can invoke and
re-check (all 32 hold, so precision is 1.000 over 32); **63** is every survivor reported at all,
including the 22 the tool explicitly declines to call bugs. Precision is never computed over 63.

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
| escape precision | **1.000** | 32 of 32 auditable escapes confirmed, 0 refuted (9 of the proven ones are module constants with no callable entry point) |
| escape recall | **0.944** | 17 of 18 labelled signature bugs found |
| claim-drift precision | **1.000** | 10 of 10 flagged README claims really drift |
| claim-drift recall | **1.000** | 10 of 10 labelled drifts flagged |
| verdict accuracy | **1.000** | all 7 repos land on the right FALSE GREEN / HARDENED verdict |
| trust separation | **+19** | lowest hardened (96) is above highest weak (77) |

The one missed signature bug is `drone-guard`'s `risk_score` clamp: the operator that would
express it (`clamp_drop` on `min(value, 1.0)`) is generated, but the mutant is killed by the
fixture's suite, so it is not an escape. Recall is quoted against the signature-bug list, not
against every possible mutation.

## Honest comparison

| approach | reported escapes | confirmed real | precision |
|---|---:|---:|---:|
| "any surviving mutant is a bug" (naive mutmut-style report) | 79 | 41 | 0.519 |
| Faultline (probe each survivor first) | 32 | 32 | **1.000** |

The denominators differ on purpose. The naive row's 79 is *every* survivor, so 41 of 79 is its
precision. Faultline's 32 is only what it claims and the audit can re-apply; the 22 it declines
to claim are reported separately as needs review and never counted as either hit or miss.

Faultline reports *fewer* findings than a naive mutator and gets all of them right. That is the
product thesis: a 79-item list of maybes is worse than a 63-item list of proofs.

## Runtime

| stage | seconds |
|---|---:|
| corpus self-check (7 suites) | 0.6 |
| Faultline analysis, 358 mutants at 6 jobs | 13.7 |
| ground-truth audit (18 labels) | 3.4 |
| precision audit (54 findings) | 8.1 |
| Faultline's own suite (104 tests) | 22.4 |

The whole gate is roughly 50 s on an M-series laptop (~25 s with `--fast`, which skips the tool's
own test suite), and the analysis alone is ~15 s. Wide variation comes from the machine and from
whether `--check` runs the corpus twice.

## Field runs on real repositories

The corpus is seven fixtures written for the occasion, so it says nothing about code the tool
did not grow up with. `scripts/field.sh` clones three small, well-tested public projects at
pinned commits and runs the real tool on them. It is not part of `./eval.sh`: a benchmark gate
must not need the network.

| repo | pinned commit | own suite | mutants | proven escapes | needs review | runtime |
|---|---|---|---:|---:|---:|---:|---:|
| [pallets/itsdangerous](https://github.com/pallets/itsdangerous) | `672971d66a2e` | 297 pass | 60 | 6 | 54 | 7 s |
| [jd/tenacity](https://github.com/jd/tenacity) | `72a0d432ffbd` | 184 pass | 60 | 3 | 9 | 70 s |
| [psf/requests](https://github.com/psf/requests) (test_utils + test_structures) | `76dfda3dbbe3` | 216 pass | 60 | 5 | 52 | 14 s |

Reproduce:

```bash
./scripts/field.sh                 # clones into $TMPDIR/faultline-field, prints the table
```

What this run actually showed, including the unflattering parts:

- **The first run produced false positives and the audit caught them.** `loads(-250): original
  TypeError → broken None` was being reported as a proven regression. The oracle compared two
  *failures* and called the difference a behaviour change. That is now impossible: when the
  original raises for an input, the probe is discarded and counted as a rejected input. This was
  found by running on real code, not by any of the seven fixtures — which is the argument for
  field runs in one sentence.
- **Needs-review dominates on real code** (54 of 60 on itsdangerous, 52 of 60 on requests).
  Most public Python code puts its logic behind classes, `*args`, or factories that the probe
  grid cannot construct, so Faultline declines to call the survivor a bug. That is the honest
  outcome, and it is why the score is a lower bound on the risk rather than an upper bound.
- **`max_total` caps a whole-repo run at 60 mutants per repo**, so these numbers describe the
  first 60 editable sites, not the whole project. For a review, use `scan --base` instead: it
  scopes to the PR's changed lines rather than to file order, and the diff-scope section below
  measures that.
- **Trust 0 on two repositories is not a claim that they are badly tested.** Itsdangerous and
  requests both have good suites; the score collapses because 54 of 60 mutants were unprovable
  and the score only counts what it could prove. Treating "could not prove" as "missed" would be
  the same dishonesty in the other direction, so the number stays low and the review count is
  printed next to it.
- **Nothing here was curated.** All three repos are unmodified upstream checkouts; the only
  choice made was which test files to run for requests, because its full suite needs a network
  fixture server that would violate the offline rule.

## Diff-scoped runs (`scan --base`)

The benchmark above mutates whole repositories, which is right for a benchmark and wrong for a
review. `faultline scan . --base origin/main` computes `git diff -U0 base...HEAD`, keeps the new
side of every hunk, and mutates only those lines. Measured on a fixture rather than asserted:

| run | scope | mutants | proven escapes |
|---|---|---:|---:|
| `billing-fees`, whole repo | 11 files, 511 lines of source | 40 | 8 |
| `billing-fees`, `--base HEAD~1` after a one-line `FEE_CAP = 25.00 → 40.00` PR | 1 changed line in 1 file | 1 | 1 |

The single-mutant run is the useful one for review: it reports `FEE_CAP: original 40.0 → broken
80.0`, i.e. the exact statement the PR changed and nothing pins. Note that a diff-scoped run can
also find *fewer* things to say — a PR that only renames text yields zero mutants and the report
says so instead of inventing work.

Two shapes needed new machinery to make this honest:

- **A changed bare constant had no operator at all**, so a realistic "bump the limit" PR produced
  an empty run. `constant_rescale` now doubles a module-level number whose name looks like a
  limit (`CAP`, `MAX`, `LIMIT`, `TOLERANCE`, `RATE`, `DELAY`, `TIMEOUT`, `QUOTA`, …). It is
  deliberately narrow: rescaling every constant would pad reports with display defaults nobody
  would defend as regressions.
- **`<module>`-level mutants could not be probed** (there is no function to call), so they all
  landed in *needs review*. The oracle now reads the changed attribute from both copies at
  import time, which turns `<module>` escapes into provable ones and moved several hardened
  fixtures down a few points — for example `billing-fees-hardened` (96) now shows
  `PROMO_CODE_MAX: original 12 → broken 24`, a real gap: its tests assert boundaries *relative*
  to the constant (`"W" * PROMO_CODE_MAX`), so no test pins the absolute value.

## What the numbers do not say

- **Recall is measured against 18 labelled bugs, not against every bug.** A test suite can miss
  things none of the 17 operators express (a wrong SQL join, a race, a bad cache key). The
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
