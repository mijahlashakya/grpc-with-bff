#!/usr/bin/env bash
# Convenience launcher. Usage: ./run.sh <command>
set -euo pipefail
cd "$(dirname "$0")"
PY=./.venv/bin/python

# Pick the tap port if something is listening on it, else fall back to the
# server port. Fails loudly if neither is up.
pick_port() {
  local tap=$1 direct=$2 tapname=$3 srvname=$4
  if $PY -c "import socket,sys; s=socket.socket(); s.settimeout(0.3); sys.exit(s.connect_ex(('127.0.0.1',$tap)))" 2>/dev/null; then
    echo "$tap"; return
  fi
  if $PY -c "import socket,sys; s=socket.socket(); s.settimeout(0.3); sys.exit(s.connect_ex(('127.0.0.1',$direct)))" 2>/dev/null; then
    echo >&2 "[warn] no wiretap on port $tap -- talking straight to the server on $direct."
    echo >&2 "       you will NOT see a wire capture. start it with:  ./run.sh $tapname"
    echo "$direct"; return
  fi
  cat >&2 <<EOM
[error] nothing listening on 127.0.0.1:$tap (wiretap) or 127.0.0.1:$direct (server).

Start them first, in separate terminals:
    ./run.sh $srvname
    ./run.sh $tapname
Then re-run this command.

Or just run the self-contained one-shot, which boots everything itself:
    ./run.sh demo
EOM
  exit 1
}

case "${1:-help}" in
  proto)      $PY -m grpc_tools.protoc -Iproto --python_out=gen --grpc_python_out=gen --pyi_out=gen proto/catalog.proto; echo "stubs regenerated in gen/";;
  rest)       $PY app/rest_server.py;;
  grpc)       $PY app/grpc_server.py;;
  tap-rest)   $PY tools/wiretap.py --listen 8081 --target 8080 --mode http1;;
  tap-grpc)   $PY tools/wiretap.py --listen 50052 --target 50051 --mode http2;;
  rest-call)
    port=${REST_TARGET_PORT:-}
    if [ -z "$port" ]; then port=$(pick_port 8081 8080 tap-rest rest) || exit 1; fi
    REST_TARGET_PORT=$port $PY app/rest_client.py "${2:-/products/1001}"
    ;;
  grpc-call)
    port=${GRPC_TARGET_PORT:-}
    if [ -z "$port" ]; then port=$(pick_port 50052 50051 tap-grpc grpc) || exit 1; fi
    GRPC_TARGET_PORT=$port $PY app/grpc_client.py "${@:2}"
    ;;
  compare)    $PY tools/compare.py;;
  walkthrough) $PY tools/walkthrough.py "${2:-1001}";;
  evasion)    $PY tools/waap_evasion.py;;
  stack)      ./run-stack.sh up;;
  stack-down) ./run-stack.sh down;;
  attack)     $PY tools/attack.py;;
  demo)       $PY tools/demo.py;;
  *) cat <<'H'
usage: ./run.sh <command>

  demo          one-shot: starts both servers + both taps, runs one call each,
                prints the full wire capture, tears everything down
  walkthrough   byte-by-byte JSON vs protobuf explainer (no servers needed)
  evasion       WAAP/WAF false-negative + false-positive scenarios (see SECURITY.md)

  stack         run the full WAAP stack (browser->BFF->WAAP->server). See STACK.md
                  web app     http://127.0.0.1:8000
                  WAAP viewer http://127.0.0.1:8090
  stack-down    stop the stack
  attack        drive benign+malicious traffic through the stack to test the WAAP
  compare       size table across all records, with and without gzip

  rest          start JSON/REST server        (127.0.0.1:8080)
  grpc          start gRPC server             (127.0.0.1:50051)
  tap-rest      HTTP/1.1 wiretap  8081 -> 8080
  tap-grpc      HTTP/2  wiretap  50052 -> 50051
  rest-call     call REST through the tap:  ./run.sh rest-call /products/1001
  grpc-call     call gRPC through the tap:  ./run.sh grpc-call get 1001
                                            ./run.sh grpc-call list 2
                                            ./run.sh grpc-call stream 3
  proto         regenerate stubs from proto/catalog.proto
H
  ;;
esac
