# DESIGN.md — the Kill Matrix

## The one thing a judge should remember

A grid of crimson cells in a table that is otherwise green, with the caption
**"every test passed"**.

That is the whole product in one image: the suite is green, the code is broken, and the gap
between the two is drawn as a heatmap you can read in ten seconds without knowing what a
mutant is.

## Why a matrix (and not a list)

A list of findings reads as opinions. A matrix reads as coverage. Each axis carries information
the reader already cares about:

- **Rows** are things a reviewer would recognise from the PR: function names (`late_fee`,
  `should_abort`, `next_delay`) and, at the bottom of the same grid, the README claims
  (`Late fees are capped at $250`). Putting promises next to functions is the argument: both are
  things the PR asserted, and both are things nobody checked.
- **Columns** are the six AI-failure signatures, in a fixed order: Sign Flip, Threshold
  Flatten, Mock Bypass, Early Return, Boundary Off-by-One, Doc Metric Drift. A fixed order lets
  a returning user compare two PRs by eye.

Empty cells matter as much as filled ones: a row of empty cells says "this function happens not
to be vulnerable to those six classes", which prevents the matrix from reading as fake noise.

## Visual grammar

| Element | Encoding |
|---|---|
| Killed (suite caught it) | deep green fill, dark green text, label `KILLED` |
| Survived (false green) | crimson fill, label `SURVIVED`, and the word `ESCAPED` in the detail panel |
| No mutant in this class | paper background, hairline rule, no label |
| Selected cell | 2px ink outline plus a caret, never colour alone |
| Row label | monospace function name + file:line beneath it |

Rules:

1. **Never colour alone.** Every cell carries text; every status chip carries a word. The report
   is readable in greyscale and to a colour-blind judge.
2. **One accent.** The palette is warm paper + one blue for interactive affordance. Red and green
   are reserved exclusively for audit status, so a crimson cell can never be mistaken for
   decoration.
3. **Density over decoration.** Cells are 56×44 px on desktop, 48×40 px on phone, with the matrix
   scrolling horizontally rather than shrinking into illegibility. No drop shadows, no gradients,
   no rounding beyond 3px.
4. **Tabular numerals** everywhere a number can be compared (trust score, counts, precision):
   judge-side skimming needs columns to line up.

## The 10-second read (top of page)

```
       60 / 100   D              FALSE GREEN
       13 of 36 injected bugs slipped past a fully green suite
       the suite exits 0 · 2 README claims disagree with the code · 1.0 s
  (sample from benchmarks/corpus/drone-guard; every number here is real)
```

Order is deliberate: the number, then the verdict in words, then the count that produced it,
then the receipts. A judge who reads only the first line still gets the finding; a judge who
reads the second line gets the mechanism.

## The drill-down (the proof)

Clicking a crimson cell opens a two-column panel:

```
  the sabotage                          what the suite said
  ──────────────────────────────        ──────────────────────────────
  -  return abs(min(raw, FEE_CAP))      Ran 9 tests in 0.003s
  +  return (min(raw, FEE_CAP))         OK
  billing/fees.py:42

  A negative adjustment is now charged as a debit.
  No test passes a negative input, so the sign never mattered.

  pins today's behaviour ▸ test_late_fee_against_abs_strip (6 cases)
                           green on original · red on broken copy
```

The left column is the fault; the right column is the deception. Showing them side by side is
the argument — the tool does not ask to be believed, it shows the broken line and the green log
in the same frame.

## Motion

Exactly two transitions, both ≤ 140 ms: the detail panel expanding from the selected cell, and
the row filter fading non-matching rows. Nothing else animates; a verification tool that bounces
undermines itself. `prefers-reduced-motion` disables both.

## Responsive behaviour

- ≥ 1024 px: three-column shell (repos rail, matrix, detail).
- 640–1023 px: repos become a horizontal chip strip, matrix full width, detail below.
- < 640 px: single column, matrix scrolls sideways with a sticky first column so row labels stay
  attached to their cells, trust card stacks its numbers into two rows.

## What was deliberately not built

- No charts of "kill rate over time" — there is one run, and a trend line would imply history
  the tool does not have.
- No animated counter for the trust score. The number is the claim; dressing it up as a slot
  machine makes it feel less measured.
- No dark-mode-only aesthetic. The report is read in code review, which happens in daylight.
