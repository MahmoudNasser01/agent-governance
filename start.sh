#!/usr/bin/env bash
# Run the API and the dashboard on this machine.
#
#   bash start.sh                 start (first run installs dependencies and creates the database)
#   DEMO=1 bash start.sh          start and (re)create the made-up demo activity
#   bash start.sh stop            stop a running start.sh from another terminal
#   bash start.sh restart         restart it: picks up code changes, runs migrations, loads content/
#   bash start.sh restart-demo    restart it and recreate the demo activity
#   bash start.sh status          is it running?
#
# Other settings: ADMIN_EMAIL=you@x.io  ORG_NAME=Acme  API_PORT=8001  WEB_PORT=3001
# Ctrl+C in the terminal that runs it also stops everything.
set -euo pipefail
cd "$(dirname "$0")"

API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
CONTROL=".control"   # requests to a running start.sh arrive as a file in here

say() { printf '\n== %s\n' "$1"; }
fail() { printf '\nstart.sh: %s\n' "$1" >&2; exit 1; }

case "${1:-}" in
  "") ;;
  stop|restart|restart-demo)
    [ -f "$CONTROL/heartbeat" ] || fail "start.sh does not seem to be running here."
    echo "$1" > "$CONTROL/request"
    echo "Asked the running start.sh to $1."
    exit 0 ;;
  status)
    if [ -f "$CONTROL/heartbeat" ]; then cat "$CONTROL/status"; else echo "not running"; fi
    exit 0 ;;
  *) fail "Unknown command '$1'. Use: stop, restart, restart-demo or status." ;;
esac

PY=""
for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
[ -n "$PY" ] || fail "Python 3 is not installed."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || fail "Python 3.9 or newer is needed; found $("$PY" --version)."
command -v node >/dev/null 2>&1 || fail "Node.js is not installed. Install version 20 or newer from https://nodejs.org"
[ "$(node -p 'Number(process.versions.node.split(".")[0])')" -ge 20 ] || fail "Node.js 20 or newer is needed; found $(node --version)."

port_free() { "$PY" -c 'import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) else 1)' "$1"; }
port_free "$API_PORT" || fail "Port $API_PORT is in use. If start.sh is already running, use: bash start.sh restart. Otherwise: API_PORT=8001 bash start.sh"
port_free "$WEB_PORT" || fail "Port $WEB_PORT is in use. Try: WEB_PORT=3001 bash start.sh"

# Install what is missing, bring the database up to date, load content/. $1 = 1 to recreate demo data.
prepare() {
  if [ ! -x .venv/bin/python ]; then
    say "Creating a Python environment in .venv"
    "$PY" -m venv .venv
  fi
  if [ ! -f .venv/.deps-installed ] || [ server/requirements-base.txt -nt .venv/.deps-installed ]; then
    say "Installing API dependencies"
    .venv/bin/python -m pip install --quiet --disable-pip-version-check -r server/requirements-base.txt
    touch .venv/.deps-installed
  fi

  say "Preparing the database"
  .venv/bin/python server/manage.py migrate --verbosity 0
  if [ "$(.venv/bin/python server/manage.py shell -c 'from core.models import Developer; print(Developer.objects.count())' 2>/dev/null | tail -1)" = "0" ]; then
    EMAIL="${ADMIN_EMAIL:-$(git config user.email 2>/dev/null || true)}"
    EMAIL="${EMAIL:-admin@example.com}"
    .venv/bin/python server/manage.py bootstrap --org "${ORG_NAME:-My organisation}" --admin-email "$EMAIL" | tee .first-invite.txt
    chmod 600 .first-invite.txt
    echo "The invite token above is also saved in .first-invite.txt (valid 7 days)."
  fi
  # Refreshes starter rule groups, and adds skills and connectors from content/.
  .venv/bin/python server/manage.py load_content --quiet
  if [ "$1" = "1" ]; then
    .venv/bin/python server/manage.py seed_demo
  fi

  if [ ! -f dashboard/node_modules/.deps-installed ] || [ dashboard/package.json -nt dashboard/node_modules/.deps-installed ]; then
    say "Installing dashboard dependencies"
    (cd dashboard && npm install --no-audit --no-fund)
    touch dashboard/node_modules/.deps-installed
  fi
}

