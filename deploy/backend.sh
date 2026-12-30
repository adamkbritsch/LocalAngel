#!/bin/bash
# Put the engine and worker code that is PUSHED on the machine the engine runs on.
#
# WHY THIS EXISTS (decided 2026-12-27: the whole backend is on the Ally, and what is looked at is a page it
# serves). So an edit reaches a film only by getting to the backend, and for a day that was six commands typed
# by hand in the right order. Twice that day the backend ran code five commits behind the repo without
# anything saying so.
#
#   bash deploy/backend.sh            suites here, send, suites there, swap it in, restart
#   bash deploy/backend.sh --check    everything that happens here, then stop: nothing is sent
#   bash deploy/backend.sh --status   say what the backend is doing and which commit it runs
#
# The backend's ssh name comes from EXPURGATE_BACKEND (user@host), in the environment or in .env
# (which is never committed): no machine's address belongs in the repo.
#
# WHAT GOES IS A CLEAN COPY OF origin/vidangel-plan, never this folder (2026-12-28). Several chats
# edit this one tree, so it nearly always holds somebody's half-made edit: refusing to deploy over
# one meant never deploying, and sending the folder would send it. The copy is made in a folder that
# stands in for the home folder, because the engine finds its worker at ~/discretion/worker: with
# the real home, the suites of the copy would have tested the worker of this tree. This script too is
# the pushed one, run from that copy, so an edit to it cannot change a deploy half way.
#
# IT IS TRIED BESIDE WHAT RUNS THERE, AND SWAPPED IN LAST (same day). It used to be sent straight into
# the folder films are made from and tested there for minutes, with the engine up: a Start pressed
# meanwhile ran a film on untried code, and the restart then killed that film.
#
# What it will not do:
#   - deploy while a film is running there, asked before anything is sent and again before the swap;
#   - leave the backend on code its own suites fail, or on code its engine does not start with;
#   - touch the worker's venv, the models' weights or anything under ~/.expurgate.
#
# It sends engine/, worker/lib/, docs/ and config.example.json: the code, and the two things its
# suites read from beside it; and worker/requirements.txt, which says what the venv there must hold.
set -euo pipefail
BRANCH=vidangel-plan
MODE="${1:-}"
case "$MODE" in ""|--check|--status) ;; *) echo "usage: backend.sh [--check | --status]   (nothing was done)" >&2; exit 2;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$ROOT/.env" ] && . "$ROOT/.env"
HOST="${EXPURGATE_BACKEND:?set EXPURGATE_BACKEND=user@host (the machine the engine runs on), here or in .env}"
SSH=(ssh -o ConnectTimeout=15 "$HOST")

# What the engine there says it is doing, asked on its own loopback (trusted, no token needed): running,
# idle, down (nothing listens there) or silent (something does and gives no answer, or the machine itself
# gives none). Silent may be a film the engine is too busy with to answer, so it stops a deploy.
backend_state() {
  "${SSH[@]}" 'python3 - 2>/dev/null' <<'PY' || echo "silent"
import json, urllib.request
try:
    s = json.load(urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=10))
except Exception as e:
    print("down" if isinstance(getattr(e, "reason", e), ConnectionRefusedError) else "silent")
else:
    a = s.get("automation") or {}
    print("running" if a.get("running") else "idle")
PY
}

# Nothing is changed there while a film may be running. $1: what was left as it was.
refuse_a_busy_one() {
  case "$STATE" in
    running) echo "refusing: a film is running on $HOST. $1 Deploy when it has finished."; exit 1;;
    silent) echo "refusing: the engine on $HOST does not answer, so it may be making a film. $1"
            echo "If it hangs, stop it there (systemctl --user stop expurgate.service) and deploy again."; exit 1;;
  esac
}

