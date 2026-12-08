# Faultline demo video script

Rendered duration: **2:24** (hard limit 3:00). The beats below are recording notes, not playback timecodes. Upload to YouTube or Vimeo with embedding turned on.
Show the project working; no slides longer than 5 seconds.

Recording setup:

- Screen 1920×1080, browser zoom 110%, terminal font ≥ 18 pt, light theme for both
  (the UI follows `prefers-color-scheme`; light reads better compressed).
- Terminal prompt shortened to `$ `. Run `export PS1='$ '` and `cd` into the repo first.
- Serve the UI: `python3 -m http.server -d ui 8000`, open `http://localhost:8000`.
- Run `./eval.sh --fast` once before recording so `ui/report.js` is fresh.
- Nothing on screen should show a home directory, tokens or notifications.

Every number below is copied from `python3 -m faultline scan benchmarks/corpus/<fixture> --quiet`
and `./eval.sh`. They are not hand-maintained: `scripts/check_doc_numbers.py` parses each
transcript below, matches it to the fixture named in its own command line, and fails `./eval.sh`
if any number disagrees with the last recorded report — the same gate the README goes through.
Re-run `./eval.sh` after any engine change and the block above stays true by construction.

---

## 0:00–0:15 — Hook: the green check

**On screen:** terminal, one command, the corpus fixture's own suite.

```bash
$ (cd benchmarks/corpus/billing-fees && python3 -m unittest discover -s tests -q)
Ran 13 tests in 0.001s
OK
```

**Voice-over:**
> "An AI coding agent wrote this billing code, and it wrote these thirteen tests. All green.
> The question nobody asks is: if this code broke tomorrow, would these tests notice?"

Lower-third caption: *"This is a benchmark PR we wrote to look like typical agent output."*
(Say it once, early. It protects Presentation and honesty points.)

## 0:15–0:40 — What Faultline does, in one run

**On screen:**

```bash
$ python3 -m faultline scan benchmarks/corpus/billing-fees --quiet
  suite : 13 tests, exit 0 — green
  mutants: 40 injected, 27 killed, 13 survived, 0 invalid
  escaped: 8 proven regressions, 5 equivalent rewrites ruled out
  trust  : 71/100 (C) — FALSE GREEN
  claims : 9 checked, 4 drifted
  time   : 2.2 s
```

**Voice-over:**
> "Faultline breaks the code on purpose, forty times, in the ways AI agents tend to break
> it: a flipped sign, an `and` that becomes `or`, a limit set to zero. Each break goes into a
> throwaway copy, and the project's own tests run against it. Twenty-seven breaks were caught.
> Thirteen weren't. Then Faultline checks each survivor against real inputs, so it can tell a
> real bug from a harmless rewrite. Eight of them change behaviour. Under three seconds."

Highlight (box) `13 tests … green` and `8 proven regressions` on the same frame.

## 0:40–1:15 — The proof, in the browser

**On screen:** `http://localhost:8000` with `billing-fees` selected. The matrix starts in the
second half of the first screen, so no scrolling is needed before you start talking.

1. Point at the trust card: `71 / 100 · FALSE GREEN`. (2 s)
2. Point at the matrix: one row per function, one column per kind of break, crimson where the
   break survived. (5 s)
3. Click the crimson **Threshold Flatten** cell on `is_past_due`; it holds one mutant, so it
   opens directly on the escape. (Multi-mutant cells such as `late_fee` open on the first
   *escaped* tab, labelled `1 · abs_strip (escaped)`, with the caught sibling beside it.)

Panel content to hold on for ~8 s:

```
-    return days_late > 0 and balance > 0
+    return days_late > 0 or balance > 0

Ran 13 tests in 0.001s
OK
```

**Voice-over:**
> "Here's one. `is_past_due` should need both: the invoice is late *and* money is owed.
> Change `and` to `or`, and even a balance that isn't due yet counts as past due. The suite still passes. Left side, the break. Right side, the test log
> saying everything is fine."

4. Scroll to the counter-test block in the same panel.

**Voice-over:**
> "Faultline then writes the test that would have caught it, runs it green on the original
> code and red on the broken copy, and only shows it to you if both are true."

The `proof:` line is now safe to put on screen; it reads in the direction the reader expects,
e.g. `is_past_due(-250, 0.25): original False → broken True`.

## 1:15–1:40 — The second blind spot: the sign nobody tested

