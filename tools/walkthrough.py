"""Byte-by-byte side-by-side: one record as JSON text, then as protobuf.

Answers the question "why does the gRPC wire data look like garbage but the
application still reads it correctly?"
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gen"))

import catalog_pb2 as pb
from app.data import PRODUCTS, as_rest_json
from app.grpc_server import to_message
from tools.protoscope import hexdump, parse, render

FIELD_NAMES = {f.number: f.name for f in pb.Product.DESCRIPTOR.fields}


def main():
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else 1001
    product = next(p for p in PRODUCTS if p["id"] == pid)

    jb = json.dumps(as_rest_json(product), separators=(",", ":")).encode()
    msg = to_message(product)
    pbb = msg.SerializeToString()

    print("#" * 78)
    print("# 1. REST / JSON -- the bytes ARE the document")
    print("#" * 78)
    print(f"\n{len(jb)} bytes, decoded as UTF-8 text:\n")
    print(jb.decode())
    print("\nsame bytes as hex -- notice you can read the field names in the ASCII"
          "\ncolumn on the right. Any proxy, WAF or grep can pattern-match this:\n")
    print(hexdump(jb))

    print("\n" + "#" * 78)
    print("# 2. gRPC / protobuf -- the SAME record, binary")
    print("#" * 78)
    print(f"\n{len(pbb)} bytes ({(1 - len(pbb)/len(jb))*100:.1f}% smaller). "
          "As raw hex it looks like noise:\n")
    print(hexdump(pbb))
    print("\nThe ASCII column shows string values leak through (SKU, name, tags) but"
          "\nfield NAMES are gone, numbers are binary, and there is no punctuation,"
          "\nno braces, no quotes. Text-based inspection has almost nothing to grip.")

    print("\n" + "#" * 78)
    print("# 3. Decoding it WITHOUT the .proto (what a middlebox can do)")
    print("#" * 78)
    print("\nEvery field is a tag byte = (field_number << 3) | wire_type.")
    print("You recover structure and values, but never the names:\n")
    print("\n".join(render(parse(pbb))))

    print("\n" + "#" * 78)
    print("# 4. Decoding it WITH the .proto (what the application does)")
    print("#" * 78)
    print("\nThe schema maps field numbers back to names. Same bytes, full meaning:\n")
    entries = parse(pbb)
    for e in entries:
        name = FIELD_NAMES.get(e["field"], "?")
        print(f"  field #{e['field']:<2} -> {name:<12} = {e['hint']}")

    print("\nAnd the generated class prints it as a real object:\n")
    print(msg)

    print("#" * 78)
    print("# 5. Round trip proof -- bytes in, object out, nothing lost")
    print("#" * 78)
    back = pb.Product()
    back.ParseFromString(pbb)
    print(f"\nparsed back equals original message : {back == msg}")
    print(f"name  : {back.name}")
    print(f"price : {back.price}")
    print(f"tags  : {list(back.tags)}")
    print(f"dims  : w={back.dims.width_cm} h={back.dims.height_cm} "
          f"d={back.dims.depth_cm} kg={back.dims.weight_kg}")
    print(f"category enum {back.category} -> "
          f"{pb.Category.Name(back.category)}")

    print("\n" + "#" * 78)
    print("# 6. Same bytes, WRONG schema -- why field numbers matter")
    print("#" * 78)
    wrong = pb.ListResponse()
    wrong.ParseFromString(pbb)
    known = str(wrong).strip() or "<no field matched this schema>"
    print("\nParsing the Product bytes as a ListResponse did NOT raise, because")
    print("protobuf is not self-describing. Fields whose number/wire-type do not")
    print("fit the wrong schema are silently retained as unknown fields:\n")
    print(f"  interpreted as ListResponse : {known}")
    print(f"  re-serialized size          : {len(wrong.SerializeToString())} bytes "
          f"(original was {len(pbb)}) -- the unknown bytes are carried through")
    print("\nThat is the operational hazard: on the wire there is nothing that says")
    print("'this is a Product'. Only the RPC path in the HTTP/2 HEADERS frame")
    print("(:path = /catalog.Catalog/GetProduct) tells you which schema applies.")


if __name__ == "__main__":
    main()
