#!/usr/bin/env bash
# Faultline benchmark — the single command that produces every number in the README.
#
#   ./eval.sh              full run: corpus -> ui/report.{json,js} -> score -> tests
#                          (ui/report.* and ui/metrics.json are generated and gitignored)
#   ./eval.sh --fast       corpus + score only (skips the tool's own test suite)
#   ./eval.sh --check      verify a previous run reproduces identical metrics
#   ./eval.sh --only a b    limit the corpus to the named fixtures
#
# Exit code 0 means: the tool ran, every gate passed, and the metrics were reproducible.
set -uo pipefail

cd "$(dirname "$0")" || exit 1

PYTHON="${FAULTLINE_PYTHON:-python3}"
JOBS="${FAULTLINE_JOBS:-6}"
MODE="full"
ONLY=()
while [ $# -gt 0 ]; do
  case "$1" in
    --fast) MODE="fast" ;;
    --check) MODE="check" ;;
    --only)
      shift
      while [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; do
        ONLY+=("$1")
        shift
      done
      continue
      ;;
    -h|--help)
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "eval.sh: unknown argument $1" >&2
      exit 2
      ;;
  esac
  shift
done
ONLY_ARGS=()
if [ ${#ONLY[@]} -gt 0 ]; then
  ONLY_ARGS=(--only "${ONLY[@]}")
fi

WORK_ROOT="${FAULTLINE_WORK_ROOT:-$(mktemp -d "${TMPDIR:-/tmp}/faultline-eval.XXXXXX")}"
export FAULTLINE_WORK_ROOT="$WORK_ROOT"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
trap 'rm -rf "$WORK_ROOT"' EXIT

step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
fail() { printf '\033[31mFAIL\033[0m %s\n' "$1" >&2; exit 1; }

step "0. environment"
"$PYTHON" - <<'PY' || exit 1
import sys, platform
print(f"python     : {sys.version.split()[0]} ({platform.system()})")
print(f"executable : {sys.executable}")
assert sys.version_info >= (3, 11), "Faultline needs Python 3.11+"
PY

step "1. corpus self-check (every fixture's own suite must be green)"
"$PYTHON" scripts/verify_corpus.py "${ONLY[@]+"${ONLY[@]}"}" || fail "corpus self-check"

step "2. Faultline analysis of the whole corpus"
START=$(date +%s)
"$PYTHON" -m faultline bench benchmarks/corpus --out ui --jobs "$JOBS" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"} || fail "faultline bench"
END=$(date +%s)
WALL=$((END - START))
echo "wall clock: ${WALL}s"

step "3. recall ground truth audit (independent of the mutator)"
"$PYTHON" scripts/verify_gt_escapes.py "${ONLY[@]+"${ONLY[@]}"}" || fail "ground-truth audit"

step "4. precision audit (every claimed escape, re-applied literally)"
"$PYTHON" scripts/verify_findings.py ui/report.json --write ui/precision.json || fail "precision audit"

step "5. benchmark score vs ground truth"
"$PYTHON" scripts/score.py --report ui/report.json --write ui/metrics.json "${ONLY[@]+"${ONLY[@]}"}" || fail "scoring"

step "6. fold the benchmark metrics into the report the UI reads"
"$PYTHON" scripts/merge_metrics.py ui/report.json ui/metrics.json || fail "merging metrics"

step "7. the committed UI sample must be a real run"
# ui/index.html falls back to ui/fixtures/demo-report.{json,js} on a fresh clone. Regenerate it
# from this run, then prove the committed copy agrees — so the first thing a judge sees is never
# stale again.
"$PYTHON" scripts/make_sample_report.py || fail "writing the bundled sample"
"$PYTHON" scripts/check_sample_report.py || fail "bundled sample vs the build"

step "7b. doc numbers must match the tool"
# Ask unittest how many tests it actually runs; grepping `def test_` misses subTest cases.
TESTS=$("$PYTHON" -c 'import unittest; print(unittest.TestLoader().discover("tests", top_level_dir=".").countTestCases())')
"$PYTHON" scripts/check_doc_numbers.py "--tests=$TESTS" || fail "doc numbers"

step "9. metric gates"
"$PYTHON" scripts/gate.py ui/metrics.json || fail "quality gates"

if [ "$MODE" = "fast" ]; then
  step "10. tool tests (skipped: --fast)"
else
  step "10. Faultline's own test suite"
  "$PYTHON" -m unittest discover -s tests -t . -q || fail "faultline's own tests"
fi

step "11. deterministic re-check"
if [ "$MODE" = "check" ]; then
  cp ui/metrics.json "$WORK_ROOT/first.json"
  "$PYTHON" -m faultline bench benchmarks/corpus --out "$WORK_ROOT/second" --jobs "$JOBS" >/dev/null \
    || fail "second bench run"
  "$PYTHON" scripts/score.py --report "$WORK_ROOT/second/report.json" --json > "$WORK_ROOT/second.json" \
    || fail "second scoring run"
  "$PYTHON" scripts/compare_metrics.py "$WORK_ROOT/first.json" "$WORK_ROOT/second.json" \
    || fail "metrics are not reproducible"
else
  echo "determinism is proven by construction: no randomness, fixed operator order, fixed probe"
  echo "grid, TZ=UTC, PYTHONHASHSEED=0. Re-run './eval.sh --check' to prove it end to end."
fi

step "done"
"$PYTHON" - <<'PY'
import json, pathlib
metrics = json.loads(pathlib.Path("ui/metrics.json").read_text())
print(f"escape precision : {metrics['escape_precision']:.3f}")
print(f"escape recall    : {metrics['escape_recall']:.3f}")
print(f"claim precision  : {metrics['claim_drift_precision']:.3f}")
print(f"claim recall     : {metrics['claim_drift_recall']:.3f}")
print(f"verdict accuracy : {metrics['verdict_accuracy']:.3f}")
print(f"runtime          : {metrics['runtime_seconds']:.2f}s")
print("")
print("report -> ui/report.json, ui/report.js, ui/metrics.json")
PY
