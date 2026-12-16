"""WAAP / WAF evasion demonstrations for gRPC + protobuf.

Runs a set of self-contained scenarios that show WHY a regex-on-raw-bytes WAF
gives both false negatives and false positives against gRPC, and what a WAF
must actually do to inspect the traffic. No servers required.

    ./.venv/bin/python tools/waap_evasion.py
"""
import gzip
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gen"))

import catalog_pb2 as pb
from tools.protoscope import hexdump, parse, render

# A deliberately crude "signature" WAF: substring / regex over the raw body.
SQLI = re.compile(rb"(?i)('\s*or\s*'?1'?\s*=\s*'?1|union\s+select|--\s|;\s*drop\s)")
XSS = re.compile(rb"(?i)<script[^>]*>")


def verdict(name, body, rule):
    hit = rule.search(body)
    tag = "BLOCKED" if hit else "PASSED "
    match = hit.group().decode(errors="replace") if hit else "-"
    print(f"  [{tag}] {name:<44} matched={match!r}")
    return bool(hit)


def rule(title):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def scenario_baseline():
    rule("SCENARIO A -- naive regex works when payload is one plaintext field")
    m = pb.Product(id=1, sku="admin' OR '1'='1", name="widget")
    body = m.SerializeToString()
    print(hexdump(body))
    print("The string value is raw UTF-8, so a substring WAF DOES see it:")
    verdict("SQLi in a single string field", body, SQLI)


def scenario_split():
    rule("SCENARIO B -- FALSE NEGATIVE: split the payload across two fields")
    m = pb.Product(id=1, sku="admin' OR ", name="'1'='1")
    body = m.SerializeToString()
    print(hexdump(body))
    print("A length-prefix byte (and a new tag byte) now sit in the MIDDLE of the")
    print("attack string, so it is no longer contiguous in the raw bytes:")
    verdict("SQLi split sku='admin' OR ' + name=''1'='1'", body, SQLI)
    print("\n...but a decoder that concatenates string fields recovers it:")
    joined = (m.sku + m.name).encode()
    verdict("same attack after protobuf-decode + field join", joined, SQLI)


def scenario_gzip():
    rule("SCENARIO C -- FALSE NEGATIVE: grpc-encoding: gzip")
    m = pb.Product(id=1, sku="admin' OR '1'='1")
    body = m.SerializeToString()
    comp = gzip.compress(body)
    print("compressed gRPC message body (compressed-flag=1 on the wire):")
    print(hexdump(comp))
    verdict("SQLi under gzip, inspected raw", comp, SQLI)
    print("\n...only visible after the WAF decompresses first:")
    verdict("same bytes after gunzip", gzip.decompress(comp), SQLI)


def scenario_false_positive():
    rule("SCENARIO D -- FALSE POSITIVE: binary framing bytes collide with rules")
    print("varints, length prefixes and floats are arbitrary bytes. They WILL")
    print("coincide with signature bytes on perfectly benign traffic.\n")

    # A benign 39-char product name. Its length-delimited field carries a length
    # prefix varint of 0x27, which is the ASCII code for a single quote (').
    benign = pb.Product(id=1, name="Stainless Steel Widget, Bulk Pack 39cts")
    body = benign.SerializeToString()
    assert len(benign.name) == 0x27
    print(f"benign name ({len(benign.name)} chars) -> length prefix byte 0x27 == \"'\":")
    print(hexdump(body))
    # A WAF rule that flags a lone SQL quote byte anywhere in the body:
    quote_rule = re.compile(rb"'")
    print("There is no quote CHARACTER in the product name, yet the FRAMING byte")
    print("0x27 is present. A rule scanning for 0x27 misfires:")
    verdict("lone-quote rule 0x27 over benign product", body, quote_rule)

    # A price whose IEEE-754 double encoding contains the byte 0x27 as well.
    priced = pb.Product(id=1, price=3.14159)
    print("\nfloating-point and varint fields do the same -- price=3.14159 double:")
    print(hexdump(priced.SerializeToString()))
    print("Any single-byte or short-sequence signature eventually matches SOME")
    print("encoding byte. Signatures must run on DECODED field values, not raw bytes.")


def scenario_reorder():
    rule("SCENARIO E -- field order is not fixed; position-based rules break")
    print("Decoder keys on field NUMBER, not byte position. Two encoders can emit")
    print("the same message with fields in different order; both decode identically.")
    m = pb.ListRequest(limit=5, category=2)
    print("  limit-then-category:", m.SerializeToString().hex(" "))
    print("A rule that assumes 'the 3rd field is always the username' is unsafe.")


def scenario_schemaless():
    rule("SCENARIO F -- what a schema-less WAF CAN and CANNOT recover")
    m = pb.Product(id=1001, sku="ELEC-1", name="admin' OR '1'='1",
                   price=9.99, tags=["a", "b"])
    body = m.SerializeToString()
    print("Without the .proto, a WAF can still deframe fields and pull string")
    print("values (wire type 2 that decode as UTF-8). It CANNOT know field #3 is")
    print("'name' vs 'search_query' vs 'comment' -- so it cannot apply")
    print("field-specific policy (e.g. 'name may not contain SQL metachars').\n")
    for e in parse(body):
        if e["wire_type"] == 2 and isinstance(e["value"], str):
            hit = "  <-- SQLi" if SQLI.search(e["value"].encode()) else ""
            print(f"  field #{e['field']} string = {e['value']!r}{hit}")


def summary():
    rule("TAKEAWAY")
    print("""To inspect gRPC at all, a WAAP MUST, in order:
  1. Terminate/parse HTTP/2  (frame reassembly, HPACK header decode, flow ctrl)
  2. Deframe gRPC            (strip the 5-byte length prefix per message)
  3. Decompress             (identity / gzip / deflate / snappy per grpc-encoding)
  4. Parse protobuf         (schema-aware if it has the .proto, else schema-less)
  5. Reassemble semantics   (join repeated/streamed fields, resolve field numbers)
  6. THEN apply detection   (on decoded field values, ideally per-field policy)

A WAF that skips to step 6 on the raw body has both:
  * FALSE NEGATIVES  (split fields, gzip, non-contiguous bytes, streaming)
  * FALSE POSITIVES  (varint/length/float bytes coincidentally matching rules)

So: adding gRPC to the WAAP validation cycle is NOT redundant with REST testing.
It is a distinct decode pipeline that most signature-first WAFs do not implement,
and it fails open (passes attacks) or fails loud (blocks clean traffic) when the
pipeline is missing.""")


def main():
    for fn in (scenario_baseline, scenario_split, scenario_gzip,
               scenario_false_positive, scenario_reorder, scenario_schemaless,
               summary):
        fn()


if __name__ == "__main__":
    main()
