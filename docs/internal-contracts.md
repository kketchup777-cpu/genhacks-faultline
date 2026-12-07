# Faultline internal contracts (v0.1)

Everything here is a build contract. Do not change a public signature without telling
the integrator (the parent agent), because other modules are written against it in parallel.

Read `docs/report-schema.md` first. Report JSON is the only product of the tool that
leaves the process; module APIs below are internal but frozen.

## Vocabulary

```python
# faultline/mutator.py (owner: mutator worker)
FAULT_CLASSES = (
    "sign_flip",
    "threshold_flatten",
    "mock_bypass",
    "early_return",
    "boundary_off_by_one",
    "doc_metric_drift",   # reserved for README/doc claims, never produced by the mutator
)
```

`fault_class` answers "which AI-failure signature does this cell demonstrate?", the
`operator` answers "what exactly did we change?". If a mutant's enclosing function is
patched by the repo's own tests, the mutant is filed under `mock_bypass` (that is why the
suite cannot see it) while `operator` stays truthful.

## `faultline/mutator.py`

```python
@dataclass(frozen=True)
class Mutant:
    id: str            # "<repo_id>::<relpath>::<function>::<operator>::<n>"
    repo_id: str
    relpath: str       # posix path relative to repo root, e.g. "billing/fees.py"
    operator: str      # e.g. "abs_strip"
    fault_class: str   # FAULT_CLASSES entry (never "doc_metric_drift")
    function: str      # enclosing def name, "<module>" for module level
    line: int          # 1-based line in the ORIGINAL file
    source: str        # complete mutated file text
    diff: str          # unified diff, original -> mutated, <= 10 lines, no headers
    description: str   # one plain-English sentence, no jargon
    mock_shadowed: bool

def generate_mutants(repo_id: str, repo_root: Path, *,
                     source_globs: tuple[str, ...] = ("**/*.py",),
                     exclude_dirs: tuple[str, ...] = ("tests", "test", "venv", ".venv",
                                                      "__pycache__", "build", "dist", "_work"),
                     max_per_function: int = 3,
                     max_total: int = 40) -> list[Mutant]

def list_operators() -> list[dict]   # {"id","fault_class","label","description"}
def detect_mock_shadowing(repo_root: Path) -> set[str]  # {"billing.fees.late_fee", ...}
```

Operators (17, deterministic order, no randomness). Commutative rewrites (`a + b` -> `b + a`) are
deliberately absent: they only produce equivalent mutants and waste probe budget:

| operator | fault_class | change |
|---|---|---|
| `negate_return` | sign_flip | `return <numeric expr>` -> `return -(<expr>)` |
| `abs_strip` | sign_flip | `abs(x)` -> `(x)` |
| `sub_operand_swap` | sign_flip | `a - b` -> `b - a`; also `/`, `//`, `%` (order-sensitive); never `+`/`*` |
| `comparison_flip` | sign_flip | `<`->`>`, `<=`->`>=`, `>`->`<`, `>=`->`<=` |
| `boundary_plus_one` | boundary_off_by_one | int literal in a comparison -> `n + 1` |
| `boundary_minus_one` | boundary_off_by_one | int literal in a comparison -> `n - 1` |
| `range_boundary` | boundary_off_by_one | `range(a, b)` -> `range(a, b + 1)` |
| `default_arg_change` | boundary_off_by_one | numeric default `=N` -> `=N + 1` |
| `threshold_zero` | threshold_flatten | numeric literal or `UPPER_CASE` constant on a comparison -> `0` |
| `clamp_drop` | threshold_flatten | `min(a, b)`/`max(a, b)` -> first argument |
| `boolean_flip` | threshold_flatten | `True`<->`False`, `and`<->`or` |
| `guard_bypass` | early_return | `if <test>:` with a return/raise/continue/break body -> `if True:` |
| `return_none` | early_return | `return <expr>` -> `return None` |
| `continue_break_swap` | early_return | `break` <-> `continue` |
| `exception_swallow` | early_return | except-handler body (raise/log) -> `pass` |
| `raise_to_pass` | early_return | a bare `raise <Exc>(...)` guard -> `pass` |
| `constant_rescale` | threshold_flatten | module-level `NAME = <number>` -> a doubled value |

