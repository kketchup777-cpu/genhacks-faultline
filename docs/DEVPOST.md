# Devpost project page — Faultline

Paste-ready copy. Lines starting with `>>` are notes for the submitter; delete them before
pasting. Every fact below is resolved, including the AI disclosure table — no placeholders
remain.

>> Track: **AI, Agentic Systems, Cybersecurity, and Dev Tools**. The overview defines it as
>> "Your project integrates AI, makes software more secure, or helps developers build."
>> Faultline helps developers decide whether AI-written code is safe to merge. Do not pick Open.
>> Numbers below match `./eval.sh` on main and are enforced by `scripts/check_doc_numbers.py`,
>> which fails the build when a doc number drifts from `ui/metrics.json`.

---

## Name

**Faultline**

## Tagline (≤ 200 chars)

Your AI wrote the code and the tests, and they pass. Faultline breaks the code on purpose to
find out whether those tests would notice.

## Inspiration

Coding agents now write the feature and the tests in the same pull request. Both look
reasonable, CI goes green, and a reviewer approves. But a test written by the same agent often
checks the *shape* of the answer rather than the answer: "the fee is greater than zero", "the
result is not None", or a test that patches out the very function it claims to test. A green
check from tests like that tells you very little.

We wanted a tool that answers one question about a specific PR: **if this code broke, would its
tests notice?** We also kept seeing PR descriptions that promised one number while the code
used another, so the README became part of what gets checked.

## What it does

Point Faultline at a Python project with a test suite:

1. **It breaks the code on purpose.** It makes small, realistic edits to the source: flip a
   comparison, turn `and` into `or`, drop an `abs()` or a `min()` clamp, return early, move a
   boundary by one. There are 17 kinds of edit in 4 groups. Each edit goes into its own
   throwaway copy of the project.
2. **It runs the project's own tests against every broken copy.** If the tests fail, the break
   was caught. If they still pass, it *escaped*: that bug could ship with a green badge.
3. **It checks that an escape really matters.** Some edits change nothing observable. Faultline
   calls the original and the broken function on about 28 concrete inputs. If any output
   differs, it's a proven regression. If none do, it's reported as a harmless rewrite and left
   out of the score.
4. **It writes the missing test.** For each proven escape, it generates a test from the
   original code's behaviour and runs it twice. It has to pass on the original and fail on the
   broken copy, or it's thrown away.
5. **It checks the README against the code.** Caps, percentages, thresholds, CLI flags and
   worked examples (doctests) in the docs are compared with the constants and the executed
   code. Each claim comes back as verified, drift or unverifiable.

The result is a report with a **Trust Score** (0–100), a verdict (`FALSE GREEN`,
`MOSTLY TESTED` or `HARDENED`) and a **Kill Matrix**: one row per function or README claim, one
column per kind of break, green where the tests caught it and crimson where they didn't. Click a
crimson cell to see the broken line next to the passing test log.

Example from our benchmark: a billing PR with **13 of 13 tests passing**. Faultline made 40
broken copies and the tests caught 27. Of the 13 that got through, 8 really change behaviour.
One example: change `days_late > 0 and balance > 0` to `or` and an invoice that is already paid
counts as past due, but every test still passes. The README promises fees "capped at $250";
the code says `FEE_CAP = 25.00`. Trust score: 71/100, FALSE GREEN. The well-tested version of the
same feature scores 96/100, HARDENED.

## How we built it

- **Engine (Python 3.11+, standard library only).** `ast` for the edits, a runner that copies
  the project into a temp directory per edit and runs the suite with a timeout, a probing oracle
  that calls functions in a fresh interpreter, a counter-test generator, and a claim checker for
  README and docstrings. Edits run in parallel; the whole benchmark finishes in about 15 seconds on one laptop.
- **Report UI.** A static page in plain HTML, CSS and JavaScript with no framework, no build step
  and no network calls. It opens from disk.
- **Benchmark.** Seven small pull requests the agents wrote to look like typical agent output: four with
  weak tests and three "hardened" versions of the same features (billing, a drone wind-abort
  gate, a retry queue, a double-entry ledger). Each has hand-written ground truth listing the
  bugs that should escape and the README claims that should drift.
- **Checking our own numbers.** `./eval.sh` runs the whole pipeline and fails if quality drops.
  Two audit scripts share no code with the mutator. One re-applies every reported escape with
  plain text replacement and confirms the tests still pass and the behaviour changes. The other
  does the same for every ground-truth label, so a label the fixture's tests can actually catch
  gets removed.

Results from `./eval.sh` (reproducible with `./eval.sh --check`):

| measure | result |
|---|---|
| escape recall vs hand-labelled bugs | 0.944 (17 of 18) |
| audited escape precision | 1.000 — the audit re-invoked every candidate it could call: 32 of 32 re-applied and confirmed, 0 refuted. 9 further proven findings are module-level constant edits with no function to call, and are counted as unconfirmed rather than as hits. |
| README drift precision / recall | 1.000 / 1.000 (10 of 10) |
| correct verdict, weak vs hardened | 7 of 7 |
| gap between lowest hardened and highest weak trust score | +19 points |
| reporting every survivor, as plain mutation testing does | 41 of 79 survivors are proven regressions (0.519 precision) |


## Challenges we ran into

- **Telling a real bug from a harmless rewrite.** Plain mutation testing reports every
  surviving edit. A lot of them don't change behaviour, so a raw list is mostly noise. The
  probing oracle fixed that, and the cost is that we only probe functions we can call
  directly. Survivors inside class methods or factories are listed as *needs review* and not
  counted.
