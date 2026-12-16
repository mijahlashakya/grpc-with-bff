"""Encode the SAME records as JSON and as protobuf, then compare sizes.

Also runs a gzip pass, because the honest comparison against a production REST
API is "JSON + Content-Encoding: gzip" vs "protobuf".
"""
import gzip
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gen"))

import catalog_pb2 as pb
from app.data import PRODUCTS, as_rest_json
from app.grpc_server import to_message


def gz(b):
    return len(gzip.compress(b, 6))


def row(label, json_bytes, proto_bytes):
    j, p = len(json_bytes), len(proto_bytes)
    jz, pz = gz(json_bytes), gz(proto_bytes)
    saved = (1 - p / j) * 100
    savedz = (1 - pz / jz) * 100
    return (f"{label:<34} {j:>8} {p:>9} {saved:>8.1f}%   {jz:>9} {pz:>10} {savedz:>8.1f}%")


def main():
    print("Same data. Two encodings. Bytes only, no HTTP headers.\n")
    hdr = (f"{'payload':<34} {'JSON':>8} {'protobuf':>9} {'saved':>9}   "
           f"{'JSON+gz':>9} {'proto+gz':>10} {'saved':>9}")
    print(hdr)
    print("-" * len(hdr))

    for p in PRODUCTS:
        jb = json.dumps(as_rest_json(p), separators=(",", ":")).encode()
        pbb = to_message(p).SerializeToString()
        print(row(f"single product {p['id']}", jb, pbb))

    print("-" * len(hdr))
    all_json = json.dumps(
        {"products": [as_rest_json(p) for p in PRODUCTS], "total": len(PRODUCTS)},
        separators=(",", ":")).encode()
    all_proto = pb.ListResponse(
        products=[to_message(p) for p in PRODUCTS], total=len(PRODUCTS)
    ).SerializeToString()
    print(row(f"full list ({len(PRODUCTS)} products, minified)", all_json, all_proto))

    pretty = json.dumps(
        {"products": [as_rest_json(p) for p in PRODUCTS], "total": len(PRODUCTS)},
        indent=2).encode()
    print(row("full list (pretty-printed JSON)", pretty, all_proto))

    print("-" * len(hdr))
    big_json = json.dumps(
        {"products": [as_rest_json(p) for p in PRODUCTS] * 200, "total": len(PRODUCTS) * 200},
        separators=(",", ":")).encode()
    big_proto = pb.ListResponse(
        products=[to_message(p) for p in PRODUCTS] * 200, total=len(PRODUCTS) * 200
    ).SerializeToString()
    print(row("1000 products (scale test)", big_json, big_proto))

    print("\nWhere the protobuf saving comes from:")
    p = PRODUCTS[0]
    jb = json.dumps(as_rest_json(p), separators=(",", ":")).encode()
    pbb = to_message(p).SerializeToString()
    key_bytes = sum(len(k) + 3 for k in as_rest_json(p))  # "key": plus quotes+colon
    print(f"  * field names repeated in every JSON object : ~{key_bytes} bytes/record")
    print(f"  * protobuf replaces each name with a 1-byte tag (field no + wire type)")
    print(f"  * numbers: JSON '649.99' = 6 ASCII bytes, protobuf double = 8 bytes,")
    print(f"    but JSON 15420 = 5 bytes vs protobuf varint = 3 bytes")
    print(f"  * booleans: JSON 'true' = 4 bytes, protobuf = 1 byte")
    print(f"  * protobuf omits fields equal to their default (stock=0, active=false)")
    print(f"\n  record {p['id']}: JSON {len(jb)} B -> protobuf {len(pbb)} B "
          f"({(1 - len(pbb)/len(jb))*100:.1f}% smaller)")

    print("\nAfter gzip the gap narrows a lot -- gzip is good at killing repeated JSON")
    print("keys. The durable protobuf wins are CPU parse cost, schema enforcement,")
    print("and the fact that the wire form is opaque to text-pattern inspection.")


if __name__ == "__main__":
    main()
