"""TCP man-in-the-middle tap that prints everything crossing the wire.

Two modes:
  --mode http1   raw byte dump (what a JSON/REST call looks like: plain text)
  --mode http2   parse HTTP/2 frames, then parse gRPC length-prefixed messages
                 inside DATA frames, then schema-lessly decode the protobuf

Usage:
  python tools/wiretap.py --listen 8081 --target 8080 --mode http1
  python tools/wiretap.py --listen 50052 --target 50051 --mode http2
"""
import argparse
import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.protoscope import parse, render, hexdump

PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"

FRAME_TYPES = {
    0x0: "DATA", 0x1: "HEADERS", 0x2: "PRIORITY", 0x3: "RST_STREAM",
    0x4: "SETTINGS", 0x5: "PUSH_PROMISE", 0x6: "PING", 0x7: "GOAWAY",
    0x8: "WINDOW_UPDATE", 0x9: "CONTINUATION",
}

C = {"c2s": "\033[36m", "s2c": "\033[35m", "dim": "\033[2m",
     "hi": "\033[33m", "off": "\033[0m"}
LOCK = threading.Lock()


def banner(direction, text):
    col = C["c2s"] if direction == "c2s" else C["s2c"]
    arrow = "CLIENT --> SERVER" if direction == "c2s" else "SERVER --> CLIENT"
    return f"{col}{'=' * 78}\n{arrow}  {text}\n{'=' * 78}{C['off']}"


class Http2Parser:
    """Stateful per-direction HTTP/2 framing parser."""

    def __init__(self, direction):
        self.direction = direction
        self.buf = b""
        self.saw_preface = direction != "c2s"

    def feed(self, data):
        self.buf += data
        out = []
        if not self.saw_preface:
            if len(self.buf) < len(PREFACE):
                return out
            if self.buf.startswith(PREFACE):
                out.append(f"{C['dim']}HTTP/2 connection preface "
                           f"(24 bytes, literally the ASCII string "
                           f"'PRI * HTTP/2.0\\r\\n\\r\\nSM\\r\\n\\r\\n'){C['off']}")
                self.buf = self.buf[len(PREFACE):]
            self.saw_preface = True

        while len(self.buf) >= 9:
            length = int.from_bytes(self.buf[0:3], "big")
            if len(self.buf) < 9 + length:
                break
            ftype = self.buf[3]
            flags = self.buf[4]
            stream = int.from_bytes(self.buf[5:9], "big") & 0x7FFFFFFF
            payload = self.buf[9:9 + length]
            self.buf = self.buf[9 + length:]
            out.append(self.render_frame(length, ftype, flags, stream, payload))
        return out

    def render_frame(self, length, ftype, flags, stream, payload):
        name = FRAME_TYPES.get(ftype, f"UNKNOWN(0x{ftype:x})")
        head = (f"{C['hi']}[HTTP/2 frame] {name} len={length} "
                f"flags=0x{flags:02x} stream={stream}{C['off']}")
        lines = [head]
        if name == "HEADERS":
            lines.append(f"{C['dim']}  HPACK-compressed header block -- pseudo headers "
                         f"(:method/:path/:scheme) and grpc-* metadata live here.")
            lines.append(f"  A proxy without an HPACK decoder sees only this:{C['off']}")
            lines.append(hexdump(payload, prefix="  "))
        elif name == "DATA":
            lines.append(f"{C['dim']}  Raw DATA payload as it crosses the socket:{C['off']}")
            lines.append(hexdump(payload, prefix="  "))
            lines.extend(self.render_grpc_messages(payload))
        elif payload:
            lines.append(hexdump(payload, prefix="  "))
        return "\n".join(lines)

    def render_grpc_messages(self, payload):
        """gRPC frames each message as: 1 byte compressed-flag + 4 byte BE length."""
        lines = []
        i = 0
        idx = 0
        while i + 5 <= len(payload):
            compressed = payload[i]
            msglen = int.from_bytes(payload[i + 1:i + 5], "big")
            body = payload[i + 5:i + 5 + msglen]
            if len(body) < msglen:
                lines.append(f"{C['dim']}  (message split across DATA frames, "
                             f"need {msglen} bytes, have {len(body)}){C['off']}")
                break
            i += 5 + msglen
            idx += 1
            lines.append(f"  {C['hi']}gRPC message #{idx}: prefix={payload[i-5-msglen:i-msglen].hex(' ')}"
                         f"  (compressed={compressed}, length={msglen}){C['off']}")
            if compressed:
                lines.append("    payload is compressed; skipping protobuf decode")
                continue
            try:
                decoded = render(parse(body))
            except Exception as exc:
                decoded = [f"    <undecodable: {exc}>"]
            lines.append(f"{C['dim']}    schema-less protobuf view "
                         f"(field NUMBERS only -- no field names on the wire):{C['off']}")
            lines.extend("    " + ln for ln in decoded)
        return lines


def pipe(src, dst, direction, mode, label):
    parser = Http2Parser(direction) if mode == "http2" else None
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
            with LOCK:
                print(banner(direction, f"{label}  {len(data)} bytes"))
                if mode == "http2":
                    for block in parser.feed(data):
                        print(block)
                else:
                    try:
                        text = data.decode()
                        print(text.rstrip())
                    except UnicodeDecodeError:
                        print(hexdump(data))
                    print(f"{C['dim']}--- same bytes as hex ---{C['off']}")
                    print(hexdump(data))
                sys.stdout.flush()
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()


def serve(listen_port, target_port, mode):
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(("127.0.0.1", listen_port))
    ls.listen(16)
    print(f"[wiretap:{mode}] 127.0.0.1:{listen_port} -> 127.0.0.1:{target_port}")
    conn_id = 0
    while True:
        client, addr = ls.accept()
        conn_id += 1
        upstream = socket.create_connection(("127.0.0.1", target_port))
        label = f"conn#{conn_id}"
        threading.Thread(target=pipe, args=(client, upstream, "c2s", mode, label),
                         daemon=True).start()
        threading.Thread(target=pipe, args=(upstream, client, "s2c", mode, label),
                         daemon=True).start()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, required=True)
    ap.add_argument("--target", type=int, required=True)
    ap.add_argument("--mode", choices=["http1", "http2"], required=True)
    a = ap.parse_args()
    serve(a.listen, a.target, a.mode)
