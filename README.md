# Faultline

**Your AI wrote the code and the tests. The tests are green. Faultline finds out what that
green light is worth.**

Faultline opens a pull request, breaks the code on purpose in the ways AI coding agents break
it, and then runs the PR's own test suite against every break. Whatever still passes is a bug
that shipped with a green CI badge. It then checks the README against the code, because prose
is not compiled, and it writes the counter-tests that would have caught each escape — after
proving that those tests actually fail on the broken code.

```
 373 mutants injected across 7 AI-written PRs   →  283 killed  →  90 escaped
  90 escapes probed against concrete inputs     →  34 proven regressions  →  9 harmless rewrites
  73 README claims cross-checked                →  10 drift from the code
  every finding re-applied by an independent audit  →  27/27 confirmed  →  precision 1.000
```

Run it: `./eval.sh` (no keys, no network, no container).

---

## The problem this exists for

AI coding agents are very good at producing two things at the same time: plausible code, and
tests that pass. Those tests are often written against the *shape* of the code rather than its
behaviour:

| What the AI writes | Why it stays green |
|---|---|
| `self.assertGreater(fee(-100, 0.02, 3), 0)` | `abs()` makes the sign bug invisible |
| `with mock.patch("billing.fees.late_fee"): …` | the real function never runs |
| `self.assertIsNotNone(result)` | `None` is the only failure it can see |
| `try: … except Exception: pass` | the exception it was meant to catch is swallowed |
| `assert result in {"GO", "ABORT"}` | both branches are acceptable by construction |

And separately, the PR description says *"late fees are capped at $250"* while `FEE_CAP = 25.00`.
Nothing fails. Every reviewer reads the prose and approves the diff.

Mutation testing has existed for decades, and it does answer "do the tests notice a change?".
Faultline is aimed at a narrower and more current question: ***does this specific AI-written PR
deserve to be trusted?*** So it reports along the six failure signatures that AI PRs actually
show (sign flips, flattened thresholds, mock bypasses, early returns, off-by-one boundaries,
doc-metric drift), it refuses to call a survivable mutant a bug until it has proved behaviour
changed, and it treats the README as part of the artifact under test.

## The 30-second version

1. `benchmarks/corpus/billing-fees` — an AI PR whose suite is **13/13 green**.
2. Faultline injects 43 regressions into throwaway copies and runs the suite on each.
3. **31 are caught, 12 survive.** Each survivor is replayed against concrete inputs to prove the
   behaviour really changed — that is the difference between *"the tests missed it"* and *"it
   does not matter"*. **6 are proven regressions; the other 6 are harmless rewrites or cannot be
   driven from outside.**
4. The README claim `Late fees are capped at **$250**` is compared against `FEE_CAP = 25.00`
   and reported as drift, with the file and line. So is the docstring example that prints
   `862.0` while the code returns `850.0`.
5. For each proven escape, Faultline writes a test, runs it green on the original, red on the
   mutant, and only then shows it to you.

The card at the top of the report reads `77 / 100 · FALSE GREEN` and
`6 of 37 injected regressions slipped past the suite`, with the 6 unproven survivors listed
separately as *needs review* rather than being counted as bugs.

## Quickstart

```bash
git clone <this repo> && cd genhacks-open/repo     # no dependencies, Python 3.11+

./eval.sh                     # full benchmark: corpus → report → score → own tests
./eval.sh --fast              # skip Faultline's own test suite
./eval.sh --check             # prove the metrics reproduce across two independent runs

python3 -m faultline operators                      # the mutation catalogue
python3 -m faultline scan benchmarks/corpus/billing-fees          # one repo, human output
python3 -m faultline scan benchmarks/corpus/billing-fees --json   # machine output
python3 -m faultline bench benchmarks/corpus --out ui             # all fixtures → ui/
python3 -m faultline claims path/to/repo                          # README check only
```

Point it at your own repo (anything with a Python test suite):

```bash
python3 -m faultline scan path/to/your/repo --id my-pr
```

Then open `ui/index.html` (works from `file://` because `ui/report.js` embeds the report) or
serve the folder (`python3 -m http.server -d ui 8000`) to look at the Kill Matrix.

## What the report tells you

**Trust Score (0–100).** One number, recomputed from the numbers printed next to it:

```
considered = killed + real_escapes                          # proven bugs only
detection  = killed / considered                            # what the suite actually caught

score = 100
      − 100 × (1 − detection)                               # the silent-regression gap
      −  10 × mock_shadowed / considered                    # tests that patch the code they test
      −  12 × drifted_claims / total_claims                 # README promises vs code
      −   5 if the suite was already red before mutation
clamp to 0…100

verdict:  =100 HARDENED    ≥85 MOSTLY TESTED    else FALSE GREEN
grade:    A+ ≥95  A ≥90  B ≥80  C ≥70  D ≥60  F <60
```

Read it as *"of the behavioural changes Faultline could both inject and prove, what share did
this PR's own tests catch?"* Two categories are deliberately excluded from the score and
reported separately instead:

- **equivalent rewrites** (`equivalent_escapes`) — a mutant that provably does not change
  behaviour. Counting it would punish a suite for missing a change that changes nothing.