Rules: never mutate a file under `exclude_dirs`; never emit a mutant whose source equals the
original; skip module-level `if __name__` blocks; keep mutations syntactically valid
(`ast.parse` re-check); `max_per_function` keeps the matrix readable.

## `faultline/runner.py`

```python
@dataclass
class SuiteResult:
    command: list[str]
    runner: str            # "unittest" | "pytest"
    exit_code: int
    tests_run: int
    failed: int
    passed: int
    duration: float
    output: str            # combined stdout+stderr (<= 20k chars)
    output_tail: str       # last 20 lines
    timed_out: bool

@dataclass
class MutantResult:
    mutant: Mutant
    status: str            # "killed" | "survived" | "invalid" | "timeout"
    exit_code: int | None
    failed_tests: list[str]
    output_tail: str
    duration: float
    reason: str            # short human note

def prepare_sandbox(repo_root: Path, work_root: Path) -> Path        # copytree, ignore __pycache__
def materialize(command: list[str]) -> list[str]                     # "{python}" or a bare "python" -> sys.executable
def run_suite(root: Path, command: list[str], *, timeout: float = 90) -> SuiteResult
def compile_check(source: str) -> str | None                         # error text or None
def run_mutants(repo_root: Path, mutants, command: list[str], *,
                work_root: Path | None = None, jobs: int = 8,
                timeout: float = 60) -> list[MutantResult]
def parse_test_ids(output: str, runner: str) -> list[str]
```

Isolation requirements: every mutant runs in its own throw-away copy of the repo, never in
the corpus directory, with `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<copy>`, a wall-clock
timeout, and no network assumption. `SIGKILL` on timeout. Copies are deleted afterwards.
Kill rule: suite exit code != 0 => killed; a mutant that fails to compile is `invalid`
and excluded from kill-rate denominators. A mutant that makes the suite hang is `timeout`
and reported separately (counted as survived-for-safety in the report, `status="survived"`,
with `reason` noting the timeout — integrator handles this mapping).

## `faultline/oracle.py`

```python
@dataclass
class Evidence:
    status: str        # "real" | "equivalent" | "unproven"
    probes: int
    divergences: list[dict]   # {"args": list, "expected": str, "actual": str, "kind": "number"|"text"|"bool"|"none"|"error"}
    reason: str

def probes_for_function(repo_root: Path, relpath: str, function: str,
                        max_probes: int = 24) -> list[list]
def evaluate(repo_root: Path, mutant, probe_cache: dict) -> Evidence
```

Probes are deterministic: literal call arguments harvested from the repo's own tests first,
then a name/annotation-driven grid (never `random`). Compare original vs mutant return
reprs (float tolerance 1e-9). Identical on every probe with >= 6 probes => `equivalent`.
Different on >= 1 probe => `real`. Cannot call (no probes, import error, both raise) =>
`unproven` (never counted as a proven bug).

## `faultline/claim_drift.py`

```python
@dataclass
class Claim:
    claim_id: str
    kind: str      # numeric_cap | percent | threshold_direction | cli_flag | doctest_example | raise_guarantee | retry_count
    status: str    # verified | drift | unverifiable
    text: str      # the sentence from README/docstring, trimmed
    claimed: str
    actual: str
    evidence: str  # "billing/fees.py:7 — FEE_CAP = 25.00"
    why: str       # plain English

def analyze_claims(repo_id: str, repo_root: Path) -> list[Claim]
```

Extraction sources: `README.md` (headings, sentences, fenced blocks) and public docstrings.
Detection must be honest: if a claim cannot be tied to code or execution, status is
`unverifiable` — never guess `verified`. `percent` claims must be recomputed from code
constants or an executed doctest, otherwise unverifiable.

## `faultline/countertest.py`

```python
@dataclass
class CounterTest:
    verified: bool
    cases: int
    test_name: str
    snippet: str          # runnable unittest-style test source
    reason: str           # why rejected when verified is False
    passes_on_original: bool
    fails_on_mutant: bool

def synthesize(repo_root: Path, mutant, evidence, command: list[str], *,
               work_root: Path | None = None) -> CounterTest
```

