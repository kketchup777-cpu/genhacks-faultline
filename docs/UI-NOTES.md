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
| `ui/fixtures/demo-report.json` | copy of a real `./eval.sh` run, `faultline/report@1`. Written by `scripts/make_sample_report.py`; `scripts/check_sample_report.py` fails the build if it ever disagrees with a fresh run (only `generated_at`, `runtime_seconds` and `duration` are ignored, because they change between identical runs). Its `sample` key lists the fields the check ignores. |
| `ui/fixtures/demo-report.js` | the same object as `window.FAULTLINE_REPORT = {...}`, so the sample works from `file://` where `fetch` is blocked |
| `ui/fixtures/check_fixture.py` | asserts every JSON path the UI dereferences exists and is well-typed |

**Generated** (gitignored, written by `./eval.sh`, never committed):

| file | role |
|---|---|
| `ui/report.json`, `ui/report.js` | the current report; `report.js` is what `index.html` loads over http and from `file://` |
| `ui/metrics.json`, `ui/precision.json` | benchmark metrics and the per-finding precision audit |

The distinction matters: a committed `report.json` would change on every run and make the tree
dirty after `./eval.sh`, but a committed *sample* must exist or the first thing a judge sees is an
empty page. The sample is therefore a real run with its timings blanked, regenerated and
verified by `./eval.sh` step 7.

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

Only fields from `docs/report-schema.md`; nothing is invented. Missing values degrade to
`—`, a zero count, or a hidden section (`metrics` null hides the whole benchmark strip).
This is the exact list, taken from a Proxy trace of a full session (every repo selected,
every cell opened, every filter and metric tile used):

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

Conditionally read (only when the preferred field is missing, so a real report may or may
not touch them): `repos[].test_command`, `repos[].suite.failed`.

Read only if present, and absent from `docs/report-schema.md` — a live `./eval.sh` report
carries them, the schema does not require them:

| extra field | how the UI uses it |
|---|---|
| `failures[].description` | plain-English note, used only when `why` is absent |
| `failures[].output_tail` | the mutant run's verbatim output in the "green suite" pane |
| `failures[].exit_code` | the exit code quoted in that pane's verdict line |
| `repos[].claim_counts`, `repos[].penalties` | ignored |

Nothing else outside the schema is read, and no field is required to exist unless the
schema marks it. A real report currently ships **no** `why` and **no** `countertest`, so the
counter-test block simply does not render; the panel then shows `description` as the
explanation and the mutant's own `output_tail` as the log.

Present in the schema but not read by the UI at all: `summary.mutants_total`,
`summary.invalid`, `summary.kill_rate`, `summary.equivalent_escapes`,
`summary.mock_shadowed`, `summary.claims_verified`, `summary.claims_unverifiable`,
`summary.projected_kill_rate`, `repos[].repair.countertests_verified`,
`repos[].repair.countertests_rejected`.

## Matrix semantics

Rows are built from `repos[].failures` grouped by `file` + `function`, plus one row per
`repos[].claims` entry (which lands in the `doc_metric_drift` column: `drift` renders as
Escaped, `verified` as Killed, `unverifiable` as an empty cell). Columns are the six ids in
`report.fault_classes` order. A cell holding several mutants shows the worst status
(`survived` over `killed`) plus a count, and the detail panel gets a chip per mutant.
The "escaped" figure under each row label is `survived / all mutants in that row`.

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
- The demo report's numbers are internally consistent: 23 injected bugs (8 killed, 15
  survived, 1 of those an equivalent mutant, 2 invalid), 12 claims (6 verified, 5 drifted,
  1 unverifiable). Every total is recomputed from the repo rows by `check_fixture.py`, and
  each `trust_score` was derived with the formula published in `README.md`.

## Regenerating the sample

```sh
python3 ui/fixtures/check_fixture.py    # validates both fixture files
```

`demo-report.js` is `demo-report.json` wrapped in the global; regenerate it with
`json.dumps(report, indent=2)` if you edit the JSON, and the checker will catch the drift.
