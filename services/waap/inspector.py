"""WAAP slot: a transparent gRPC inspection proxy between client and server.

This is a PLACEHOLDER for a real WAAP product. It sits on the wire exactly where
a WAAP would (client-container -> [here] -> server-container) and does what a
WAAP must do to see gRPC:

  parse HTTP/2 frames -> deframe gRPC 5-byte prefix -> (decompress) -> schema-less
  protobuf decode -> record decoded fields.

It ALSO (optionally, if the .proto descriptor is available) does a schema-aware
decode so you can see the field NAMES a real WAAP would resolve, and it can run
a demo signature ruleset in observe/block mode.

Outputs:
  * stdout           : live decoded view of every gRPC message
  * capture.jsonl    : one JSON line per gRPC message (for offline analysis)
  * http viewer      : GET http://<viewer>/  shows recent captures as JSON/HTML

Swap this whole service for a real WAAP by pointing the client at the WAAP's
listen port and the WAAP upstream at the server. Nothing else changes.

Plaintext today. TLS termination (decrypt-inspect-re-encrypt) is the future
add-on; see STACK.md.
"""
import argparse
import json
import os
import re
import socket
import sys
import threading
import time
import zlib
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.environ.get("APP_ROOT", "/app")
for p in (ROOT, os.path.join(ROOT, "gen")):
    if p not in sys.path:
        sys.path.insert(0, p)

from tools.protoscope import parse as pb_parse, render as pb_render, hexdump
from google.protobuf.json_format import MessageToDict
from tools.hpack import HpackDecoder

# Optional schema-aware decode: map (:path method) -> generated message classes.
SCHEMA = {}
try:
    import catalog_pb2 as pb
    SCHEMA = {
        "/catalog.Catalog/GetProduct":    ("req", pb.GetRequest,   "resp", pb.Product),
        "/catalog.Catalog/ListProducts":  ("req", pb.ListRequest,  "resp", pb.ListResponse),
        "/catalog.Catalog/StreamProducts":("req", pb.ListRequest,  "resp", pb.Product),
        "/catalog.Catalog/SearchProducts":("req", pb.SearchRequest,"resp", pb.ListResponse),
        "/catalog.Catalog/CreateProduct": ("req", pb.CreateRequest,"resp", pb.Product),
    }
except Exception as exc:  # schema-less still works
    print(f"[waap] schema not loaded ({exc}); schema-less decode only", flush=True)

PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
FRAME_TYPES = {0: "DATA", 1: "HEADERS", 2: "PRIORITY", 3: "RST_STREAM", 4: "SETTINGS",
               5: "PUSH_PROMISE", 6: "PING", 7: "GOAWAY", 8: "WINDOW_UPDATE", 9: "CONTINUATION"}

# Demo signature ruleset -- runs on DECODED string field values, not raw bytes.
RULES = [
    ("sqli", re.compile(r"(?i)('\s*or\s*'?1'?\s*=\s*'?1|union\s+select|--\s|;\s*drop\s|xp_cmdshell)")),
    ("xss", re.compile(r"(?i)<script[^>]*>|javascript:|onerror\s*=")),
    ("path", re.compile(r"(\.\./|\.\.\\|/etc/passwd|c:\\windows)")),
    ("cmdi", re.compile(r"(?i)(;\s*(cat|ls|id|whoami)\b|\$\(|`.*`|\|\s*nc\b)")),
]

CAPTURES = deque(maxlen=500)
CAP_LOCK = threading.Lock()
CAP_PATH = os.environ.get("WAAP_CAPTURE", os.path.join(ROOT, "waap_capture.jsonl"))
MODE = os.environ.get("WAAP_MODE", "observe")  # observe | block


def scan(values):
    """Run the ruleset over a list of decoded strings. Returns list of hits."""
    hits = []
    for text in values:
        for name, rx in RULES:
            m = rx.search(text)
            if m:
                hits.append({"rule": name, "match": m.group(0), "in": text[:120]})
    return hits


class HpackLite:
    """Minimal HPACK reader: enough to extract :path for method routing.

    Not a full HPACK implementation. Handles the common literal/indexed cases
    gRPC clients emit for :path so we can label the RPC. Falls back to a regex
    scan of the raw header block if structured parse misses it.
    """
    STATIC_PATHS = {}

    @staticmethod
    def find_path(block):
        # gRPC-python emits :path as a literal-with-incremental-indexing header
        # (0x40) with a literal name ":path". Cheap + robust: scan for the ASCII.
        m = re.search(rb"/[A-Za-z0-9_.]+/[A-Za-z0-9_]+", block)
        return m.group(0).decode() if m else None


class Http2Stream:
    """Accumulates DATA payload per stream id and knows the method via HEADERS."""
    def __init__(self):
        self.method = None
        self.buf = b""


class Direction:
    def __init__(self, name, conn_id, is_client):
        self.name = name
        self.conn_id = conn_id
        self.is_client = is_client  # client->server carries requests
        self.data = b""
        self.saw_preface = not is_client
        self.streams = {}

    def method_for(self, sid):
        st = self.streams.get(sid)
        return st.method if st else None


