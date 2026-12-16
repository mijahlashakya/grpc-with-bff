# gRPC vs JSON/REST — wire format demo

Same five product records. Two servers. One serves them as JSON over HTTP/1.1,
the other as protobuf over HTTP/2 (gRPC). A transparent TCP wiretap sits in
front of each one and prints every byte that crosses the socket, so you can see
directly:

- JSON on the wire **is** the document — field names, braces, quotes, all
  greppable ASCII.
- gRPC on the wire is opaque binary — field *numbers* and wire *types* only, no
  field names, numbers encoded as varints/floats, ~57% smaller.
- The application decodes those same "garbage" bytes into a fully typed object
  with zero loss.

See **[STACK.md](STACK.md)** for the runnable WAAP onboarding stack
(browser web app -> client container -> WAAP -> server container, Docker or local).

See **[SECURITY.md](SECURITY.md)** for the WAAP/WAF analysis: why strings
leak, why regex rules fail, the full serialization algorithms, and inspection
options.

## Setup

```bash
python3.13 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./run.sh proto          # regenerate stubs (already checked into gen/)
```

Python 3.13 is used because grpcio has no 3.14 wheels yet.

## Quickest path

```bash
./run.sh demo           # boots everything, runs one call each, dumps the wire, tears down
./run.sh walkthrough    # byte-by-byte JSON vs protobuf explainer, no servers needed
./run.sh compare        # size table across all records, raw and gzipped
```

## Manual, four terminals

```bash
# terminal 1
./run.sh rest           # JSON server        127.0.0.1:8080
# terminal 2
./run.sh grpc           # gRPC server        127.0.0.1:50051
# terminal 3
./run.sh tap-rest       # HTTP/1.1 wiretap   8081  -> 8080
# terminal 4
./run.sh tap-grpc       # HTTP/2   wiretap   50052 -> 50051
```

Then drive traffic *through the taps*:

```bash
./run.sh rest-call /products/1001
./run.sh rest-call /products
./run.sh rest-call "/products?category=ELECTRONICS&limit=2"

./run.sh grpc-call get 1001
./run.sh grpc-call list 3
./run.sh grpc-call stream 3     # server streaming: one DATA frame per message
```

`rest-call` / `grpc-call` target the **tap** ports (8081 / 50052) so the traffic
is captured. If no tap is listening they fall back to the server port with a
warning; if nothing at all is listening they tell you what to start. Override
explicitly with `REST_TARGET_PORT=8080` or `GRPC_TARGET_PORT=50051` to bypass
the tap on purpose.

Watch terminals 3 and 4. Terminal 3 prints readable HTTP text. Terminal 4 prints
HTTP/2 frames, the gRPC 5-byte length prefix, and a schema-less protobuf decode.

## What you are looking at

### JSON / HTTP/1.1

```
00000000  7b 0a 20 20 22 69 64 22 3a 20 31 30 30 31 2c 0a  |{.  "id": 1001,.|
00000010  20 20 22 73 6b 75 22 3a 20 22 45 4c 45 43 2d 34  |  "sku": "ELEC-4|
```

Everything is in the ASCII column. `"sku"` costs 6 bytes on every single record.
`1001` costs 4 ASCII bytes. `true` costs 4. Any middlebox can regex this.

### gRPC / HTTP/2 / protobuf

```
00000000  08 e9 07 12 0d 45 4c 45 43 2d 34 4b 2d 54 56 2d  |.....ELEC-4K-TV-|
00000010  35 35 1a 1b 35 35 20 69 6e 63 68 20 34 4b 20 53  |55..55 inch 4K S|
```

`08 e9 07` is the entire `id: 1001` field:

| byte(s) | meaning |
|---------|---------|
| `08`    | tag byte = `(field_number << 3) | wire_type` = `(1 << 3) | 0` |
| `e9 07` | varint 1001 — 7 bits per byte, little-endian, high bit = continue |

Field name `id` never travels. Only the number `1`. The `.proto` file on both
ends is what maps `1` back to `id`, and that mapping is compile-time, not
on-wire.

Wire types you will see in the dump:

| wire type | encoding | proto types |
|-----------|----------|-------------|
| 0 | varint | int32, int64, uint32, uint64, bool, enum |
| 1 | fixed 64-bit | double, fixed64, sfixed64 |
| 2 | length-delimited | string, bytes, embedded messages, packed repeated |
| 5 | fixed 32-bit | float, fixed32, sfixed32 |

### gRPC message framing inside a DATA frame

```
00 00 00 00 77 | 08 e9 07 12 0d 45 4c ...
^^             ^^^^^^^^^^^
compressed?    big-endian uint32 length (0x77 = 119)   then the protobuf bytes
```

