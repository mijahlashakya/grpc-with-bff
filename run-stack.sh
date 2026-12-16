#!/usr/bin/env bash
# Run the full stack locally without Docker. Same topology as docker-compose.yml.
#
#   browser -> BFF -> self-hosted WAAP -> server(origin)
#
# All ports come from .env (or the environment), so they never clash with your
# other hosts. Override any of them inline, e.g.:
#   WEB_PORT=9000 WAAP_GRPC_PORT=60051 ./run-stack.sh up
#
# Usage:  ./run-stack.sh up | down
set -euo pipefail
cd "$(dirname "$0")"
export APP_ROOT="$PWD"
PY="$PWD/.venv/bin/python"

# Load .env if present (without clobbering values already in the environment).
if [ -f .env ]; then
  while IFS='=' read -r k v; do
    case "$k" in ''|\#*) continue;; esac
    if [ -z "${!k:-}" ]; then export "$k=$v"; fi
  done < .env
fi

# Defaults (used if not in .env or the environment).
WEB_PORT="${WEB_PORT:-8000}"
WAAP_GRPC_PORT="${WAAP_GRPC_PORT:-50051}"
WAAP_VIEWER_PORT="${WAAP_VIEWER_PORT:-8090}"
SERVER_GRPC_PORT="${SERVER_GRPC_PORT:-50052}"
WAAP_MODE="${WAAP_MODE:-observe}"

down() {
  pkill -f 'services/server/server.py'   2>/dev/null || true
  pkill -f 'services/waap/inspector.py'  2>/dev/null || true
  pkill -f 'services/client/bff.py'      2>/dev/null || true
  echo "stack stopped."
}

case "${1:-up}" in
  down) down; exit 0;;
  up) ;;
  *) echo "usage: ./run-stack.sh [up|down]"; exit 1;;
esac

down
trap down EXIT INT TERM

echo "[stack] server (origin) gRPC :$SERVER_GRPC_PORT"
SERVER_PORT="$SERVER_GRPC_PORT" $PY services/server/server.py &
sleep 1

echo "[stack] WAAP  gRPC :$WAAP_GRPC_PORT -> server :$SERVER_GRPC_PORT   viewer :$WAAP_VIEWER_PORT   mode=$WAAP_MODE"
WAAP_LISTEN="$WAAP_GRPC_PORT" SERVER_HOST_UP=127.0.0.1 SERVER_PORT_UP="$SERVER_GRPC_PORT" \
  WAAP_VIEWER="$WAAP_VIEWER_PORT" WAAP_MODE="$WAAP_MODE" \
  $PY services/waap/inspector.py &
sleep 1

echo "[stack] client/BFF  web :$WEB_PORT -> WAAP :$WAAP_GRPC_PORT"
BFF_PORT="$WEB_PORT" GRPC_TARGET="127.0.0.1:$WAAP_GRPC_PORT" \
  WEB_DOMAIN="${WEB_DOMAIN:-web.example.com}" \
  $PY services/client/bff.py &
sleep 1

cat <<MSG

================================================================
  stack up.
    web app          http://127.0.0.1:$WEB_PORT/
    WAAP viewer      http://127.0.0.1:$WAAP_VIEWER_PORT/
    (server/origin   127.0.0.1:$SERVER_GRPC_PORT, via WAAP :$WAAP_GRPC_PORT)
  Ctrl-C to stop.
================================================================
MSG
wait
