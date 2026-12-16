"""Drive benign + malicious traffic through the stack to exercise the WAAP.

Sends via the BFF (browser's entry point), so the WAAP sees real gRPC. Prints
what the BFF returned; check the WAAP viewer (http://127.0.0.1:8090/) or
waap_capture.jsonl for the inspection verdicts.

  ./.venv/bin/python tools/attack.py            # against http://127.0.0.1:8000
  BFF=http://host:8000 ./.venv/bin/python tools/attack.py
"""
import json
import os
import urllib.request

BFF = os.environ.get("BFF", "http://127.0.0.1:8000")

CASES = [
    # (rpc, payload, label)
    ("search", {"query": "coffee"}, "benign search"),
    ("search", {"query": "admin' OR '1'='1"}, "SQLi in query"),
    ("search", {"query": "1; DROP TABLE products--"}, "SQLi drop"),
    ("search", {"query": "../../etc/passwd"}, "path traversal"),
    ("search", {"query": "; cat /etc/passwd"}, "command injection"),
    ("create", {"sku": "OK-1", "name": "Normal Widget", "price": 9.99,
                "tags": ["a"]}, "benign create"),
    ("create", {"sku": "X", "name": "<script>alert(1)</script>", "price": 1.0},
     "XSS in name"),
    ("create", {"sku": "Y", "name": "onerror=alert(1)", "price": 1.0},
     "XSS handler in name"),
    ("get", {"id": 1001}, "benign get"),
    ("list", {"limit": 3}, "benign list"),
]


def post(rpc, payload):
    req = urllib.request.Request(
        f"{BFF}/api/{rpc}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def main():
    print(f"driving traffic through {BFF} (browser -> BFF -> WAAP -> server)\n")
    for rpc, payload, label in CASES:
        try:
            res = post(rpc, payload)
            enc = res.get("browser_encoding", "?")
            n = res.get("grpc_request_wire_bytes", "?")
            ok = res.get("ok")
            print(f"  [{'ok ' if ok else 'ERR'}] {label:<24} rpc={rpc:<7} "
                  f"grpc_req={n}B  ({enc})")
        except Exception as e:
            print(f"  [ERR] {label:<24} rpc={rpc:<7} {e}")
    print("\nNow open the WAAP viewer to see decoded fields + rule hits:")
    print("  http://127.0.0.1:8090/     (HTML, auto-refresh)")
    print("  http://127.0.0.1:8090/api  (JSON)")
    print("  tail -f waap_capture.jsonl")


if __name__ == "__main__":
    main()