- **Our first numbers were too good.** An early version over-reported its escapes; when we added the
  independent audit, a quarter of them did not survive it. Two of our own ground-truth labels described bugs the
  fixture's tests could actually catch. We kept the audit, removed the bad labels, and wrote
  both mistakes up in `BENCHMARK.md`.
- **Being careful about what a generated test means.** A counter-test pins down what the code
  does *today*. That's only a fix if today's behaviour is correct, so Faultline shows the
  concrete input and leaves the decision to a person.
- **Claims without guesses.** Matching a sentence in a README to a constant is easy to get wrong.
  When two constants could match and neither shares a word with the sentence, Faultline says
  "unverifiable" instead of picking one.

## Accomplishments that we're proud of

- Every finding is a real broken copy that really passed the real tests. Nothing is a model's
  opinion, and no language model runs at runtime.
- One command (`./eval.sh`) reproduces every number on this page offline with no dependencies to
  install: about 25 seconds with `--fast`, about 50 seconds including the tool's own 104 tests.
- It tells good tests from bad: every hardened fixture scores above every weak one, with a
  19-point gap.

## What we learned

A passing test suite tells you that the code agrees with the tests. It doesn't tell you the
tests would disagree with broken code. Mutation testing answers the second question. Proving
each survivor and verifying each generated test are what keep the answer short enough that
someone will actually read it.

## What's next for Faultline

- A GitHub Action that posts the Trust Score and the top escapes as a PR comment (a
  copy-paste workflow that gates on `--base` + `--fail-under` already ships in `examples/`).
- Probing async functions and object-heavy methods, which still land in "needs review".
- JavaScript/TypeScript support.
- Reading a deleted guard as a finding: today only the *new* side of a diff can be mutated.

>> Edit this list to drop anything that ships before the deadline and move it into "What it does".

## Built with

`python` · `ast` · `unittest` · `subprocess` · `concurrent.futures` · `difflib` · `html` ·
`css` · `javascript` · `bash`

## Tools, libraries, APIs and AI disclosure

GenHacks rules: *"You can use open-source libraries, APIs, templates and AI tools if you list
them in your project description."* Here is the full list.

**Runtime dependencies:** none. Faultline uses only the Python standard library (`ast`,
`subprocess`, `unittest`, `difflib`, `concurrent.futures`, `json`, `re`, `argparse`,
`tempfile`, `importlib`). The UI is hand-written HTML, CSS and JavaScript with no framework, no
external fonts and no network calls. No external APIs, templates or datasets. The logo is inline
SVG made for this project.

**AI tools used to build it.** Every line of code in this repository was written by AI coding
agents under the entrant's direction. The entrant chose the competition, chose and approved the
idea, wrote the acceptance criteria, directed each agent's work and reviewed every result; the
entrant did not hand-write the implementation. That is disclosed plainly because this project is
about checking agent output — the disclosure should survive the same scrutiny we apply to a PR.

| tool | provider / harness | what it did |
|---|---|---|
| DeepSeek V4.1 Flash (DeepSeek-Hive) | DeepSeek, via the Paseo / pi agent harness | Implementation of `faultline/*`, `scripts/*`, `tests/*`, `eval.sh`; first drafts of the seven benchmark fixtures and the report UI from written specs; and the later fixes |
| Claude Opus 5.5 | Anthropic, via the pi agent harness | Design spec (`DESIGN.md`), the corpus authoring spec and report schema, this project page and the demo video script; also an internal mock-judging review of the first build |
| Google Antigravity agent | Google, via Antigravity | Early orchestration: repo scaffolding, initial task breakdown and acceptance-criteria drafts |
| Paseo and pi | agent orchestration harness | Running, coordinating and isolating the agents above (worktree isolation, per-agent prompts, subagent fan-out) |
| Playwright with Google Chrome | Microsoft / Google | Screenshots and click-through checks of the UI during review (not part of the product) |

No GPT-6.2 "Astra" model was used on this project, and no GitHub Copilot, Cursor or ChatGPT
session was used either.

No language model is called when Faultline runs. Counter-tests come from executing the original
code, and every one is run against both the original and the broken copy before it is shown.

**Original work, started during GenHacks.** The repository was created on December 7, 2026,
after submissions opened on November 1, 2026 (first commit `0bc487d`, 2026-12-07 16:25 EST). No
code from earlier projects was reused. The idea of mutation testing is decades old and tools like
mutmut and Stryker exist; Faultline's code is our own and does not use or copy them.

## Links

- Code: `https://github.com/kketchup777-cpu/genhacks-faultline`
- Demo video: see the Devpost video field (YouTube, embedding on, 2:45 per `docs/DEMO.md`)
- Try it: `git clone https://github.com/kketchup777-cpu/genhacks-faultline && cd genhacks-faultline && ./eval.sh` (Python 3.11+, nothing else)

## Image gallery (in this order)

1. Trust card plus the top of the Kill Matrix for `billing-fees` (1440×900 crop).
2. Drill-down panel: the `and` → `or` edit on `is_past_due` next to `Ran 13 tests … OK`.
3. Claim drift row: "capped at $250" vs `FEE_CAP = 25.00`.
4. Terminal: tail of `./eval.sh --fast` with `all gates passed`.
5. Weak vs hardened side by side: 77 FALSE GREEN vs 100 HARDENED.
