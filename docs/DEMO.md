# Faultline demo video script

Target length **2:45** (hard limit 3:00). Upload to YouTube or Vimeo with embedding turned on.
Show the project working; no slides longer than 5 seconds.

Recording setup:

- Screen 1920×1080, browser zoom 110%, terminal font ≥ 18 pt, light theme for both
  (the UI follows `prefers-color-scheme`; light reads better compressed).
- Terminal prompt shortened to `$ `. Run `export PS1='$ '` and `cd` into the repo first.
- Serve the UI: `python3 -m http.server -d ui 8000`, open `http://localhost:8000`.
- Run `./eval.sh --fast` once before recording so `ui/report.js` is fresh.
- Nothing on screen should show a home directory, tokens or notifications.

Beats marked **[needs F#]** depend on a fix in `docs/REVIEW.md`. If the fix has not landed, use
the fallback line given in that beat. Every number below was measured on `main` 2d1c0dd with
`python3 -m faultline scan …` and `./eval.sh --fast` on 2026-12-07; re-check them after any engine
change and update the script before recording.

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
  mutants: 43 injected, 31 killed, 12 survived, 0 invalid
  escaped: 6 proven regressions, 1 equivalent rewrites ruled out
  trust  : 77/100 (C) — FALSE GREEN
  claims : 9 checked, 4 drifted
  time   : 1.7 s
```

**Voice-over:**
> "Faultline breaks the code on purpose, forty-three times, in the ways AI agents tend to break
> it: a flipped sign, an `and` that becomes `or`, a limit set to zero. Each break goes into a
> throwaway copy, and the project's own tests run against it. Thirty-one breaks were caught.
> Twelve weren't. Then Faultline checks each survivor against real inputs, so it can tell a
> real bug from a harmless rewrite. Six of them change behaviour. Under two seconds."

Highlight (box) `13 tests … green` and `6 proven regressions` on the same frame.

## 0:40–1:15 — The proof, in the browser

**On screen:** `http://localhost:8000` with `billing-fees` selected. **[needs F6]** for the
matrix to be visible without scrolling; fallback: click the *Invoice late fees* card, then scroll
to *Kill matrix* in one smooth move.

1. Point at the trust card: `77 / 100 · FALSE GREEN`. (2 s)
2. Point at the matrix: one row per function, one column per kind of break, crimson where the
   break survived. (5 s)
3. Click the crimson **Threshold Flatten** cell on `is_past_due`. It holds a single mutant,
   so it opens on the right one today. (Multi-mutant cells such as `late_fee` open on a
   *killed* tab until **F4** lands; pick the escaped tab by hand there.)

Panel content to hold on for ~8 s:

```
-    return days_late > 0 and balance > 0
+    return days_late > 0 or balance > 0

Ran 13 tests in 0.001s
OK
```

**Voice-over:**
> "Here's one. `is_past_due` should need both: the invoice is late *and* money is owed.
> Change `and` to `or`, and an invoice that's already paid but a few days old counts as
> past due. The suite still passes. Left side, the break. Right side, the test log
> saying everything is fine."

4. Scroll to the counter-test block in the same panel.

**Voice-over:**
> "Faultline then writes the test that would have caught it, runs it green on the original
> code and red on the broken copy, and only shows it to you if both are true."

**[needs F3]** for the proof sentence to read in the right direction. Until then do not put the
`proof:` line on screen; it currently prints original and mutant values the wrong way round.

## 1:15–1:40 — The second blind spot: the sign nobody tested

**On screen:** click the `late_fee` row, `abs_strip` mutant (today it sits in the *Mock Bypass*
column, **[needs F7]** to move it under *Sign Flip*).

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
  mutants: 56 injected, 51 killed, 5 survived, 0 invalid
  escaped: 0 proven regressions, 1 equivalent rewrites ruled out
  trust  : 100/100 (A+) — HARDENED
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
> "Same feature, with a test suite that actually pins the behaviour: zero proven escapes, one
> hundred out of one hundred. Across seven benchmark PRs, every hardened suite scores above
> every weak one. Every escape Faultline reports is re-applied by a separate audit script that
> shares no code with the mutator, and one command reproduces all of these numbers."

If F5 has not landed, say "every audited escape" rather than "every escape" (27 of 34 tool-proven
escapes are audited today; 7 cannot be called by the audit).
If F8 (field runs) has landed, replace the last sentence with one real-repo result on screen.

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
github.com/kketchup777-cpu/<repo>    ./eval.sh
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
- [ ] Panel logs do not show `/private/var/folders/...` or `/opt/homebrew/...` paths
      (**[needs F9]**; otherwise crop the command line out of the log pane).
- [ ] Final cut ≤ 2:59. Export 1080p. Captions burned in or uploaded as SRT.
- [ ] YouTube: visibility Public or Unlisted, *Allow embedding* on. Paste the URL into Devpost
      and confirm the preview plays.