PIDS=""
start_servers() {
  say "Starting the API on http://127.0.0.1:$API_PORT"
  .venv/bin/python server/manage.py runserver "127.0.0.1:$API_PORT" --noreload >api.log 2>&1 &
  PIDS="$!"
  say "Starting the dashboard on http://127.0.0.1:$WEB_PORT"
  (cd dashboard && API_URL="http://127.0.0.1:$API_PORT" exec node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p "$WEB_PORT") >dashboard.log 2>&1 &
  PIDS="$PIDS $!"

  local ready=0
  for _ in $(seq 1 60); do
    if ! port_free "$API_PORT" && ! port_free "$WEB_PORT"; then ready=1; break; fi
    sleep 1
  done
  [ "$ready" = "1" ] || fail "The servers did not start. Look at api.log and dashboard.log in this folder."
  echo "running since $(date '+%Y-%m-%d %H:%M:%S'), dashboard http://127.0.0.1:$WEB_PORT, API http://127.0.0.1:$API_PORT" > "$CONTROL/status"
  date +%s > "$CONTROL/heartbeat"
}

stop_servers() {
  for pid in $PIDS; do kill "$pid" 2>/dev/null || true; done
  for pid in $PIDS; do wait "$pid" 2>/dev/null || true; done
  PIDS=""
  for _ in $(seq 1 20); do
    if port_free "$API_PORT" && port_free "$WEB_PORT"; then return 0; fi
    sleep 0.5
  done
}

finish() {
  trap - EXIT INT TERM
  stop_servers
  rm -f "$CONTROL/heartbeat" "$CONTROL/request"
  echo "stopped at $(date '+%Y-%m-%d %H:%M:%S')" > "$CONTROL/status"
  printf '\nStopped.\n'
}

mkdir -p "$CONTROL"
rm -f "$CONTROL/request"
prepare "${DEMO:-0}"
trap finish EXIT
trap 'exit 0' INT TERM
start_servers

cat <<MESSAGE

Running.
  Dashboard  http://127.0.0.1:$WEB_PORT
  API        http://127.0.0.1:$API_PORT
  Logs       api.log, dashboard.log

Connect this machine's Claude Code (in another terminal, from this folder):
  python3 client/agov init
  python3 client/agov login --server http://127.0.0.1:$API_PORT --email <the admin email>

From another terminal: bash start.sh stop | restart | restart-demo
Press Ctrl+C here to stop.
MESSAGE
if [ "$(uname)" = "Darwin" ] && [ "${NO_OPEN:-0}" != "1" ]; then open "http://127.0.0.1:$WEB_PORT" || true; fi

ticks=0
while true; do
  if [ -f "$CONTROL/request" ]; then
    request="$(head -c 40 "$CONTROL/request" | tr -d '[:space:]')"
    rm -f "$CONTROL/request"
    case "$request" in
      stop)
        say "Stop requested"
        exit 0 ;;
      restart|restart-demo)
        say "Restart requested"
        trap - EXIT INT TERM
        stop_servers
        rm -f "$CONTROL/heartbeat"
        # Run this file afresh, so a changed start.sh takes effect as well.
        if [ "$request" = "restart-demo" ]; then export DEMO=1; else export DEMO=0; fi
        export API_PORT WEB_PORT NO_OPEN=1
        exec bash "$0" ;;
      *) echo "Ignored unknown request: $request" ;;
    esac
  fi
  for pid in $PIDS; do
    kill -0 "$pid" 2>/dev/null || fail "A server stopped on its own. Look at api.log and dashboard.log."
  done
  ticks=$((ticks + 1))
  if [ $((ticks % 5)) -eq 0 ]; then date +%s > "$CONTROL/heartbeat"; fi
  sleep 1
done
