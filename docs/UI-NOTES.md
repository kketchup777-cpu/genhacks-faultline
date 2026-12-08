# Faultline report UI — notes

> Development notes for the static report. The internal build contracts and the mock-judging
> review that shaped this UI are working material and are kept outside the submitted repository;
> the report schema (`docs/report-schema.md`) is the public contract the UI is written against.

Static, single page, no build step, no dependencies, no network calls.
`ui/index.html` + `ui/styles.css` + `ui/app.js`, opened from disk or served over http.

## Files

| file | role |
|---|---|
| `ui/index.html` | page shell: static section skeletons, no data |
| `ui/styles.css` | hand-written design system, `prefers-color-scheme`, `prefers-reduced-motion`, `prefers-contrast` |
| `ui/app.js` | data loading, rendering, filter, drill-down, keyboard handling |

**Committed** (in git, so a fresh clone works before anything is built):

| file | role |
|---|---|
| `ui/fixtures/demo-report.json` | A full `faultline/report@1` benchmark run, including its measured timings and sample provenance. `scripts/check_sample_report.py` compares it to the new run without writing either fixture. |
| `ui/fixtures/demo-report.js` | the same object as `window.FAULTLINE_REPORT = {...}`, so the sample works from `file://` where `fetch` is blocked |
| `ui/fixtures/check_fixture.py` | asserts every JSON path the UI dereferences exists and is well-typed |

**Generated** (gitignored, written by `./eval.sh`, never committed):

| file | role |
|---|---|
| `ui/report.json`, `ui/report.js` | the current report; `report.js` is what `index.html` loads over http and from `file://` |
| `ui/metrics.json`, `ui/precision.json` | benchmark metrics and the per-finding precision audit |

The distinction matters: a committed `report.json` would change on every run and make the tree
dirty after `./eval.sh`, but a committed *sample* must exist or the first thing a judge sees is an
empty page. Step 7 compares the whole report, allowing only the generation timestamp, measured
runtime and duration fields, and elapsed seconds in `Ran N tests in …s` unittest log lines to
vary. The test counts, tracebacks, assertions and other log text still have to match. The JS
assignment must contain the exact sample JSON, including its original timings and provenance.
`--only` produces a partial report. It skips the sample, full-corpus gates and tool test suite
(which checks the full-corpus docs). `--check --only …` repeats the same selection.

## Report loading

Order (first hit wins):

1. `window.FAULTLINE_REPORT`, if something already defined it.
2. `<script src="report.js">` — the generated report; this is the path that works from `file://`.
3. `fetch("report.json")` — skipped automatically on `file:` where fetch is blocked.
4. `fetch("fixtures/demo-report.json")`.
5. `<script src="fixtures/demo-report.js">` — the sample for `file://`.

If every source fails, `#empty` is shown with the `./eval.sh` instructions. A 404 in the
console for `report.js` / `report.json` is expected until `./eval.sh` has run once.

## What the UI reads from the report

The reader-side check resolves these documented paths against the sample. Optional fields and
fallbacks are described below. Missing values can render as `—` or hide a section.

