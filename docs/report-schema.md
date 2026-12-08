# Faultline report (`faultline/report@1`)

For a complete example, see the [committed benchmark run](../ui/fixtures/demo-report.json). `./eval.sh` writes the current run to `ui/report.json` and wraps the same object as `window.FAULTLINE_REPORT` in `ui/report.js`. Both generated files are gitignored. The bundled JSON and JS fallbacks are checked against a fresh corpus run.

| Field | Meaning |
|---|---|
| `schema`, `generated_at`, `generator` | Format version, UTC timestamp and generating tool/interpreter. |
| `summary` | Corpus totals. `trust_score` describes the weakest fixture; `batch_score` is computed over the pooled results. |
| `fault_classes` | Ordered matrix columns: `sign_flip`, `threshold_flatten`, `early_return`, `boundary_off_by_one`, `doc_metric_drift`. |
| `repos` | One section per repository. The UI shows one selected section at a time. |
| `metrics` | Benchmark results added by evaluation: audited escape precision, labelled escape recall, claim precision and recall, verdict accuracy and runtime. Not required for a single-repository scan. |

## Repository sections

- `suite` records the original command, exit code, tests run and output. Read it before interpreting mutation results.
- `counts` distinguishes injected, killed, surviving and invalid mutants. `failures` contains the individual edits, including ones that tests caught. `mock_shadowed` describes the test's use of a mock, not a mutation class.
- For a surviving edit, `proof` distinguishes `real`, `equivalent` **on the sampled grid**, and `unproven`. A green mutant run alone does not establish a regression. Use `state` and `state_label` for matrix cells. `diff`, `proof_reason`, `divergences` and the test log supply the evidence; a `countertest` shown as verified ran on both versions.
- For a README claim, `text`, `claimed`, `actual` and `evidence` support its `status`: `verified`, `drift` or `unverifiable`. These are documentation checks, not tests that killed or missed a mutant.
- `repair.projected_kill_rate` is a projection using verified counter-tests. It is not the original suite's measured kill rate.
- A scoped scan adds `diff_scope`. It describes the new-side lines eligible for mutation, not a claim that unchanged dependencies have been tested.

The UI prints status text in addition to colour. Cells can hold more than one edit: open a cell to see individual results, with proven escapes first. Missing optional fields must not be displayed as successful checks.