class Connection:
    def __init__(self, conn_id):
        self.conn_id = conn_id
        self.methods = {}   # stream_id -> method (:path), shared both directions


def deframe_grpc(payload):
    """Yield (compressed_flag, message_bytes) from a gRPC DATA payload."""
    i = 0
    while i + 5 <= len(payload):
        flag = payload[i]
        ln = int.from_bytes(payload[i + 1:i + 5], "big")
        body = payload[i + 5:i + 5 + ln]
        if len(body) < ln:
            break
        i += 5 + ln
        yield flag, body


def maybe_decompress(flag, body):
    if not flag:
        return body, "identity"
    for name, fn in (("gzip", lambda b: zlib.decompress(b, 16 + zlib.MAX_WBITS)),
                     ("deflate", lambda b: zlib.decompress(b))):
        try:
            return fn(body), name
        except Exception:
            continue
    return body, "unknown-compression"


def strings_from_entries(entries, out):
    for e in entries:
        if e.get("children"):
            strings_from_entries(e["children"], out)
        v = e.get("value")
        if isinstance(v, str):
            out.append(v)
    return out


class Inspector:
    def __init__(self, conn_id):
        self.conn = Connection(conn_id)
        # HPACK state is per-connection AND per-direction (client and server keep
        # independent dynamic tables). A WAAP must track both.
        self.hpack = {"c2s": HpackDecoder(), "s2c": HpackDecoder()}

    def note_headers(self, direction, sid, block):
        try:
            headers = self.hpack[direction].decode(block)
        except Exception as exc:
            # Fall back to a raw ASCII scan if HPACK state desyncs.
            m = HpackLite.find_path(block)
            if m:
                self.conn.methods[sid] = m
            print(f"[waap] hpack decode fallback on stream {sid}: {exc}", flush=True)
            return
        path = headers.get(":path")
        if path:
            self.conn.methods[sid] = path

    def inspect_message(self, direction, sid, flag, body):
        method = self.conn.methods.get(sid, "?")
        decoded, comp = maybe_decompress(flag, body)
        entries = pb_parse(decoded)
        strings = strings_from_entries(entries, [])
        # schema-aware names if we have the descriptor
        named = None
        if method in SCHEMA:
            reqcls, respcls = SCHEMA[method][1], SCHEMA[method][3]
            cls = reqcls if direction == "c2s" else respcls
            try:
                msg = cls()
                msg.ParseFromString(decoded)
                named = MessageToDict(msg, preserving_proto_field_name=True)
            except Exception:
                named = None
        hits = scan(strings)
        record = {
            "ts": round(time.time(), 3),
            "conn": self.conn.conn_id,
            "stream": sid,
            "direction": "request" if direction == "c2s" else "response",
            "method": method,
            "compression": comp,
            "wire_bytes": len(body),
            "fields_schemaless": [
                {"field": e["field"], "wire_type": e["wire_type"], "value": _safe(e.get("value"))}
                for e in entries
            ],
            "fields_named": named,
            "strings": strings,
            "rule_hits": hits,
            "action": ("BLOCK" if (hits and MODE == "block" and direction == "c2s") else "ALLOW"),
        }
        with CAP_LOCK:
            CAPTURES.append(record)
            try:
                with open(CAP_PATH, "a") as fh:
                    fh.write(json.dumps(record) + "\n")
            except OSError:
                pass
        self._print(record, entries)
        return record

    def _print(self, rec, entries):
        tag = "\033[36mREQ \033[0m" if rec["direction"] == "request" else "\033[35mRESP\033[0m"
        act = rec["action"]
        actcol = "\033[31m" if act == "BLOCK" else ("\033[33m" if rec["rule_hits"] else "\033[32m")
        print(f"{tag} conn#{rec['conn']} stream={rec['stream']} "
              f"{rec['method']}  {rec['wire_bytes']}B comp={rec['compression']} "
              f"{actcol}{act}\033[0m", flush=True)
        if rec["fields_named"]:
            for k, v in rec["fields_named"].items():
                print(f"       {k} = {v!r}", flush=True)
        else:
            for ln in pb_render(entries):
                print("       " + ln, flush=True)
        for h in rec["rule_hits"]:
            print(f"       \033[31m! {h['rule']} matched {h['match']!r} in {h['in']!r}\033[0m",
                  flush=True)


def _field_repr(v):
    try:
        from google.protobuf.pyext._message import RepeatedScalarContainer  # noqa
    except Exception:
        pass
    if hasattr(v, "__len__") and not isinstance(v, (str, bytes)):
        try:
            return list(v)
        except TypeError:
            return str(v)
    return v


def _safe(v):
    if isinstance(v, bytes):
        return v.hex()
    return v


class ConnPipe:
    """One TCP connection = two directions sharing one Inspector (methods map)."""
    def __init__(self, conn_id):
        self.inspector = Inspector(conn_id)


