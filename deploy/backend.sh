#!/bin/bash
# Put this checkout's engine and worker code on the machine the engine runs on.
#
# WHY THIS EXISTS (user-dictated 2026-12-27: "the entire backend should be on the ally, only a thin
# front should be on the mac"). The app no longer carries an engine, so an engine edit reaches a film
# only by getting to the backend, and for a day that was six commands typed by hand in the right
# order. Twice that day the backend ran code five commits behind the repo without anything saying so.
#
#   bash deploy/backend.sh            suites here, then deploy, suites there, restart
#   bash deploy/backend.sh --status   say what the backend is doing and which commit it runs
#
# The backend's ssh name comes from EXPURGATE_BACKEND (user@host), in the environment or in .env
# (which is never committed): no machine's address belongs in the repo.
#
# What it will not do:
#   - deploy while a film is running there (the worker is run by path, so a half-synced folder is
#     what the next step of that film would run);
#   - leave the backend on code its own suites fail: the copy made just before is put back;
#   - touch the worker's venv, the model's weights or anything under ~/.expurgate.
#
# It sends engine/, worker/lib/, docs/ and config.example.json: the code, and the two things its
# suites read from beside it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$ROOT/.env" ] && . "$ROOT/.env"
HOST="${EXPURGATE_BACKEND:?set EXPURGATE_BACKEND=user@host (the machine the engine runs on), here or in .env}"
SSH=(ssh -o ConnectTimeout=15 "$HOST")
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
COMMIT="$(git -C "$ROOT" rev-parse --short HEAD)"
dirty() { git -C "$ROOT" status --porcelain -- engine worker/lib docs deploy config.example.json | head -1; }
DIRTY="$(dirty)"

# What the engine there says it is doing, asked on its own loopback (trusted, no token needed).
backend_state() {
  "${SSH[@]}" 'python3 - 2>/dev/null' <<'PY' || echo "down"
import json, urllib.request
try:
    s = json.load(urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=10))
except Exception:
    print("down")
else:
    a = s.get("automation") or {}
    print("running" if a.get("running") else "idle")
PY
}

if [ "${1:-}" = "--status" ]; then
  echo "backend: $HOST is $(backend_state)"
  echo "it runs: $("${SSH[@]}" 'cat discretion/DEPLOYED 2>/dev/null || echo "an undated copy (deployed by hand)"')"
  echo "this checkout: $COMMIT${DIRTY:+ plus uncommitted changes}"
  exit 0
fi

if [ -n "$DIRTY" ]; then
  echo "refusing: what goes to the backend (engine/, worker/lib/, docs/, config.example.json) has"
  echo "uncommitted changes (or deploy/ does). What runs films must be a commit."
  exit 1
fi

echo "== suites here"
( cd "$ROOT/engine" && /usr/bin/python3 -m unittest discover -p 'test_*.py' >/dev/null 2>&1 ) \
  || { echo "engine suite fails here: not deploying"; exit 1; }
( cd "$ROOT/engine/dashboard" && /usr/bin/python3 -m unittest test_server >/dev/null 2>&1 ) \
  || { echo "dashboard suite fails here: not deploying"; exit 1; }
( cd "$ROOT/worker/lib" && ../.venv/bin/python -m unittest discover -p 'test_*.py' >/dev/null 2>&1 ) \
  || { echo "worker suite fails here: not deploying"; exit 1; }

# Asked again: the suites take minutes, and an edit made meanwhile would have been sent under the
# name of a commit it is not in.
if [ -n "$(dirty)" ] || [ "$(git -C "$ROOT" rev-parse --short HEAD)" != "$COMMIT" ]; then
  echo "refusing: the code changed while its suites ran. Commit, then run this again."
  exit 1
fi

STATE="$(backend_state)"
if [ "$STATE" = "running" ]; then
  echo "refusing: a film is running on $HOST. Deploy when it has finished."
  exit 1
fi
echo "== backend is $STATE; saving what it runs now"
"${SSH[@]}" "mkdir -p discretion-backups && tar czf discretion-backups/deploy-$STAMP.tgz -C discretion engine worker/lib docs config.example.json"

