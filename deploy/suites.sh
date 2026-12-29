#!/bin/bash
# All three suites of the checkout this file is in, at the same time: exit 0 only if every test of
# every file passed.
#
#   bash deploy/suites.sh
#
# WHY (2026-12-28): one after another they took two minutes here, before every deploy and every
# commit that reaches far. One process a test file, a few at once, is the same tests in 45 s. A
# file that does not import is a failure like any other.
#
# JOBS is how many at once (6). The engine's own python is /usr/bin/python3 on a Mac, which is what
# enforces the 3.9 rule, and the worker's anywhere else.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORKER_PY="$ROOT/worker/.venv/bin/python"
if [ "$(uname)" = "Darwin" ]; then ENGINE_PY=/usr/bin/python3; else ENGINE_PY="$WORKER_PY"; fi
LOGS="$(mktemp -d "${TMPDIR:-/tmp}/expurgate-suites.XXXXXX")"
trap 'rm -rf "$LOGS"' EXIT

# One line a test file: its folder, the python that runs it, its module.
files() {
  local f
  for f in "$ROOT"/engine/test_*.py; do echo "$ROOT/engine|$ENGINE_PY|$(basename "$f" .py)"; done
  echo "$ROOT/engine/dashboard|$ENGINE_PY|test_server"
  for f in "$ROOT"/worker/lib/test_*.py; do echo "$ROOT/worker/lib|$WORKER_PY|$(basename "$f" .py)"; done
}
one() {
  IFS='|' read -r dir py mod <<<"$1"
  log="$LOGS/$(echo "${dir#"$ROOT"/}" | tr / -).$mod"
  # By discovery, not by name: a file for another machine (Apple's Vision, on the Ally) says so as
  # it is imported, which discovery skips and a run by name dies of (the deploy of 2026-12-29).
  cd "$dir" && "$py" -m unittest discover -p "$mod.py" >"$log.log" 2>&1 || echo "$mod" >"$log.failed"
}
export -f one; export ROOT LOGS
files >"$LOGS/files"
tr '\n' '\0' <"$LOGS/files" | xargs -0 -n 1 -P "${JOBS:-6}" bash -c 'one "$1"' _

# Every file must have been STARTED: the first version of this script could start none of the engine's
# (xargs refused the line) and still said "all pass" of the two tests that ran.
want="$(wc -l <"$LOGS/files" | tr -d ' ')"; got="$(ls "$LOGS"/*.log 2>/dev/null | wc -l | tr -d ' ')"
[ "$want" = "$got" ] || { echo "suites: only $got of $want test files were started"; exit 1; }

ran="$(cat "$LOGS"/*.log | awk '/^Ran [0-9]+ test/ {n += $2} END {print n + 0}')"
if ls "$LOGS"/*.failed >/dev/null 2>&1; then
  for f in "$LOGS"/*.failed; do
    echo "-- FAILS: $(cat "$f")"
    # The failures themselves, not the log's tail: some files print pages after their last line.
    grep -E -A14 '^(FAIL|ERROR):' "${f%.failed}.log" | head -60 || true
    grep -qE '^(FAIL|ERROR):' "${f%.failed}.log" || tail -5 "${f%.failed}.log"
  done
  echo "suites: $ran tests ran, $(ls "$LOGS"/*.failed | wc -l | tr -d ' ') file(s) FAIL"
  exit 1
fi
echo "suites: $ran tests in $want files, all pass"
