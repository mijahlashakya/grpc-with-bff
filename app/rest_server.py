"""Plain JSON/REST server (HTTP/1.1, stdlib only).

Endpoints:
  GET /products            -> {"products": [...], "total": n}
  GET /products/<id>       -> single product object
  GET /products?limit=2&category=ELECTRONICS
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.data import PRODUCTS, BY_ID, CATEGORY_NAMES, as_rest_json

HOST = "127.0.0.1"
PORT = int(os.environ.get("REST_PORT", "8080"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "demo-rest/1.0"

    def _send(self, code, payload):
        body = json.dumps(payload, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        qs = parse_qs(url.query)

        if parts == ["products"]:
            items = PRODUCTS
            if "category" in qs:
                want = qs["category"][0].upper()
                items = [p for p in items if CATEGORY_NAMES[p["category"]] == want]
            if "limit" in qs:
                items = items[: int(qs["limit"][0])]
            self._send(200, {"products": [as_rest_json(p) for p in items],
                             "total": len(items)})
        elif len(parts) == 2 and parts[0] == "products" and parts[1].isdigit():
            p = BY_ID.get(int(parts[1]))
            if p is None:
                self._send(404, {"error": "not found", "id": int(parts[1])})
            else:
                self._send(200, as_rest_json(p))
        else:
            self._send(404, {"error": "no such route", "path": url.path})

    def log_message(self, fmt, *args):
        sys.stderr.write("[rest] %s\n" % (fmt % args))


if __name__ == "__main__":
    print(f"[rest] JSON/HTTP-1.1 server on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