RS=(rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store')
echo "== sending $COMMIT"
"${RS[@]}" "$ROOT/engine/" "$HOST:discretion/engine/"
"${RS[@]}" "$ROOT/worker/lib/" "$HOST:discretion/worker/lib/"
# The suites read these beside engine/ (the briefing, every config key the engine reads): left
# behind, a new key here fails a test THERE and the deploy puts the old code back for nothing.
"${RS[@]}" "$ROOT/docs/" "$HOST:discretion/docs/"
rsync -a "$ROOT/config.example.json" "$HOST:discretion/config.example.json"

echo "== suites there"
# Off the graphics card: a test that runs a real model there would take it from the local AI
# session, or the film, that has it.
if ! "${SSH[@]}" 'set -e
    export CUDA_VISIBLE_DEVICES=
    rm -f /tmp/expurgate-deploy-engine.log /tmp/expurgate-deploy-dash.log /tmp/expurgate-deploy-worker.log
    cd ~/discretion/engine && ../worker/.venv/bin/python -m unittest discover -p "test_*.py" >/tmp/expurgate-deploy-engine.log 2>&1
    cd ~/discretion/engine/dashboard && ../../worker/.venv/bin/python -m unittest test_server >/tmp/expurgate-deploy-dash.log 2>&1
    cd ~/discretion/worker/lib && ../.venv/bin/python -m unittest discover -p "test_*.py" >/tmp/expurgate-deploy-worker.log 2>&1'
then
  echo "a suite FAILS on $HOST. Putting back what it ran before (deploy-$STAMP.tgz)."
  # The failures themselves, not the log's tail: the suites print pages after their last line.
  "${SSH[@]}" 'for f in engine dash worker; do
      l=/tmp/expurgate-deploy-$f.log; [ -f "$l" ] || continue
      echo "-- $f: $(grep -E "^Ran |^OK|^FAILED" "$l" | tr "\n" " ")"
      grep -E -A14 "^(FAIL|ERROR):" "$l" | head -80
    done' || true
  # Put back EXACTLY: unpack beside, then sync with --delete, so a file this deploy added goes too.
  "${SSH[@]}" "set -e; rm -rf discretion-backups/restore-$STAMP; mkdir -p discretion-backups/restore-$STAMP
    tar xzf discretion-backups/deploy-$STAMP.tgz -C discretion-backups/restore-$STAMP
    rsync -a --delete --exclude '__pycache__' discretion-backups/restore-$STAMP/engine/ discretion/engine/
    rsync -a --delete --exclude '__pycache__' discretion-backups/restore-$STAMP/worker/lib/ discretion/worker/lib/
    rsync -a --delete discretion-backups/restore-$STAMP/docs/ discretion/docs/
    cp -p discretion-backups/restore-$STAMP/config.example.json discretion/config.example.json
    rm -rf discretion-backups/restore-$STAMP"
  echo "the backend is on its old code and was not restarted."
  exit 1
fi

# The unit file too: until 2026-12-28 it existed on the backend alone.
UNIT=.config/systemd/user/expurgate.service
if ! "${SSH[@]}" "cat $UNIT 2>/dev/null" | cmp -s - "$ROOT/deploy/expurgate.service"; then
  echo "== the service file differs: replacing it"
  "${SSH[@]}" "mkdir -p discretion-backups .config/systemd/user; [ -f $UNIT ] && cp -p $UNIT discretion-backups/expurgate.service-$STAMP; true"
  rsync -a "$ROOT/deploy/expurgate.service" "$HOST:$UNIT"
  "${SSH[@]}" "systemctl --user daemon-reload"
fi

echo "== restarting the engine"
"${SSH[@]}" "echo '$COMMIT deployed $STAMP' > discretion/DEPLOYED && systemctl --user restart expurgate.service"
for _ in $(seq 1 30); do
  [ "$(backend_state)" != "down" ] && break
  sleep 1
done
STATE="$(backend_state)"
if [ "$STATE" = "down" ]; then
  echo "the engine did not come back on $HOST. Its log: journalctl --user -u expurgate.service -n 40"
  exit 1
fi
echo "deployed: $COMMIT on $HOST (engine is $STATE)"

# The describing model is fetched once per machine and never sent (8.9 GB). When the pin in this
# checkout is not the one the backend holds, its summaries come from another model than the repo
# names, and only this line would say so.
HERE_PIN="$(shasum -a 256 "$ROOT/worker/describer/MODEL.json" 2>/dev/null | cut -d' ' -f1)"
THERE_PIN="$("${SSH[@]}" 'sha256sum discretion/worker/describer/MODEL.json 2>/dev/null | cut -d" " -f1' || true)"
if [ -n "$HERE_PIN" ] && [ "$HERE_PIN" != "$THERE_PIN" ]; then
  echo "note: the describing model pinned here is not the one on $HOST. Copy worker/describer's"
  echo "      small files there and run worker/lib/fetch_describer.py on it."
fi
# The same for the model the fill separates voices with (worker/separator, 84 MB, never sent).
# Without it there a muted word is plain silence and Setup says so; this says it at deploy.
HERE_PIN="$(shasum -a 256 "$ROOT/worker/separator/MODEL.json" 2>/dev/null | cut -d' ' -f1)"
THERE_PIN="$("${SSH[@]}" 'sha256sum discretion/worker/separator/MODEL.json 2>/dev/null | cut -d" " -f1' || true)"
if [ -n "$HERE_PIN" ] && [ "$HERE_PIN" != "$THERE_PIN" ]; then
  echo "note: the separation model pinned here is not the one on $HOST. Copy worker/separator's"
  echo "      small files there and run worker/lib/fetch_separator.py on it."
fi