**On screen:** click the `late_fee` row, *Sign Flip* cell, first tab `abs_strip`. The row also
carries a `MOCKED` badge, which is worth one beat: the fixture's own tests patch `late_fee` out,
so an edit there could never have been seen.

```
-    return abs(min(raw, FEE_CAP))
+    return (min(raw, FEE_CAP))
```

**Voice-over:**
> "Here the tests can't tell whether `abs()` is there or not. Feed it a negative balance and
> today's code charges a six-dollar fee; without `abs()` it charges minus six. Nothing in the
> suite says which one is right. Faultline doesn't pretend to know your intent. It hands you
> the exact input, minus one hundred dollars, so a human makes the call."

Keep this framing. The generated counter-test pins **current** behaviour (+6.0), and the
fixture story says the abs() itself is the bug. Do not say "Faultline found the abs() bug".

## 1:40–2:00 — The README is part of the PR

**On screen:** scroll to *Claim drift*. Hold on two rows:

```
"Late fees are capped at $250."      DRIFT   claimed 250   code FEE_CAP = 25
>>> invoice_total(1000, days_late=3, promo="WELCOME") → 862.0    DRIFT   code returns 850.0
```

**Voice-over:**
> "Reviewers read the description, not the constants. The PR says fees are capped at two
> hundred fifty dollars. The code says twenty-five. The worked example prints 862; the code
> returns 850. Faultline checks the prose against the code, and when it can't prove either
> way, it says 'unverifiable' instead of guessing."

## 2:00–2:25 — Does it actually tell good tests from bad?

**On screen:** split terminal.

```bash
$ python3 -m faultline scan benchmarks/corpus/billing-fees-hardened --quiet
  mutants: 51 injected, 48 killed, 3 survived, 0 invalid
  escaped: 2 proven regressions, 1 equivalent rewrites ruled out
  trust  : 96/100 (A+) — HARDENED
```

Then cut to the tail of `./eval.sh --fast` (pre-recorded, it takes ~20 s):

```
escape precision : 1.000
escape recall    : 0.944
claim precision  : 1.000
claim recall     : 1.000
verdict accuracy : 1.000
all gates passed
```

**Voice-over:**
> "Same feature, with a test suite that actually pins the behaviour: ninety-six out of one
> hundred, and the two proven escapes are both unpinned *constant values* rather than
> logic the suite should have caught. Across seven benchmark PRs, every hardened suite scores
> above every weak one, by at least nineteen points. A separate audit checks the findings it can call. The constant edits are
> outside that check. One command reproduces the numbers."

Two honest caveats, say one of them, not both:

> "The two remaining escapes on the hardened version are a promo-code length and a page-size
> default: its tests compare against the constant instead of a literal, so nothing pins the
> number itself. That is the kind of gap Faultline is for."

or, if you have room, the field-run line: `itsdangerous` at a pinned commit, 297 tests green,
60 mutants, 6 proven escapes.

## 2:25–2:40 — How it's built

**On screen:** the *How it works* block of the README, or a 4-box diagram:
`mutate (AST) → run the PR's own tests → probe survivors with real inputs → write and verify a counter-test`.

**Voice-over:**
> "It's plain Python with zero dependencies. No network, no API keys, and no language model
> at runtime: every finding is a real broken copy that really passed the real tests."

## 2:40–2:50 — Limits and disclosure

**On screen:** end card.

```
Faultline — does your AI's green check mean anything?
github.com/kketchup777-cpu/genhacks-faultline    ./eval.sh
Python only · module-level functions are probed · built with AI coding agents (see project page)
```

**Voice-over:**
> "Today it handles Python and module-level functions. It was built during GenHacks with AI
> coding agents, which is exactly why we wanted a way to check their work."

---

## Shot list / pre-flight checklist

- [ ] `./eval.sh --fast` exits 0 on the commit being recorded; numbers above still match.
- [ ] `git status` clean except regenerated `ui/*.json|js` (don't film a dirty diff).
- [ ] Browser shows `localhost:8000`, not a `file:///Users/...` path.
- [ ] Panel logs do not show `/private/var/folders/...` or `/opt/homebrew/...` paths (the
      report sanitises sandbox paths, so this should already hold; check one panel before
      recording the long takes).
- [ ] Final cut ≤ 2:59. Export 1080p. Captions burned in or uploaded as SRT.
- [ ] YouTube: visibility Public or Unlisted, *Allow embedding* on. Paste the URL into Devpost
      and confirm the preview plays.
