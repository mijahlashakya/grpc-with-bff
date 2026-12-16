"""Client container (Backend-For-Frontend).

Browsers cannot speak native gRPC (no HTTP/2 frame/trailer control from fetch).
So this container is the bridge:

  browser --HTTP(JSON or protobuf bytes)--> BFF --gRPC/protobuf--> WAAP --> server

It also serves the browser web app (static files in web/).

Two browser input modes, selectable per request:
  * JSON            : Content-Type application/json, normal JS object
  * protobuf-bytes  : Content-Type application/x-protobuf, the browser serialized
                      the request message itself (see web/proto.js). This is the
                      "browser sends binary serialization" path.
Either way the BFF makes the SAME outbound gRPC call, so the WAAP sees identical
gRPC traffic regardless of how the browser encoded its request.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.environ.get("APP_ROOT", "/app")
for p in (ROOT, os.path.join(ROOT, "gen")):
    if p not in sys.path:
        sys.path.insert(0, p)

import grpc
import catalog_pb2 as pb
import catalog_pb2_grpc as pb_grpc
from google.protobuf.json_format import MessageToDict

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
HOST = os.environ.get("BFF_HOST", "0.0.0.0")
PORT = int(os.environ.get("BFF_PORT", "8000"))
# The BFF's gRPC upstream is the WAAP, not the server directly.
# Local/self-hosted WAAP: plaintext, e.g. "waap:50051".
# Cloud WAAP: TLS endpoint, e.g. "grpc.example.com:443" with GRPC_TLS=1.
GRPC_TARGET = os.environ.get("GRPC_TARGET", "127.0.0.1:50051")
WEB_DOMAIN = os.environ.get("WEB_DOMAIN", "")  # hop-1 public domain (this BFF)
GRPC_TLS = os.environ.get("GRPC_TLS", "0") == "1"
# Optional SNI/authority override if the cloud WAAP needs a specific host header.
GRPC_AUTHORITY = os.environ.get("GRPC_AUTHORITY", "")

_channel = None


def stub():
    global _channel
    if _channel is None:
        opts = []
        if GRPC_AUTHORITY:
            opts.append(("grpc.default_authority", GRPC_AUTHORITY))
        if GRPC_TLS:
            # TLS to the cloud WAAP edge. Uses system trust roots; the WAAP
            # presents a cert for GRPC_TARGET's hostname. The WAAP terminates
            # this TLS, inspects the gRPC, then re-originates to the server.
            _channel = grpc.secure_channel(
                GRPC_TARGET, grpc.ssl_channel_credentials(), options=opts)
        else:
            _channel = grpc.insecure_channel(GRPC_TARGET, options=opts)
    return pb_grpc.CatalogStub(_channel)


def build_request(rpc, payload):
    """payload is a decoded dict (from JSON or from a parsed protobuf message)."""
    if rpc == "search":
        return pb.SearchRequest(
            query=payload.get("query", ""),
            max_results=int(payload.get("max_results", 0) or 0),
            category=int(payload.get("category", 0) or 0),
        )
    if rpc == "create":
        return pb.CreateRequest(
            sku=payload.get("sku", ""),
            name=payload.get("name", ""),
            price=float(payload.get("price", 0) or 0),
            stock=int(payload.get("stock", 0) or 0),
            category=int(payload.get("category", 0) or 0),
            tags=payload.get("tags", []) or [],
        )
    if rpc == "get":
        return pb.GetRequest(id=int(payload.get("id", 0) or 0))
    if rpc == "list":
        return pb.ListRequest(limit=int(payload.get("limit", 0) or 0),
                              category=int(payload.get("category", 0) or 0))
    raise ValueError(f"unknown rpc {rpc}")


def call_grpc(rpc, req):
    s = stub()
    if rpc == "search":
        return MessageToDict(s.SearchProducts(req), preserving_proto_field_name=True)
    if rpc == "create":
        return MessageToDict(s.CreateProduct(req), preserving_proto_field_name=True)
    if rpc == "get":
        return MessageToDict(s.GetProduct(req), preserving_proto_field_name=True)
    if rpc == "list":
        return MessageToDict(s.ListProducts(req), preserving_proto_field_name=True)
    raise ValueError(rpc)


# Map an incoming protobuf-bytes body to a dict, using the request class per rpc.
REQ_CLASS = {"search": pb.SearchRequest, "create": pb.CreateRequest,
             "get": pb.GetRequest, "list": pb.ListRequest}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "bff/1.0"

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        fp = os.path.join(WEB_DIR, path.lstrip("/") or "index.html")
        if not os.path.isfile(fp):
            self.send_error(404); return
        ctype = ("text/html" if fp.endswith(".html") else
                 "application/javascript" if fp.endswith(".js") else
                 "text/css" if fp.endswith(".css") else "text/plain")
        with open(fp, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            self._file("index.html")
        elif url.path == "/health":
            self._json(200, {"ok": True, "web_domain": WEB_DOMAIN,
                             "grpc_target": GRPC_TARGET, "grpc_tls": GRPC_TLS})
        elif url.path.startswith("/static/"):
            self._file(url.path[len("/static/"):])
        elif url.path in ("/app.js", "/proto.js", "/style.css"):
            self._file(url.path)
        else:
            self.send_error(404)

    def do_POST(self):
        url = urlparse(self.path)
        # /api/<rpc>
        if not url.path.startswith("/api/"):
            self.send_error(404); return
        rpc = url.path[len("/api/"):]
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        try:
            if ctype == "application/x-protobuf":
                # Browser already serialized the request message. Parse with the
                # matching request class, then rebuild (validates + normalizes).
                cls = REQ_CLASS[rpc]
                parsed = cls(); parsed.ParseFromString(raw)
                payload = MessageToDict(parsed, preserving_proto_field_name=True)
                encoding = "protobuf-bytes"
            else:
                payload = json.loads(raw or b"{}")
                encoding = "json"
            req = build_request(rpc, payload)
            result = call_grpc(rpc, req)
            self._json(200, {
                "ok": True,
                "browser_encoding": encoding,
                "grpc_request": MessageToDict(req, preserving_proto_field_name=True),
                "grpc_request_wire_bytes": len(req.SerializeToString()),
                "grpc_response": result,
            })
        except grpc.RpcError as e:
            self._json(502, {"ok": False, "grpc_status": str(e.code()),
                             "detail": e.details()})
        except Exception as e:
            self._json(400, {"ok": False, "error": str(e)})

    def log_message(self, fmt, *args):
        sys.stderr.write("[bff] %s\n" % (fmt % args))


if __name__ == "__main__":
    print(f"[bff] web + JSON/protobuf->gRPC bridge on http://{HOST}:{PORT}", flush=True)
    print(f"[bff] outbound gRPC target (WAAP) = {GRPC_TARGET}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
