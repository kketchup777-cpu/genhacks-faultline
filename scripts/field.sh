#!/usr/bin/env bash
# Field runs on real public repositories (docs/REVIEW.md F8).
#
# Faultline's own benchmark is seven fixtures written for the occasion, so it says nothing
# about code the entrants did not write. This script clones a few small, well-tested public
# Python projects at pinned commits and runs the real tool on them.
#
# It is deliberately separate from ./eval.sh: it needs the network to clone, and a benchmark
# gate must not. Results (including failures) are recorded in BENCHMARK.md.
#
#   ./scripts/field.sh            # clone if needed, then measure
#   ./scripts/field.sh --clean    # remove the clones first
#
# Each entry: <name>|<git url>|<pinned sha>|<test command>|<PYTHONPATH dir>
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
PYTHON="${FAULTLINE_PYTHON:-python3}"
WORK="${FAULTLINE_FIELD_DIR:-${TMPDIR:-/tmp}/faultline-field}"
VENV_ROOT="$WORK/.venvs"
mkdir -p "$WORK" "$VENV_ROOT"

[ "${1:-}" = "--clean" ] && rm -rf "$WORK"

# Pinned SHAs make a field run reproducible; the commands are the projects' own.
REPOS=(
  "itsdangerous|https://github.com/pallets/itsdangerous|672971d66a2ef9f85151e53283113f33d642dabd|{python} -m pytest -q -p no:cacheprovider|src"
  "tenacity|https://github.com/jd/tenacity|72a0d432ffbd14ef7f5d8d41798a3c296db53cfd|{python} -m pytest -q -p no:cacheprovider|src"
  "requests-tests|https://github.com/psf/requests|76dfda3dbbe33933fa68700320ad889a3b97aa6a|{python} -m pytest -q -p no:cacheprovider tests/test_utils.py tests/test_structures.py|src"
)

# Dependencies each project's own suite needs. Installed into a throw-away venv, never into
# the system interpreter, and only when the project is cloned for the first time.
DEPS=(
  "itsdangerous|pytest freezegun"
  "tenacity|pytest tornado"
  "requests-tests|pytest urllib3 certifi idna charset_normalizer"
)

deps_for() {
  local name="$1"
  for entry in "${DEPS[@]}"; do
    if [ "${entry%%|*}" = "$name" ]; then
      echo "${entry#*|}"
    fi
  done
}

printf '%-16s %-42s %s\n' "repo" "commit" "result"
printf '%.0s-' {1..96}; echo

for entry in "${REPOS[@]}"; do
  IFS='|' read -r name url sha cmd pypath <<<"$entry"
  dir="$WORK/$name"
  venv="$VENV_ROOT/$name"

  if [ ! -d "$dir/.git" ]; then
    git clone -q "$url" "$dir" || { printf '%-16s %s\n' "$name" "CLONE FAILED"; continue; }
  fi
  (cd "$dir" && git fetch -q --depth 1 origin "$sha" 2>/dev/null; git checkout -q "$sha") \
    || { printf '%-16s %s\n' "$name" "CHECKOUT FAILED"; continue; }

  if [ ! -x "$venv/bin/python" ]; then
    "$PYTHON" -m venv "$venv" >/dev/null 2>&1 || { printf '%-16s %s\n' "$name" "VENV FAILED"; continue; }
    # shellcheck disable=SC2046
    "$venv/bin/pip" install -q $(deps_for "$name") >/dev/null 2>&1 \
      || { printf '%-16s %s\n' "$name" "DEP INSTALL FAILED"; continue; }
  fi

  test_cmd="${cmd//\{python\}/$venv/bin/python}"
  actual_sha="$(cd "$dir" && git rev-parse HEAD)"

  # The project's own suite must be green before Faultline can say anything about it.
  if ! (cd "$dir" && PYTHONPATH="$pypath" $test_cmd >"/tmp/field-$name-suite.log" 2>&1); then
    tail -3 "/tmp/field-$name-suite.log" | sed 's/^/    /'
    printf '%-16s %-42s %s\n' "$name" "${actual_sha:0:12}" "BASELINE RED — skipped honestly"
    continue
  fi

  out="$WORK/reports/$name"
  mkdir -p "$out"
  FAULTLINE_PYTHON="$venv/bin/python" PYTHONPATH=".:$PWD" \
    "$PYTHON" -m faultline scan "$dir" --id "$name" --test-cmd "$test_cmd" \
      --out "$out" --json >"$out/section.json" 2>"$out/error.log"

  if [ ! -s "$out/section.json" ]; then
    printf '%-16s %-42s %s\n' "$name" "${actual_sha:0:12}" "FAULTLINE ERROR — see $out/error.log"
    tail -2 "$out/error.log" | sed 's/^/    /'
    continue
  fi

  "$PYTHON" - "$out/section.json" "$name" "$actual_sha" <<'PY'
import json, sys
section = json.load(open(sys.argv[1]))
name, sha = sys.argv[2], sys.argv[3]
counts = section["counts"]
print(
    f"{name:<16} {sha[:12]:<42} "
    f"mutants {counts['mutants']:>3} · escaped {section['real_escapes']:>3} · "
    f"needs-review {section.get('needs_review', 0):>3} · trust {section['trust_score']:>3} "
    f"({section['verdict']}) · {section['runtime_seconds']:.0f}s"
)
PY
done

echo ""
echo "reports under $WORK/reports/<name>/report.json"
echo "record the output above in BENCHMARK.md, failures included"
