"""gRPC client. Shows the serialized bytes AND the decoded object side by side."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gen"))

import grpc
import catalog_pb2 as pb
import catalog_pb2_grpc as pb_grpc
from tools.protoscope import hexdump, parse, render

PORT = os.environ.get("GRPC_TARGET_PORT", "50051")
TARGET = f"127.0.0.1:{PORT}"


def show(title, msg):
    raw = msg.SerializeToString()
    print("=" * 78)
    print(f"{title}   ({len(raw)} bytes on the wire)")
    print("=" * 78)
    print("--- raw serialized bytes (what a sniffer/WAF sees) ---")
    print(hexdump(raw))
    print("\n--- schema-less decode (field numbers, no names) ---")
    print("\n".join(render(parse(raw))))
    print("\n--- application view, decoded with the .proto schema ---")
    print(msg)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "get"
    with grpc.insecure_channel(TARGET) as ch:
        stub = pb_grpc.CatalogStub(ch)
        if cmd == "get":
            pid = int(sys.argv[2]) if len(sys.argv) > 2 else 1001
            req = pb.GetRequest(id=pid)
            show(f"REQUEST GetProduct(id={pid})", req)
            resp = stub.GetProduct(req)
            show(f"RESPONSE Product id={pid}", resp)
        elif cmd == "list":
            limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
            req = pb.ListRequest(limit=limit)
            show("REQUEST ListProducts", req)
            resp = stub.ListProducts(req)
            show(f"RESPONSE ListResponse total={resp.total}", resp)
        elif cmd == "stream":
            req = pb.ListRequest(limit=int(sys.argv[2]) if len(sys.argv) > 2 else 3)
            show("REQUEST StreamProducts", req)
            for i, p in enumerate(stub.StreamProducts(req), 1):
                show(f"STREAMED Product #{i}", p)
        else:
            print("usage: grpc_client.py [get <id> | list [limit] | stream [n]]")


if __name__ == "__main__":
    main()
