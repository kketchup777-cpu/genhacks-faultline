#!/usr/bin/env bash
# Faultline benchmark — the single command that produces every number in the README.
#
#   ./eval.sh              full run: corpus -> ui/report.{json,js} -> score -> tests
#                          (ui/report.* and ui/metrics.json are generated and gitignored)
#   ./eval.sh --fast       corpus + score only (skips the tool's own test suite)
#   ./eval.sh --check      verify a previous run reproduces identical metrics
#   ./eval.sh --only a b   analyse named fixtures; skip full-corpus sample/doc/metric gates
#
# A subset run reports subset metrics; only the full corpus can verify the published numbers.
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
      if [ $# -eq 0 ] || [ "${1#--}" != "$1" ]; then
        echo "eval.sh: --only needs at least one fixture name" >&2
        exit 2
      fi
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
AUDIT="$WORK_ROOT/precision.json"
if ! "$PYTHON" scripts/verify_findings.py ui/report.json --write "$AUDIT"; then
  # The auditor returns nonzero for zero confirmations. A hardened-only selection can
  # legitimately contain no proven escapes to audit. Never excuse a failed confirmation.
  [ ${#ONLY[@]} -gt 0 ] && "$PYTHON" - "$AUDIT" <<'PY' || fail "precision audit"
import json, pathlib, sys
audit = json.loads(pathlib.Path(sys.argv[1]).read_text())
report = json.loads(pathlib.Path("ui/report.json").read_text())
sys.exit(not (audit["auditable"] == 0 and report["summary"]["real_escapes"] == 0))
PY
  echo "precision: n/a (no proven escapes in this selection)"
fi
cp "$AUDIT" ui/precision.json || fail "saving the precision audit"

step "5. benchmark score vs ground truth"
"$PYTHON" scripts/score.py --report ui/report.json --write ui/metrics.json "${ONLY[@]+"${ONLY[@]}"}" || fail "scoring"

step "6. fold the benchmark metrics into the report the UI reads"
"$PYTHON" scripts/merge_metrics.py ui/report.json ui/metrics.json || fail "merging metrics"

if [ ${#ONLY[@]} -eq 0 ]; then
  step "7. compare the committed UI sample to the full run (read-only)"
  "$PYTHON" scripts/check_sample_report.py || fail "bundled sample vs the build"

  step "7b. doc numbers must match the tool"
  TESTS=$("$PYTHON" -c 'import unittest; print(unittest.TestLoader().discover("tests", top_level_dir=".").countTestCases())')
  "$PYTHON" scripts/check_doc_numbers.py "--tests=$TESTS" || fail "doc numbers"

  step "9. metric gates"
  "$PYTHON" scripts/gate.py ui/metrics.json || fail "quality gates"
else
  step "7–9. full-corpus sample, doc numbers and quality gates skipped (--only)"
fi

if [ ${#ONLY[@]} -gt 0 ]; then
  step "10. tool tests (skipped: doc contract tests require full-corpus outputs)"
elif [ "$MODE" = "fast" ]; then
  step "10. tool tests (skipped: --fast)"
else
  step "10. Faultline's own test suite"
  "$PYTHON" -m unittest discover -s tests -t . -q || fail "faultline's own tests"
fi

step "11. deterministic re-check"
if [ "$MODE" = "check" ]; then
  cp ui/metrics.json "$WORK_ROOT/first.json"
  "$PYTHON" -m faultline bench benchmarks/corpus --out "$WORK_ROOT/second" --jobs "$JOBS" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"} >/dev/null \
    || fail "second bench run"
  "$PYTHON" scripts/score.py --report "$WORK_ROOT/second/report.json" --json "${ONLY[@]+"${ONLY[@]}"}" > "$WORK_ROOT/second.json" \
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
for label, key in (("escape precision", "escape_precision"), ("escape recall", "escape_recall"),
                   ("claim precision", "claim_drift_precision"), ("claim recall", "claim_drift_recall"),
                   ("verdict accuracy", "verdict_accuracy")):
    value = metrics[key]
    print(f"{label:17s}: {value:.3f}" if value is not None else f"{label:17s}: n/a")
print(f"runtime          : {metrics['runtime_seconds']:.2f}s")
print("")
print("report -> ui/report.json, ui/report.js, ui/metrics.json")
PY