- **needs review** (`needs_review`) — survivors Faultline could not drive from outside (a class
  method, a `*args` function, a factory). Accusing the suite of missing them would be a guess,
  so they are listed as "cannot confirm" rather than counted against the score. This is why the
  score is a lower bound on the risk, not an upper bound.

**Kill Matrix.** Rows are the functions and README claims, columns are the six fault classes.
Green = the suite caught it. Crimson = it survived, i.e. a false green. Click a cell to see the
three-line sabotage diff next to the deceptive test log.

**Plain-English explanations.** Every cell carries a sentence written for someone who does not
live in a debugger: *"the cap is still there in the source, so reviewers approve it, but it no
longer caps anything."*

## How it works

```
faultline/mutator.py     AST sabotage: 15 operators, 6 fault classes, deterministic order
faultline/runner.py      one throw-away copy per mutant, wall-clock timeout, kill/survive/invalid
faultline/oracle.py      differential probing: is the survivor a real bug or an equivalent rewrite?
faultline/countertest.py synthesise → execute on pristine (must pass) → execute on mutant (must fail)
faultline/claim_drift.py README + docstring claims vs constants, comparisons, argparse, doctests
faultline/engine.py      per-repo pipeline, parallel across mutants
faultline/report.py      trust score, headlines, report.json + report.js
faultline/cli.py         scan / bench / claims / operators
```

Three design decisions matter more than the rest:

1. **A survivor is a hypothesis, not a finding.** `abs(x)` → `x` is a real bug if any caller
   passes a negative number and a harmless rewrite if none does. So each survivor is replayed
   in a fresh interpreter against ~28 deterministic probes (arguments harvested from the repo's
   own tests first, then a name/annotation-driven grid that includes negatives, zero, boundary
   values and the changed default). Different output ⇒ `real`. Identical output on every probe ⇒
   `equivalent`, and it is excluded from the precision calculation. This is the difference
   between a tool that shouts and a tool you can trust.
2. **A counter-test has to fail on the broken code.** Generated assertions are executed twice:
   green on the pristine repo, red on the mutant, and the failure has to be *that* test. Anything
   else is rejected with the reason attached (`countertests_rejected` in the report). No LLM
   writes an assertion that nobody verified.
3. **Claim checks are conservative by construction.** A claim is `verified` only when the code or
   an executed doctest agrees, `drift` when the code provably disagrees, and `unverifiable`
   otherwise — never guessed. If two cap constants could match and neither shares a word with the
   sentence, the claim is reported as unverifiable instead of being scored as a hit.

## Benchmark: does it actually discriminate?

`./eval.sh` runs seven fixture PRs (`benchmarks/corpus/`) split into **weak** (AI-written,
false-green) and **hardened** (same feature, genuinely tested) pairs:

| fixture | kind | what it is | suite | trust | verdict |
|---|---|---|---:|---:|---|
| `billing-fees` | weak | invoice late fees; `abs()` hides the sign, the cap is 10x smaller than documented | 13 green | 77 | FALSE GREEN |
| `billing-fees-hardened` | hardened | same feature; sign, cap and one-cent boundary pinned | 14 green | 100 | HARDENED |
| `drone-guard` | weak | wind + gust abort gate; the gust spread is computed backwards | 13 green | 62 | FALSE GREEN |
| `drone-guard-hardened` | hardened | same gate; exact decisions at and around each limit | 13 green | 100 | HARDENED |
| `queue-retry` | weak | retry/backoff; cap dropped, attempt boundary off by one | 12 green | 78 | FALSE GREEN |
| `queue-retry-hardened` | hardened | same policy; `MAX_ATTEMPTS ± 1` and the cap covered | 15 green | 100 | HARDENED |
| `ledger-balance` | weak | double-entry posting; a guard raise turned into `pass` | 12 green | 77 | FALSE GREEN |

Ground truth is written by hand *before* the tool runs, and then **audited** rather than
trusted: `scripts/verify_gt_escapes.py` re-applies each labelled edit with plain text
replacement and requires the suite to stay green *and* the behaviour to change. A label that
fails is deleted, not excused. Separately, `scripts/verify_findings.py` replays **every** escape
the tool claims and confirms it with its own probe grid, so precision is measured, not asserted.

| metric | value | how it is measured |
|---|---:|---|
| escape precision | **1.000** | 27/27 claimed escapes confirmed by the independent audit |
| escape recall | **0.944** | 17/18 labelled signature bugs found |
| claim-drift precision | **1.000** | 10/10 flagged README claims really drift |
| claim-drift recall | **1.000** | 10/10 labelled drifts flagged |
| repo verdict accuracy | **1.000** | all 7 fixtures land on the right verdict |
| trust separation | **+22** | lowest hardened (100) above highest weak (78) |
| runtime | **~13 s** | 373 mutants at 6 jobs, whole gate under 30 s |

`scripts/gate.py` fails the build if precision drops below 0.95, recall below 0.80, or the
weak/hardened fixtures stop separating. Details, including what the naive baseline scores
(0.378 precision) and the fixtures the audit rejected during development, are in
[`BENCHMARK.md`](BENCHMARK.md).