if [ -z "${EXPURGATE_COPY_OF:-}" ]; then
  # ---- in the shared tree: find out what is pushed, copy it out, run the copy's own script ----
  git -C "$ROOT" fetch -q origin "$BRANCH" || { echo "GitHub could not be asked what is pushed: nothing was done"; exit 1; }
  COMMIT="$(git -C "$ROOT" rev-parse --short "origin/$BRANCH")"
  AHEAD="$(git -C "$ROOT" rev-list --count "origin/$BRANCH..HEAD")"
  EDITS="$(git -C "$ROOT" status --porcelain -- engine worker/lib docs deploy config.example.json | wc -l | tr -d ' ')"
  LEFT=""
  [ "$AHEAD" = 0 ] || LEFT="$AHEAD commit(s) that are not pushed"
  [ "$EDITS" = 0 ] || LEFT="${LEFT:+$LEFT and }$EDITS file(s) with unfinished edits"

  if [ "$MODE" = "--status" ]; then
    echo "backend: $HOST is $(backend_state)"
    echo "it runs: $("${SSH[@]}" 'cat discretion/DEPLOYED 2>/dev/null || echo "an undated copy (deployed by hand)"')"
    echo "pushed:  $COMMIT${LEFT:+   (here besides: $LEFT)}"
    exit 0
  fi

  COPY="$(mktemp -d "${TMPDIR:-/tmp}/expurgate-deploy.XXXXXX")"
  trap 'rm -rf "$COPY"' EXIT          # links in it are removed, never what they lead to
  mkdir "$COPY/discretion"
  git -C "$ROOT" archive "$COMMIT" | tar -x -C "$COPY/discretion"
  # What a machine holds and git does not. .expurgate: the suites check THIS machine's setup.
  link() { if [ -e "$1" ]; then ln -s "$1" "$2"; fi; }
  link "$HOME/.expurgate" "$COPY/.expurgate"
  link "$HOME/expurgate-scratch" "$COPY/expurgate-scratch"
  link "$ROOT/engine-site" "$COPY/discretion/engine-site"
  link "$ROOT/worker/.venv" "$COPY/discretion/worker/.venv"
  link "$ROOT/worker/models" "$COPY/discretion/worker/models"
  # Every file of a pinned model, whatever it is called: a voice is also a .bin, an .onnx and a
  # list of words (2026-12-28; only *.safetensors were linked, and its test found a third of it).
  for pin in "$COPY"/discretion/worker/*/MODEL.json; do
    [ -e "$pin" ] || continue
    d="$(dirname "$pin")"
    for w in "$ROOT/worker/$(basename "$d")"/*; do
      if [ -f "$w" ] && [ ! -e "$d/$(basename "$w")" ]; then link "$w" "$d/$(basename "$w")"; fi
    done
  done
  echo "== $COMMIT, as pushed${LEFT:+   (not in it: $LEFT)}"
  # A new home hides python's per-user packages (numpy): it is told where they are.
  PYTHONUSERBASE="${PYTHONUSERBASE:-$(/usr/bin/python3 -m site --user-base)}" \
    HOME="$COPY" EXPURGATE_BACKEND="$HOST" EXPURGATE_COPY_OF="$COMMIT" EXPURGATE_REAL_HOME="$HOME" \
    bash "$COPY/discretion/deploy/backend.sh" ${MODE:+"$MODE"}
  exit 0
fi

# ---- in the copy ----
COMMIT="$EXPURGATE_COPY_OF"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

echo "== suites here"
bash "$ROOT/deploy/suites.sh" || { echo "a suite fails here: not deploying"; exit 1; }

# ssh and rsync from here on, as the person who owns the keys.
export HOME="$EXPURGATE_REAL_HOME"
STATE="$(backend_state)"
refuse_a_busy_one "Nothing was sent."
if [ "$MODE" = "--check" ]; then
  echo "checked: $COMMIT passes here and $HOST is $STATE. Nothing was sent."
  exit 0
fi

# discretion-next stands in for the home folder there, as the copy does here.
NEXT=discretion-next
trap '"${SSH[@]}" "rm -rf $NEXT" || true' EXIT
echo "== backend is $STATE; sending $COMMIT beside what it runs"
"${SSH[@]}" "set -e; rm -rf $NEXT; mkdir -p $NEXT/discretion/worker
  ln -s \"\$HOME/discretion/worker/.venv\" $NEXT/discretion/worker/.venv
  for d in discretion/worker/*/; do d=\$(basename \"\$d\"); [ \"\$d\" = lib ] || ln -s \"\$HOME/discretion/worker/\$d\" $NEXT/discretion/worker/\$d; done
  for d in .expurgate .linuxbrew .local expurgate-scratch; do [ -e \"\$HOME/\$d\" ] && ln -s \"\$HOME/\$d\" $NEXT/\$d; done
  true"
# By content (-c): every file of the copy carries its commit's time, and a change of the same length
# made in the same second would have been taken for the file already there.
rsync -ac --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
  "$ROOT/engine" "$ROOT/docs" "$ROOT/config.example.json" "$HOST:$NEXT/discretion/"
rsync -ac --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
  "$ROOT/worker/lib" "$HOST:$NEXT/discretion/worker/"
# The unit too: a test starts the engine the way it says.
rsync -ac "$ROOT/deploy/suites.sh" "$ROOT/deploy/expurgate.service" "$HOST:$NEXT/discretion/deploy/"
[ ! -f "$ROOT/worker/requirements.txt" ] || rsync -ac "$ROOT/worker/requirements.txt" "$HOST:$NEXT/discretion/worker/"
# A model the backend has never had: what git holds of it (its pin and small files), never what is
# linked into the copy, its weights. One that is there keeps the pin its weights were fetched by.
PINNED="$(cd "$ROOT/worker" && for p in */MODEL.json; do [ ! -e "$p" ] || dirname "$p"; done | tr '\n' ' ')"
NEW="$("${SSH[@]}" "for m in $PINNED; do [ -d discretion/worker/\$m ] || echo \$m; done" | tr '\n' ' ')"
for m in $NEW; do
  rsync -ac --no-links "$ROOT/worker/$m" "$HOST:$NEXT/discretion/worker/"
done

# A chat with the local AI there comes first: the two share one memory, and the AI was stopped for lack
# of it while a deploy's suites ran (2026-12-28). So they wait for one to be over, they END when one
# begins, and then they begin again (2026-12-29: they hold up to 4.9 GB, and a chat opened meanwhile was
# refused). The file is the one engine/card.py reads. `set -m` gives the suites a process group of their
# own, which is ended whole.
# Off the graphics card: a test that runs a real model there would take it from the local AI session, or
# the film, that has it. Gently: somebody may be playing on that machine.
SESSION="${EXPURGATE_SESSION_PROCS:-/sys/fs/cgroup/user.slice/user-\$(id -u).slice/user@\$(id -u).service/app.slice/llama-server.service/cgroup.procs}"
code=0
"${SSH[@]}" "set -m; n=0
  talked() { [ -n \"\$(cat \"$SESSION\" 2>/dev/null)\" ]; }
  while :; do
    talked && echo '== waiting: the local AI there is in use'
    while talked; do
      [ \$n -ge ${EXPURGATE_SESSION_WAIT:-1800} ] && exit 75
      sleep 1; n=\$((n + 1)); done
    echo '== suites there'
    (export CUDA_VISIBLE_DEVICES= HOME=\"\$HOME/$NEXT\" JOBS=4; exec nice -n 15 bash \"\$HOME/discretion/deploy/suites.sh\") &
    s=\$!
    while kill -0 \$s 2>/dev/null; do
      if talked; then
        echo '== somebody talks to the local AI there: the suites end, and begin again after it'
        kill -TERM -- -\$s 2>/dev/null; sleep 1; kill -KILL -- -\$s 2>/dev/null; wait \$s 2>/dev/null
        continue 2
      fi
      sleep 1; done
    wait \$s; exit \$?
  done" || code=$?
if [ "$code" = 75 ]; then
  echo "the local AI on $HOST is still in use. What it runs was not touched: deploy again later."
  exit 1
elif [ "$code" != 0 ]; then
  echo "a suite FAILS on $HOST. What it runs was not touched."
  exit 1
fi

STATE="$(backend_state)"
refuse_a_busy_one "What it runs was not touched."

# Exactly: with --delete, so a file that is gone from the code goes there too.
PUT_IN='put_in() {
  rsync -ac --delete --exclude __pycache__ "$1/engine/" discretion/engine/ &&
  rsync -ac --delete --exclude __pycache__ "$1/worker/lib/" discretion/worker/lib/ &&
  rsync -ac --delete "$1/docs/" discretion/docs/ &&
  cp -p "$1/config.example.json" discretion/config.example.json &&
  { [ ! -f "$1/worker/requirements.txt" ] || cp -p "$1/worker/requirements.txt" discretion/worker/; }
}'
UNIT=.config/systemd/user/expurgate.service
rsync -ac "$ROOT/deploy/expurgate.service" "$HOST:$NEXT/expurgate.service"

# Saved WHOLE before anything is replaced, as a step of its own (2026-12-29): the disk there full half
# way through the copy ended in "putting back" the half there was, over the engine that ran.
echo "== saving what it runs now, putting $COMMIT in its place, restarting the engine"
if ! "${SSH[@]}" "set -e; was=discretion-backups/was-$STAMP
  mkdir -p \$was/worker
  cp -Rp discretion/engine discretion/docs discretion/config.example.json \$was/
  cp -Rp discretion/worker/lib \$was/worker/
  [ ! -f discretion/worker/requirements.txt ] || cp -p discretion/worker/requirements.txt \$was/worker/
  [ ! -f discretion/DEPLOYED ] || cp -p discretion/DEPLOYED \$was/DEPLOYED
  tar czf discretion-backups/deploy-$STAMP.tgz -C \$was engine worker/lib docs config.example.json"
then
  "${SSH[@]}" "rm -rf discretion-backups/was-$STAMP discretion-backups/deploy-$STAMP.tgz" || true
  echo "what $HOST runs could not be saved (is its disk full?). It was not touched: nothing was deployed."
  exit 1
fi
if ! "${SSH[@]}" "set -e; $PUT_IN
  mkdir -p .config/systemd/user
  if ! cmp -s $NEXT/expurgate.service $UNIT; then
    echo '== the service file differs: replacing it'
    [ ! -f $UNIT ] || cp -p $UNIT discretion-backups/was-$STAMP/expurgate.service
    [ ! -f $UNIT ] || cp -p $UNIT discretion-backups/expurgate.service-$STAMP
    cp $NEXT/expurgate.service $UNIT
    systemctl --user daemon-reload
  fi
  put_in $NEXT/discretion
  for m in $NEW; do rsync -ac $NEXT/discretion/worker/\$m discretion/worker/; done
  echo '$COMMIT deployed $STAMP' > discretion/DEPLOYED
  systemctl --user restart expurgate.service"
then STATE=down
else
  for _ in $(seq 1 "${EXPURGATE_DEPLOY_WAIT:-30}"); do
    STATE="$(backend_state)"
    case "$STATE" in idle|running) break;; esac
    sleep 1
  done
fi
if [ "$STATE" = "down" ] || [ "$STATE" = "silent" ]; then
  echo "the engine did not come back on $HOST with $COMMIT. Its last words:"
  "${SSH[@]}" "journalctl --user -u expurgate.service -n 15 --no-pager 2>/dev/null" || true
  echo "== putting back what it ran before"
  if ! "${SSH[@]}" "set -e; $PUT_IN
    was=discretion-backups/was-$STAMP
    put_in \$was
    [ ! -f \$was/DEPLOYED ] || cp -p \$was/DEPLOYED discretion/DEPLOYED
    if [ -f \$was/expurgate.service ]; then cp -p \$was/expurgate.service $UNIT; systemctl --user daemon-reload; fi
    rm -rf \$was
    systemctl --user restart expurgate.service"
  then
    echo "THE OLD CODE COULD NOT BE PUT BACK on $HOST. It is there, whole: discretion-backups/was-$STAMP"
    exit 1
  fi
  echo "the backend is on its old code, restarted."
  exit 1
fi
"${SSH[@]}" "rm -rf discretion-backups/was-$STAMP"
echo "deployed: $COMMIT on $HOST (engine is $STATE)"

# The describing model is fetched once per machine and never sent (8.9 GB). When the pin in this
# checkout is not the one the backend holds, its summaries come from another model than the repo
# names, and only this line would say so. The same for every other pinned model (the fill's
# separator, the voice): what needs it does without, and Setup says so.
for m in $NEW; do
  echo "note: the model in worker/$m is new on $HOST and its weights are not there. Run"
  echo "      worker/lib/fetch_$m.py on it, once. Until then a film is made without it."
done
for m in $PINNED; do
  HERE_PIN="$(shasum -a 256 "$ROOT/worker/$m/MODEL.json" 2>/dev/null | cut -d' ' -f1 || true)"
  THERE_PIN="$("${SSH[@]}" "sha256sum discretion/worker/$m/MODEL.json 2>/dev/null | cut -d' ' -f1" || true)"
  if [ -n "$HERE_PIN" ] && [ "$HERE_PIN" != "$THERE_PIN" ]; then
    echo "note: the model pinned in worker/$m here is not the one on $HOST. Copy that folder's"
    echo "      small files there and run worker/lib/fetch_$m.py on it."
  fi
done
