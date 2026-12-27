#!/bin/bash
# Draw the review player for real, off screen, and fail if it aborts or never becomes ready.
# Run by build.sh on every build; also runnable on its own: bash macapp/smoke.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIN_MACOS="${MIN_MACOS:-14.0}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/expurgate-smoke.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

FFMPEG="$(command -v ffmpeg || true)"
[ -n "$FFMPEG" ] || FFMPEG=/opt/homebrew/bin/ffmpeg
[ -x "$FFMPEG" ] || { echo "player smoke SKIPPED: no ffmpeg to make a test clip"; exit 0; }
# The shape of a review proxy: 480p H.264 with stereo AAC, faststart.
"$FFMPEG" -v error -y -f lavfi -i "testsrc=size=854x480:rate=24000/1001:duration=3" \
  -f lavfi -i "sine=frequency=440:duration=3" \
  -c:v h264_videotoolbox -b:v 600k -pix_fmt yuv420p -c:a aac -ac 2 -movflags +faststart \
  "$WORK/clip.mp4"

SOURCES=()
for f in "$ROOT"/macapp/*.swift; do
  [ "$(basename "$f")" = "main.swift" ] || SOURCES+=("$f")
done
swiftc "${SOURCES[@]}" "$ROOT/macapp/smoke/main.swift" \
  -target "arm64-apple-macosx$MIN_MACOS" \
  -o "$WORK/smoke" -framework AppKit -framework SwiftUI 2>"$WORK/build.log" \
  || { cat "$WORK/build.log"; echo "player smoke FAILED: the harness did not compile"; exit 1; }

set +e
"$WORK/smoke" "$WORK/clip.mp4"
code=$?
set -e
if [ $code -ne 0 ]; then
  echo "player smoke FAILED (exit $code): the review player cannot be drawn"
  exit 1
fi