That 5-byte prefix is gRPC's own framing, layered on top of HTTP/2's framing.
A single DATA frame can carry several of these; a single message can also be
split across DATA frames.

## Measured results

```
payload                                JSON  protobuf     saved     JSON+gz   proto+gz     saved
------------------------------------------------------------------------------------------------
single product 1001                     276       119     56.9%         228        131     42.5%
single product 1003                     259       107     58.7%         218        121     44.5%
full list (5 products, minified)       1365       585     57.1%         615        519     15.6%
full list (pretty-printed JSON)        2223       585     73.7%         661        519     21.5%
1000 products (scale test)           268227    116603     56.5%        2125       1153     45.7%
```

Where the saving comes from:

- Field names replaced by 1-byte tags (~81 bytes/record here).
- Small integers as varints: `15420` is 5 ASCII bytes, 3 protobuf bytes.
- `true` / `false` become a single byte.
- Enum `"ELECTRONICS"` (13 bytes as a JSON string) becomes `1` (1 byte).
- Fields equal to their default are omitted entirely — product 1003 has
  `stock: 0` and `active: false`, so neither field appears on the wire at all.
  Note the consequence: **absent and zero are indistinguishable** in proto3
  without `optional`.

Be honest about gzip: once you gzip the JSON, the gap narrows sharply on
repetitive payloads (57% → 16% on the 5-product list) because gzip is very good
at deduplicating repeated keys. The durable protobuf advantages are parse CPU
cost, schema enforcement, and codegen — not only bytes.

## Why the wire data "makes no sense" but the app is fine

Three things have to line up, and only one of them is on the wire:

1. **On the wire:** field numbers, wire types, raw values. That's it.
2. **In the HTTP/2 HEADERS frame:** `:path = /catalog.Catalog/GetProduct`.
   This is the *only* hint about which message type the DATA bytes are.
3. **Compiled into both binaries:** `catalog.proto`, which maps number → name →
   type.

`tools/walkthrough.py` section 6 demonstrates the hazard: parse a `Product`'s
bytes as a `ListResponse` and protobuf does not raise. It is not
self-describing; it just mis-maps or parks the fields as unknown. There is no
magic byte, no type tag, no envelope.

## Implications for proxies / WAFs / inspection

This part matters if you are evaluating security tooling:

- **Header names are HPACK-compressed.** Even the HTTP metadata is not plain
  text — the wiretap prints the raw HPACK block, which needs a stateful decoder
  (with the dynamic table from earlier frames on the same connection) to read.
- **Payload string values do leak** into the ASCII column (SKUs, names, tags),
  so naive substring matching finds *some* things. But field boundaries,
  numbers, booleans and enums do not.
- **A schema-less decoder gets you structure without semantics.** See
  `tools/protoscope.py` — you can recover "field 3 is the string
  `55 inch 4K Smart Television`" without the `.proto`, but not that field 3 is
  called `name`.
- **Length-prefix framing enables desync tricks.** The declared length in the
  gRPC prefix, the HTTP/2 DATA frame length, and the actual bytes are three
  separate numbers a middlebox must reconcile.
- **Streaming RPCs** keep one HTTP/2 stream open across many messages, so
  request/response pairing is not 1:1 the way it is in HTTP/1.1.

## Layout

```
proto/catalog.proto      schema: mixes every wire type on purpose
gen/                     generated stubs (catalog_pb2.py, catalog_pb2_grpc.py)
app/data.py              the shared dataset — both servers serve these exact records
app/rest_server.py       JSON over HTTP/1.1, stdlib only
app/grpc_server.py       protobuf over HTTP/2, unary + server-streaming
app/rest_client.py       prints the raw response body and the parsed object
app/grpc_client.py       prints hexdump + schema-less decode + typed object
tools/wiretap.py         TCP MITM: --mode http1 dumps text, --mode http2 parses frames
tools/protoscope.py      schema-less protobuf decoder (the "what a WAF sees" view)
tools/walkthrough.py     6-part byte-by-byte JSON vs protobuf explainer
tools/compare.py         size table, raw and gzipped
tools/demo.py            one-shot orchestrator behind ./run.sh demo
```

## Notes

- Everything binds to `127.0.0.1` and uses `insecure_channel` — plaintext on
  purpose, so the wiretap can read it. Real gRPC is normally TLS-wrapped, in
  which case a passive tap sees nothing at all and you need a terminating proxy.
- The wiretap is a straight byte relay; it never modifies traffic.
- `dims` uses `float` (32-bit), so `123.4` round-trips as `123.4000015258789`.
  That is IEEE-754 single precision, not a bug — it is one more thing JSON's
  decimal text representation hides from you.
