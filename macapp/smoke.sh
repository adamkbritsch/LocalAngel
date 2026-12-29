#!/bin/bash
# Draw the film's page for real, off screen, in each state a film goes through, and fail if it
# aborts, draws nothing, or the engine's JSON no longer decodes.
# Run by build.sh on every build; also runnable on its own: bash macapp/smoke.sh [folder for PNGs]
# With the engine's real answers after the folder it draws those too (smoke/main.swift):
#   bash macapp/smoke.sh <folder> <state.json> [<plan.json> ...]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIN_MACOS="${MIN_MACOS:-14.0}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/expurgate-smoke.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# Every source the app is built from except its entry point: a file added to macapp/ is drawn
# here even before it is added to build.sh's list.
# A COPY, taken first (2026-12-28): several chats work in this tree, and one that pulls rewrites
# every changed file for a moment. swiftc then stops with "modified during the build".
cp -R "$ROOT/macapp" "$WORK/src"
SOURCES=()
for f in "$WORK"/src/*.swift; do
  [ "$(basename "$f")" = "main.swift" ] || SOURCES+=("$f")
done
swiftc "${SOURCES[@]}" "$WORK"/src/smoke/*.swift \
  -target "arm64-apple-macosx$MIN_MACOS" \
  -o "$WORK/smoke" -framework AppKit -framework SwiftUI -framework WebKit 2>"$WORK/build.log" \
  || { cat "$WORK/build.log"; echo "page smoke FAILED: the harness did not compile"; exit 1; }

set +e
if [ $# -gt 0 ]; then "$WORK/smoke" "$@"; else "$WORK/smoke"; fi
code=$?
set -e
if [ $code -ne 0 ]; then
  echo "page smoke FAILED (exit $code): the film's page cannot be drawn"
  exit 1
fi
