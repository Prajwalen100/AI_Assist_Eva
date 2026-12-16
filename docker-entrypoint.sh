#!/bin/bash
# Runs the API and the web server together in the combined image.
#
# A container with two processes needs one rule to be safe: if either dies,
# the container must die too. Otherwise Render sees a healthy instance that
# serves a UI with no API behind it, or an API nobody can reach. `wait -n`
# returns as soon as the FIRST child exits, which is what makes that
# possible -- hence bash rather than dash.
set -euo pipefail

PORT="${PORT:-10000}"
API_INTERNAL_PORT="${API_INTERNAL_PORT:-8000}"

shutdown() {
  trap - TERM INT
  # Negative PID signals the whole process group, so neither child is left
  # orphaned when Render drains the instance for a deploy.
  kill -TERM -$$ 2>/dev/null || true
  wait || true
}
trap shutdown TERM INT

# Bound to loopback on purpose: the API is reached only through the Next
# proxy, so binding 0.0.0.0 would publish a second, uncontrolled entrance.
uvicorn app.main:app \
  --host 127.0.0.1 \
  --port "$API_INTERNAL_PORT" \
  --app-dir /app/backend &
api_pid=$!

# Must be exported BEFORE the server starts: Next reads both at launch.
# HOSTNAME=0.0.0.0 is what lets it accept traffic from outside the container.
export PORT
export HOSTNAME=0.0.0.0

node /app/web/server.js &
web_pid=$!

wait -n
status=$?

if ! kill -0 "$api_pid" 2>/dev/null; then
  echo "entrypoint: the API process exited (status $status); stopping the container" >&2
else
  echo "entrypoint: the web process exited (status $status); stopping the container" >&2
fi

shutdown
exit "$status"