## Limitations (please read these before trusting the score)

- **Python only.** The mutator and the oracle both speak `ast`; the JS/TS story is not written.
- **Module-level functions.** A survivor inside a class method or an async function can be
  detected but cannot be behaviourally probed, so it is reported as `unproven` rather than
  counted as a bug. That makes precision conservative and recall incomplete for OO code.
- **~28 probes per function.** A bug that only appears for `days=31` when 31 is not in the grid
  is missed. The grid is published in `faultline/oracle.py` and is deliberately readable.
- **Claim extraction is regex-shaped.** It recognises caps, percentages, threshold directions,
  CLI flags, doctest examples, raise guarantees and retry counts. A prose promise that does not
  use one of those shapes is invisible to it — the report says so (`claims_unverifiable`).
- **A green suite is assumed to be the spec.** If the tests are wrong, Faultline will faithfully
  report that the mutants agree with them.
- **Equivalent-mutant detection is sampling, not proof.** `equivalent` means "identical on every
  probe", not "provably identical". The report never claims more than that.

## Tools, Libraries, APIs & AI Disclosure

Per the GenHacks rules, everything used to build this is listed here.

**Runtime dependencies: none.** Faultline imports only the Python standard library (`ast`,
`subprocess`, `difflib`, `concurrent.futures`, `unittest`, `json`, `re`, `argparse`). No
network calls, no telemetry, no external binaries. The UI is hand-written HTML/CSS/JS with no
framework, no bundler and no external fonts.

**AI tools used, honestly.** This is a coding-agent project about coding-agent output, so the
disclosure matters more than usual:

- **DeepSeek-Hive (`deepseek-v4.1-flash`) via the Paseo harness** wrote the first draft of the
  seven corpus fixtures (`benchmarks/corpus/*`) and the report UI (`ui/index.html`,
  `styles.css`, `app.js`) from two written specs I authored first: `docs/corpus-spec.md` and
  `docs/report-schema.md`. It was also given the fixture *designs* (which bug each PR should
  ship) rather than being asked to invent the benchmark. I then edited the fixtures and rewrote
  the ground-truth labels myself.
- **The engine is mine, written in pair-programming with the same agent**: `faultline/mutator.py`,
  `runner.py`, `oracle.py`, `countertest.py`, `claim_drift.py`, `engine.py`, `report.py`,
  `cli.py` and every script in `scripts/`. Design decisions in the README (proving a survivor
  before reporting it, executing a counter-test on both sides, refusing to count unprovable
  mutants) came out of debugging this code, not from a model's suggestion.
- **Two things in this repo exist because the agent was wrong.** The independent audits in
  `scripts/verify_findings.py` and `scripts/verify_gt_escapes.py` were written after an agent-built
  version of the tool reported 37 escapes of which the audit could only confirm 32 — and after
  two hand-written ground-truth labels turned out to be catchable by the fixtures they claimed
  were blind. Both are documented in `BENCHMARK.md` rather than quietly fixed.
- **No LLM is called at runtime.** Faultline's counter-tests are derived from observed behaviour
  and executed twice before they are shown; no text in the report is model-generated. The whole
  tool runs offline with an empty dependency list.
- No other AI coding assistants (Copilot, Claude Code, Cursor) were used on this repository.

**Other third-party components:** none beyond the Python standard library. No APIs, no
templates, no datasets, no fonts, no icons (the one logo is inline SVG I wrote).

**No prior-work reuse:** this repository was created for GenHacks inside the submission window;
no Fall 2026 hackathon code was carried over.

## Repository map

```
eval.sh                  the one command that produces every number above
faultline/
  mutator.py             AST sabotage: 16 operators across 4 fault classes, deterministic order
  runner.py              one throw-away copy per mutant, timeout, kill/survive/invalid/timeout
  oracle.py              differential probing: real regression or equivalent rewrite?
  countertest.py         synthesise → run on pristine (must pass) → run on mutant (must fail)
  claim_drift.py         README + docstring claims vs constants, comparisons, argparse, doctests
  engine.py              per-repo pipeline, parallel across mutants
  report.py              trust score, headlines, report.json + report.js
  cli.py                 scan / bench / claims / operators
benchmarks/corpus/       7 fixture PRs, each with auditable ground truth
scripts/
  verify_corpus.py       fixture self-check (suite green, labels well-formed)
  verify_gt_escapes.py   re-applies every labelled bug independently of the mutator
  verify_findings.py     re-applies every *reported* bug and confirms the behaviour changed
  score.py               precision / recall / verdict accuracy against ground truth
  gate.py                fails the build when a threshold is missed
  compare_metrics.py     proves two runs produce identical metrics
  refresh_ground_truth.py regenerates labels from the current source, then verifies them
tests/                   57 tests: mutator, the inject→run→prove→repair chain, claims, scoring
ui/                      standalone static report (no build step, no network)
docs/                    report schema, internal contracts, corpus authoring spec
DESIGN.md                why the kill matrix looks the way it does
BENCHMARK.md             the measured numbers, the audits, and what they do not prove
```

## License

MIT. See [`LICENSE`](LICENSE).