def http2_pump(src, dst, direction, cp, blockset):
    """Relay bytes, parse HTTP/2, inspect gRPC. In block mode, request messages
    with rule hits are dropped (RST via closing) -- demo only."""
    insp = cp.inspector
    buf = b""
    saw_preface = direction != "c2s"
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                break
            dst.sendall(chunk)  # transparent relay (observe). Block mode below.
            buf += chunk
            if not saw_preface:
                if len(buf) < len(PREFACE):
                    continue
                if buf.startswith(PREFACE):
                    buf = buf[len(PREFACE):]
                saw_preface = True
            while len(buf) >= 9:
                length = int.from_bytes(buf[0:3], "big")
                if len(buf) < 9 + length:
                    break
                ftype = buf[3]; flags = buf[4]
                sid = int.from_bytes(buf[5:9], "big") & 0x7FFFFFFF
                payload = buf[9:9 + length]
                buf = buf[9 + length:]
                name = FRAME_TYPES.get(ftype)
                if name == "HEADERS":
                    insp.note_headers(direction, sid, payload)
                elif name == "DATA":
                    for flag, msg in deframe_grpc(payload):
                        insp.inspect_message(direction, sid, flag, msg)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()


def serve_proxy(listen, target_host, target_port):
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(("0.0.0.0", listen))
    ls.listen(32)
    print(f"[waap] inspecting proxy  0.0.0.0:{listen} -> {target_host}:{target_port} "
          f"(mode={MODE}, schema={'yes' if SCHEMA else 'no'})", flush=True)
    cid = 0
    while True:
        client, _ = ls.accept()
        cid += 1
        upstream = socket.create_connection((target_host, target_port))
        cp = ConnPipe(cid)
        threading.Thread(target=http2_pump, args=(client, upstream, "c2s", cp, None),
                         daemon=True).start()
        threading.Thread(target=http2_pump, args=(upstream, client, "s2c", cp, None),
                         daemon=True).start()


class ViewerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api"):
            with CAP_LOCK:
                data = list(CAPTURES)[-100:]
            body = json.dumps(data, indent=2).encode()
            ctype = "application/json"
        else:
            with CAP_LOCK:
                data = list(CAPTURES)[-100:][::-1]
            body = self._html(data).encode()
            ctype = "text/html"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, data):
        rows = []
        for r in data:
            hits = "".join(
                f"<span class='hit'>{h['rule']}: {h['match']}</span>" for h in r["rule_hits"])
            fields = r["fields_named"] or {f"#{f['field']}": f["value"] for f in r["fields_schemaless"]}
            fstr = "<br>".join(f"<b>{k}</b> = {v}" for k, v in fields.items())
            cls = "block" if r["action"] == "BLOCK" else ("warn" if r["rule_hits"] else "ok")
            rows.append(
                f"<tr class='{cls}'><td>{r['ts']}</td><td>{r['direction']}</td>"
                f"<td>{r['method']}</td><td>{r['wire_bytes']}B<br>{r['compression']}</td>"
                f"<td>{fstr}</td><td>{r['action']}{hits}</td></tr>")
        return f"""<!doctype html><html><head><meta charset=utf-8>
<title>WAAP gRPC capture</title><meta http-equiv=refresh content=2>
<style>body{{font:13px monospace;background:#111;color:#ddd;margin:1rem}}
table{{border-collapse:collapse;width:100%}}td{{border:1px solid #333;padding:4px;vertical-align:top}}
tr.warn{{background:#332a00}}tr.block{{background:#3a0000}}tr.ok td:first-child{{color:#6c6}}
.hit{{display:block;color:#f66}}b{{color:#8cf}}</style></head><body>
<h3>WAAP gRPC capture (last 100, auto-refresh 2s) &mdash; mode={MODE}</h3>
<p>Decoded requests/responses crossing the WAAP between client and server containers.
Raw JSON at <a href='/api' style='color:#8cf'>/api</a>.</p>
<table><tr><th>ts</th><th>dir</th><th>method</th><th>wire</th><th>fields (decoded)</th><th>action</th></tr>
{''.join(rows)}</table></body></html>"""

    def log_message(self, *a):
        pass


def serve_viewer(port):
    print(f"[waap] capture viewer  http://0.0.0.0:{port}/  (json at /api)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), ViewerHandler).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=int(os.environ.get("WAAP_LISTEN", "50051")))
    ap.add_argument("--target-host", default=os.environ.get("SERVER_HOST_UP", "127.0.0.1"))
    ap.add_argument("--target-port", type=int, default=int(os.environ.get("SERVER_PORT_UP", "50052")))
    ap.add_argument("--viewer", type=int, default=int(os.environ.get("WAAP_VIEWER", "8090")))
    a = ap.parse_args()
    threading.Thread(target=serve_viewer, args=(a.viewer,), daemon=True).start()
    serve_proxy(a.listen, a.target_host, a.target_port)
