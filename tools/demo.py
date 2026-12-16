"""One-shot demo: boot both servers, boot both wiretaps, fire one call at each,
print everything that crossed the wire, then shut it all down."""
import os
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "bin", "python")
ENV = dict(os.environ, PYTHONUNBUFFERED="1")

PROCS = []


def spawn(args, name):
    p = subprocess.Popen([PY] + args, cwd=ROOT, env=ENV,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    PROCS.append((name, p))
    return p


def drain(p):
    """Read whatever the process has buffered without blocking forever."""
    os.set_blocking(p.stdout.fileno(), False)
    time.sleep(0.4)
    try:
        return p.stdout.read() or ""
    except (BlockingIOError, TypeError):
        return ""


def rule(title):
    print("\n" + "#" * 78)
    print("# " + title)
    print("#" * 78 + "\n")


def main():
    rule("booting servers and wiretaps")
    spawn(["app/rest_server.py"], "rest")
    spawn(["app/grpc_server.py"], "grpc")
    rest_tap = spawn(["tools/wiretap.py", "--listen", "8081",
                      "--target", "8080", "--mode", "http1"], "tap-rest")
    grpc_tap = spawn(["tools/wiretap.py", "--listen", "50052",
                      "--target", "50051", "--mode", "http2"], "tap-grpc")
    time.sleep(1.5)
    print("  rest      127.0.0.1:8080")
    print("  grpc      127.0.0.1:50051")
    print("  tap-rest  127.0.0.1:8081  -> 8080   (HTTP/1.1, plaintext)")
    print("  tap-grpc  127.0.0.1:50052 -> 50051  (HTTP/2 + protobuf)")

    rule("PART 1 -- JSON over HTTP/1.1, through the tap")
    out = subprocess.run([PY, "app/rest_client.py", "/products/1001"], cwd=ROOT,
                         env=dict(ENV, REST_TARGET_PORT="8081"),
                         capture_output=True, text=True)
    print(out.stdout or out.stderr)
    print("\n--- what the tap saw on the socket ---")
    print(drain(rest_tap))

    rule("PART 2 -- the same record over gRPC, through the tap")
    out = subprocess.run([PY, "app/grpc_client.py", "get", "1001"], cwd=ROOT,
                         env=dict(ENV, GRPC_TARGET_PORT="50052"),
                         capture_output=True, text=True)
    print(out.stdout or out.stderr)
    print("\n--- what the tap saw on the socket ---")
    print(drain(grpc_tap))

    rule("PART 3 -- size comparison")
    print(subprocess.run([PY, "tools/compare.py"], cwd=ROOT, env=ENV,
                         capture_output=True, text=True).stdout)

    rule("done -- shutting down")
    for name, p in PROCS:
        p.send_signal(signal.SIGTERM)
    time.sleep(0.3)
    for name, p in PROCS:
        if p.poll() is None:
            p.kill()
    print("all processes stopped.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        for _, p in PROCS:
            p.kill()
        sys.exit(1)