```
report.fault_classes[].id                         report.fault_classes[].label
report.fault_classes[].short                      report.fault_classes[].description
report.generator.name                             report.generator.version
report.generator.python                           report.generated_at
report.schema                                     report.metrics
report.summary.trust_score                        report.summary.grade
report.summary.verdict                            report.summary.headline
report.summary.subline                            report.summary.killed
report.summary.survived                           report.summary.escape_count
report.summary.real_escapes                       report.summary.claims_total
report.summary.claims_drifted                     report.summary.runtime_seconds
report.summary.repos_scanned                      report.repos[].id
report.repos[].title                              report.repos[].kind
report.repos[].verdict                            report.repos[].trust_score
report.repos[].one_liner                          report.repos[].story
report.repos[].suite.command                      report.repos[].suite.exit_code
report.repos[].suite.tests_run                    report.repos[].suite.output_tail
report.repos[].counts.mutants                     report.repos[].counts.killed
report.repos[].counts.survived                    report.repos[].counts.invalid
report.repos[].repair.projected_kill_rate         report.repos[].failures[].mutant_id
report.repos[].failures[].operator                report.repos[].failures[].fault_class
report.repos[].failures[].function                report.repos[].failures[].file
report.repos[].failures[].line                    report.repos[].failures[].status
report.repos[].failures[].proof                   report.repos[].failures[].diff
report.repos[].failures[].reason                  report.repos[].failures[].detected_by
report.repos[].failures[].mock_shadowed           report.repos[].failures[].countertest.verified
report.repos[].failures[].countertest.cases       report.repos[].failures[].countertest.test_name
report.repos[].failures[].countertest.snippet     report.repos[].claims[].claim_id
report.repos[].claims[].kind                      report.repos[].claims[].status
report.repos[].claims[].text                      report.repos[].claims[].claimed
report.repos[].claims[].actual                    report.repos[].claims[].evidence
report.repos[].claims[].why                       report.metrics.escape_precision
report.metrics.escape_recall                      report.metrics.verdict_accuracy
report.metrics.audited_findings                   report.metrics.claim_drift_precision
report.metrics.claim_drift_recall                 report.metrics.runtime_seconds
```

Container nodes (`repos[].suite`, `.counts`, `.failures`, `.claims`, `.repair`,
`failures[].countertest`) are implied by their listed children. Every path here was checked
to exist in `ui/fixtures/demo-report.json` by `check_fixture.py`.

The mutant detail panel uses the run's `output_tail` and `exit_code` when available.
When a mutant has a counter-test, the panel can show its snippet and verification result;
otherwise there is no verified repair to show.

## Matrix semantics

The matrix has five columns: `sign_flip`, `threshold_flatten`, `early_return`,
`boundary_off_by_one` and `doc_metric_drift` (documentation drift). Function rows group
`repos[].failures` by file and function. When several mutants share a cell, a proven escape
outranks a needs-review survivor, then a harmless rewrite, then a caught mutant.

Each `repos[].claims` entry has its own row. In the documentation-drift column, the cell reads
**VERIFIED** when code agrees with the claim and **DRIFT** when it disagrees. An unverifiable
claim leaves the cell empty; claim rows are not mutant catches or escapes.

## Accessibility

- Matrix cells, repo rows, filter chips and metric tiles are real `<button>`s.
- Rows: `aria-pressed` on the selected repo, `aria-expanded` on the open cell,
  `aria-label` spelling out class + status + count, per-cell text that says "Escaped" or
  "Killed" so colour is never the only signal.
- `Escape` closes the detail panel and returns focus to the cell that opened it.
- The detail panel takes focus when it opens; it is a labelled `tabindex="-1"` region.
- The matrix scrolls horizontally inside its own box (`contain: paint` keeps the sticky
  headers from widening the page on a 390 px viewport), plus a one-line swipe hint that
  hides itself after the first scroll.
- Focus ring: `2px solid var(--focus)` with offset; the search field moves the ring to its
  wrapper so it is visible against the inset input.
- Contrast checked by hand for both schemes; the light `--ink-mute` is 4.6:1 on the darkest
  surface it is used on, status text is 5.6:1+ on its tinted background.

## Design decisions

- Warm neutral paper with one blue accent; crimson/green appear only for audit status.
- Score uses tabular numerals (`font-variant-numeric: tabular-nums`) at display size.
- Diffs and logs use a monospace stack with `+`/`-` lines coloured *and* prefixed.
- `check_fixture.py` recomputes the sample's trust scores and checks that its survivor count
  agrees with its per-mutant records.

## Regenerating the sample

If a full `./eval.sh` stops at step 7, review the differences against `ui/report.json` first.
For an intended change, refresh both files explicitly and re-run the checks:

```sh
python3 scripts/make_sample_report.py   # from the full, metrics-merged ui/report.json
python3 scripts/check_sample_report.py  # compare with the build; no writes
python3 ui/fixtures/check_fixture.py    # validate the reader contract and JS twin
```
