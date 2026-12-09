# Faultline

**[Watch the 2:31 demo video →](https://youtu.be/20R80znJECc)**

**Your AI wrote the code and the tests. The tests are green. Faultline finds out what that
green light is worth.**

Faultline makes a deliberate edit to a copy of the PR and runs its tests. If they still pass,
it probes the original and edited code with the same inputs. A changed result is evidence of
behaviour the tests missed; an inconclusive probe goes to review. Faultline also checks README
promises against the code and shows a counter-test only after running it against both copies.

![Billing PR: all 13 tests pass, but eight edits change behaviour the tests miss. Trust score: 71/100.](docs/img/billing-report.png)

```
 358 mutants injected across 7 AI-written PRs   →  279 caught  →  79 escaped the suite
  79 survivors probed against concrete inputs    →  41 proven regressions  →  16 harmless rewrites
  73 README claims cross-checked                 →  10 drift from the code
  32 reported escapes re-applied by an independent audit     →  precision 1.000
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

Seventeen mutation operators across four fault classes, plus the README check, are what Faultline
adds to that question.

Mutation testing has existed for decades, and it does answer "do the tests notice a change?".
Faultline is aimed at a narrower and more current question: ***does this specific AI-written PR
deserve to be trusted?*** So it reports along the five kinds of edit that AI PRs actually get
wrong (sign flips, flattened thresholds, early returns, off-by-one boundaries, doc-metric drift),
marks functions the tests mock out with a `MOCKED` badge, refuses to call a survivable mutant a
bug until it has proved behaviour changed, and treats the README as part of the artifact under
test.

## The 30-second version

1. `benchmarks/corpus/billing-fees` — an AI PR whose suite is **13/13 green**.
2. Faultline injects 40 regressions into throwaway copies and runs the suite on each.
3. **27 are caught, 13 survive.** Each survivor is replayed against concrete inputs to prove the
   behaviour really changed — that is the difference between *"the tests missed it"* and *"it
   does not matter"*. **8 are proven regressions; the other 5 are equivalent rewrites.**
4. The README claim `Late fees are capped at **$250**` is compared against `FEE_CAP = 25.00`
   and reported as drift, with the file and line. So is the docstring example that prints
   `862.0` while the code returns `850.0`.
5. For each proven escape, Faultline writes a test from the code's *current* behaviour and runs
   it twice: green on the original, red on the broken copy. Only then does it show it to you —
   labelled as a test that **pins today's behaviour**, not as a fix. It tells you the sign is
   unpinned and hands you `late_fee(-100, 0.02, 3): original 6.0 → broken -6.0`; whether 6.0 or
   -6.0 is correct is your call.

The commit that produced the numbers on this page also produced the fixture, so the story is
worth stating plainly: mutation testing measures whether the tests are *sensitive*, not whether
the code is *right*. In `billing-fees` the PR's own `abs()` is the suspicious line, and
Faultline's finding is that nothing in the suite can tell whether `abs()` is present. Both
readings are the same fact from two sides.

## Quickstart

```bash
git clone https://github.com/kketchup777-cpu/genhacks-faultline  # no dependencies, Python 3.11+
cd genhacks-faultline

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
python3 -m faultline scan path/to/your/repo --id my-pr \
    --test-cmd "python -m pytest -q" \
    --out ui/my-pr            # full report.json + report.js for the UI

python3 -m faultline scan . --base origin/main   # review a PR: only its changed lines
```

`--test-cmd` takes the command the project already uses; without it, Faultline guesses pytest
only when project markers suggest it and that interpreter has pytest installed. Otherwise it uses unittest discovery. `--out` writes the same
report schema the UI reads, so a scan of any repository can be opened in the matrix.

### Use it on your PR

Mutating a whole repository answers "has this project been tested for years?". A reviewer needs
"is *this diff* guarded?", which is what `--base` is for:

```bash
python3 -m faultline scan . --base origin/main --test-cmd "python -m pytest -q"
```

Faultline runs `git diff -U0 origin/main...HEAD`, keeps the **new side** of every hunk, and
breaks only those lines. Claim checks still consider the package's README and docstrings;
separate fixture projects are analysed when selected directly. Output leads with the mutation scope:

```
  scope  : 1 changed lines in 1 file(s) since origin/main — 1 mutants on them
  mutants: 1 injected, 0 killed, 1 survived, 0 invalid
  escaped: 1 proven regressions, 0 equivalent rewrites ruled out
  ...
          -FEE_CAP = 40.00
          +FEE_CAP = 80.0
          proof: FEE_CAP: original 40.0 → broken 80.0
```

Why the scope matters, measured on a one-line PR that bumps `FEE_CAP = 25.00` to `40.00` in the
`billing-fees` fixture: a whole-repo run injects 40 mutants; the same run with `--base HEAD~1`
injects **1** mutant, on the changed constant, and reports **1** proven escape — the statement the
PR actually changed and no test pins.

Three honest limits:

- Only the **new** side of a diff can be mutated. A PR that deletes a guard leaves nothing for
  Faultline to break on that line; deleting a `raise` shows up only as a claim-drift finding.
- A rename or a pure move is not followed: the new path is treated as added, so every line of it
  is in scope. That is deliberate — it over-reports rather than silently under-reports.
- If the base ref cannot be resolved, `scan` exits 2 with the reason. It never silently falls
  back to whole-repo mutation, because quietly doing more work is how a review tool loses trust.

#### As a CI gate

`--fail-under` turns the score into an exit code:

```bash
python3 -m faultline scan . --base origin/main \
    --test-cmd "python -m pytest -q" --fail-under 80
# exit 0 when the trust score is at least 80, exit 1 otherwise
```

[`examples/github-action.yml`](examples/github-action.yml) is a copy-paste workflow that does
exactly that on every pull request and uploads the report as an artifact. It is an example only —
it is not enabled on this repository, because a workflow that mutates its own source on every
push would make the commit history unreadable during judging.

### Field runs

The benchmark fixtures are written for this project, so `scripts/field.sh` also runs the real
tool on three unmodified public repositories at pinned commits:

| repo | own suite | mutants | proven escapes | needs review |
|---|---|---:|---:|---:|
| pallets/itsdangerous `672971d6` | 297 pass | 60 | 6 | 54 |
| jd/tenacity `72a0d432` | 184 pass | 60 | 3 | 9 |
| psf/requests `76dfda3d` (two test modules) | 216 pass | 60 | 5 | 52 |

Honest reading: the first field run produced false positives that the audit caught (`loads(-250):
original TypeError → broken None` was being scored as a bug), which is why the oracle now
discards probes the original code rejects. On real code most survivors land in *needs review*,
because public Python hides its logic behind classes and `*args` the probe grid cannot build.
`BENCHMARK.md` has the full write-up including the parts that look bad.

Then open `ui/index.html`. After a run it shows the report you just generated; from a fresh
clone (no run yet) it shows the committed sample in `ui/fixtures/demo-report.js`, so it always
renders something. Serving the folder (`python3 -m http.server -d ui 8000`) lets the page read
`ui/report.json` directly instead of the embedded copy.

## What the report tells you

**Trust Score (0–100).** One number, recomputed from the numbers printed next to it:

```
considered = killed + real_escapes                          # proven bugs only
detection  = killed / considered                            # what the suite actually caught

score = 100
      − 100 × (1 − detection)                               # the silent-regression gap
      −  10 × mock_shadowed / considered                    # tests that patch the code they test
      −  12 × drifted_claims / total_claims                 # README promises vs code
clamp to 0…100

verdict:   ≥95 HARDENED    ≥85 MOSTLY TESTED    else FALSE GREEN
grade:    A+ ≥95  A ≥90  B ≥80  C ≥70  D ≥60  F <60
```

This formula requires a green baseline with at least one test. If the original tests fail or
none run, `scan` skips mutation and exits 2. A green suite with no considered edits (or fewer
than three and still-unproven survivors) gets **INSUFFICIENT EVIDENCE**, not a passing grade.

Read it as *"of the behavioural changes Faultline could both inject and prove, what share did
this PR's own tests catch?"* Two categories are deliberately excluded from the score and
reported separately instead:

- **equivalent rewrites** (`equivalent_escapes`) — a mutant that provably does not change
  behaviour. Counting it would punish a suite for missing a change that changes nothing.
- **needs review** (`needs_review`) — survivors Faultline could not drive from outside (a class
  method, a `*args` function, a factory). Accusing the suite of missing them would be a guess,
  so they are listed as "cannot confirm" rather than counted against the score. This is why the
  score is a lower bound on the risk, not an upper bound.

**Kill Matrix.** Four columns cover code edits; the fifth checks documented claims.
Function rows distinguish caught edits, proven escapes, harmless rewrites and edits needing
review. Claim rows say whether the prose agrees with the code. Click a cell to see the
three-line sabotage diff next to the deceptive test log.

**Plain-English explanations.** Every cell carries a sentence written for someone who does not
live in a debugger: *"the cap is still there in the source, so reviewers approve it, but it no
longer caps anything."*

## How it works

```
faultline/mutator.py     AST sabotage: 17 operators, 4 fault classes, deterministic order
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
| `billing-fees` | weak | invoice late fees; `abs()` hides the sign, the cap is 10x smaller than documented | 13 green | 71 | FALSE GREEN |
| `billing-fees-hardened` | hardened | same feature; sign, cap and one-cent boundary pinned | 14 green | 96 | HARDENED |
| `drone-guard` | weak | wind + gust abort gate; the gust spread is computed backwards | 13 green | 58 | FALSE GREEN |
| `drone-guard-hardened` | hardened | same gate; exact decisions at and around each limit | 13 green | 100 | HARDENED |
| `queue-retry` | weak | retry/backoff; cap dropped, attempt boundary off by one | 12 green | 77 | FALSE GREEN |
| `queue-retry-hardened` | hardened | same policy; `MAX_ATTEMPTS ± 1` and the cap covered | 15 green | 100 | HARDENED |
| `ledger-balance` | weak | double-entry posting; a guard raise turned into `pass` | 12 green | 73 | FALSE GREEN |

Ground truth is written by hand *before* the tool runs, and then **audited** rather than
trusted: `scripts/verify_gt_escapes.py` re-applies each labelled edit with plain text
replacement and requires the suite to stay green *and* the behaviour to change. A label that
fails is deleted, not excused. Separately, `scripts/verify_findings.py` replays the callable findings with its own probe grid.
Of 41 proven changes, 32 have callable targets. The other 9 are module constants and are outside
this independent precision estimate. Another 22 survivors need review and are not claimed as bugs.

| metric | value | how it is measured |
|---|---:|---|
| escape precision | **1.000** | 32 of 32 auditable escapes re-applied and confirmed, 0 refuted (9 module-constant findings not independently checked) |
| escape recall | **0.944** | 17/18 labelled signature bugs found |
| claim-drift precision | **1.000** | 10/10 flagged README claims really drift |
| claim-drift recall | **1.000** | 10/10 labelled drifts flagged |
| repo verdict accuracy | **1.000** | all 7 fixtures land on the right verdict |
| trust separation | **+19** | lowest hardened (96) above highest weak (77) |
| runtime | **~15 s** | 358 mutants at 6 jobs; the whole gate is ~25 s fast, ~50 s with the tool's own tests |

`scripts/gate.py` fails the build if precision drops below 0.95, recall below 0.80, or the
weak/hardened fixtures stop separating, and `scripts/check_doc_numbers.py` fails it if any number
quoted in the docs (including this table) disagrees with `ui/metrics.json`. Details, including what the naive baseline scores
(41 proven changes among 79 survivors) and the fixtures the audit rejected during development, are in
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

**AI tools used to build it — the full list.** Faultline is a coding-agent project about
coding-agent output, so this disclosure is the one a judge should read first. Every line of code,
every fixture, every ground-truth label, every script and the entire UI in this repository was
written by AI coding agents under the entrant's direction. The entrant chose the competition,
chose and approved the idea, wrote the acceptance criteria, directed each agent's work and
reviewed every result; the entrant did not hand-write the implementation.

| Tool | Contribution |
|---|---|
| DeepSeek V4.1 Flash (DeepSeek-Hive) | Implemented the mutation engine, tests, benchmark fixtures and first report UI from project specs. |
| GPT-6.2 Astra | Implemented and verified corrections from blind judging, including report checks and presentation fixes. |
| Claude Opus 5.5 | Drafted design and corpus specs, the submission copy and demo script; independently reviewed the public clone. |
| Gemini 4 Neon; Google Antigravity | Neon coordinated the build and verification. Antigravity supported early scaffolding and task planning. |
| Paseo / pi | Ran and coordinated the coding agents. |
| ego-browser | Checked the report in a browser and captured the Devpost gallery at desktop and phone widths. |
| Kokoro v1.0 (local neural TTS); FFmpeg | Synthesised the demo narration and assembled the 2:31 hybrid demo video. |

The analysis runs locally and does not call a language model.

**What that means for the claims in this README, honestly.** Several parts of this project are
only trustworthy because the agents were checked rather than believed:

- The independent audits in `scripts/verify_findings.py` and `scripts/verify_gt_escapes.py` exist
  because an agent-written first version over-reported its escapes and the audit could only
  confirm a subset of them — and because two agent-written ground-truth labels described bugs the
  fixtures' own tests could actually catch. Both mistakes are written up in `BENCHMARK.md` rather than quietly fixed.
- Several unit tests exist specifically to pin down bugs the agents shipped and later lost:
  the oracle's probe budget, the equivalent-mutant rules, a UTF-8 source-splicing bug, and the
  rejection of "identical `TypeError` on every probe" as evidence of equivalence.
- The trust score, every metric and every doc number is now produced by a script and cross-checked
  by `scripts/check_doc_numbers.py` in `./eval.sh`, so a stale sentence fails the build instead of
  reaching a judge.
- The logo is an inline SVG generated by an agent, not drawn by the entrant.

**No prior-work reuse:** this repository was created for GenHacks inside the submission window;
no Fall 2026 hackathon code was carried over.

## Repository map

```
eval.sh                  the one command that produces every number above
faultline/
  mutator.py             AST sabotage: 17 operators across 4 fault classes, deterministic order
  runner.py              one throw-away copy per mutant, timeout, kill/survive/invalid/timeout
  oracle.py              differential probing: real regression or equivalent rewrite?
  countertest.py         synthesise → run on pristine (must pass) → run on mutant (must fail)
  claim_drift.py         README + docstring claims vs constants, comparisons, argparse, doctests
  engine.py              per-repo pipeline, parallel across mutants
  report.py              trust score, headlines, report.json + report.js
  diffscope.py           git diff -U0 -> the changed lines a review should focus on
  cli.py                 scan (--base/--test-cmd/--out/--fail-under) / bench / claims / operators
benchmarks/corpus/       7 fixture PRs, each with auditable ground truth
scripts/
  verify_corpus.py       fixture self-check (suite green, labels well-formed)
  verify_gt_escapes.py   re-applies every labelled bug independently of the mutator
  verify_findings.py     re-applies every *reported* bug and confirms the behaviour changed
  score.py               precision / recall / verdict accuracy against ground truth
  gate.py                fails the build when a threshold is missed
  compare_metrics.py     proves two runs produce identical metrics
  refresh_ground_truth.py regenerates labels from the current source, then verifies them
  merge_metrics.py       folds the accuracy numbers into the report the UI reads
  check_doc_numbers.py   fails the build when a doc quotes a number the tool disagrees with
  field.sh               runs the real tool on public repos at pinned commits (needs network)
examples/                 a copy-paste GitHub Action (not enabled here)
tests/                  117 tests: mutator, the inject→run→prove→repair chain, claims, scoring
ui/                      standalone static report (no build step, no network)
docs/                    report schema, internal contracts, corpus authoring spec
DESIGN.md                why the kill matrix looks the way it does
BENCHMARK.md             the measured numbers, the audits, and what they do not prove
```

## License

MIT. See [`LICENSE`](LICENSE).