A counter-test is only `verified=True` when it has actually been executed twice: green
against the pristine repo and red against the mutant, failing this specific test. No LLM,
no invention: assertions come from the original behaviour observed by the oracle.
Rejected candidates are reported with the reason, never silently dropped.

## `faultline/engine.py` + `faultline/report.py`

```python
# engine
@dataclass
class RepoSpec:
    id: str; title: str; kind: str; one_liner: str; story: str
    test_command: list[str]; path: Path; meta: dict   # meta = raw faultline.json

def discover_repos(corpus_root: Path) -> list[RepoSpec]
def analyze_repo(spec: RepoSpec, *, jobs: int = 8, countertests: bool = True) -> dict
def analyze_corpus(corpus_root: Path, *, only: tuple[str, ...] = (), jobs: int = 8) -> dict

# report
def build_report(repo_sections: list[dict], *, metrics: dict | None = None) -> dict
def write_report(report: dict, out_dir: Path) -> tuple[Path, Path]   # report.json, report.js
def trust_score(section: dict) -> dict   # {"trust_score","grade","verdict",...}
```

Trust score (documented in README, must be reproducible by hand):

```
base = 100
- 70 * real_escapes / max(1, killed + survived)      # silent-regression exposure
- 10 * mock_shadowed / max(1, mutants_considered)    # suite never touches the real path
- 12 * claim_drift / max(1, claims_total)            # documentation promises vs code
- 5  if the suite itself is red before mutation       # nothing to trust
clamp 0..100, round to int
verdict: >=85 HARDENED, >=55 MOSTLY TESTED, else FALSE GREEN
grade: A+ >=95, A >=90, B >=80, C >=70, D >=60, F <60
```

## Benchmark scoring contract (`scripts/score.py`, `./eval.sh`)

Ground truth is matched per repo:

```
match(predicted, gt) := same file
                        and (gt.function == "*" or gt.function == predicted.function)
                        and (gt.operator == "*" or gt.operator == predicted.operator)
```

- `escape_precision = |predicted survivors that match a gt escape| / |predicted survivors|`
  (predicted survivors = `real_escapes` from the report; equivalent survivors are excluded,
  an equivalent mutant is not a bug)
- `escape_recall = |gt escapes matched by a predicted survivor| / |gt escapes|`
- `repo_verdict_precision/recall` over `FALSE GREEN` vs `HARDENED` only
- `claim_drift_precision/recall` over claims whose `status == "drift"`
- `candidate_kill_rate` from a deliberately dumb comparison explained in the README
  (mutate all survivors' operators everywhere / count) so the report shows a lift.

## Corpus contract (`benchmarks/corpus/<slug>/`)

```
benchmarks/corpus/<slug>/
  faultline.json        # metadata + ground truth, schema below
  README.md             # the AI-written PR description (claims live here)
  <pkg>/__init__.py
  <pkg>/<module>.py     # the code under test (importable from repo root)
  tests/test_<module>.py
```

`faultline.json`:

```json
{
  "id": "billing-fees",
  "title": "Invoice late fees",
  "kind": "weak",
  "one_liner": "AI PR #214 — 'clamp overdue fees with abs()'",
  "story": "Two sentences: what the PR claimed, what it really did.",
  "domain": "billing",
  "test_command": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"],
  "expected_verdict": "FALSE GREEN",
  "gt_escapes": [
    {"file": "billing/fees.py", "function": "late_fee", "operator": "abs_strip",
     "note": "abs() erases the direction of the charge"}
  ],
  "gt_claims": [{"match": "$250", "status": "drift"}]
}
```

Ground truth is a human judgement written before running the tool: `gt_escapes` lists the
mutants that *should* survive the repo's own suite (behaviour-changing, not covered), and
`gt_claims` lists README claims that *should* come back `drift`/`verified`. The benchmark
scores Faultline against these labels, so they must be honest — do not label a mutation
that the suite obviously catches, and do not omit the signature bug of the fixture.

Constraints: stdlib only, no network, tests complete in < 1s per repo, Python 3.11+.
Weak repos must contain a *plausible* AI-written test suite (abs()-tolerant assertions,
`mock.patch` of the function under test, `assertTrue(result is not None)`, swallowed
exceptions, tests asserting the mock was called instead of the output). Hardened repos must
have boundary tests, no mocks of the core path, and README claims that match the code.
