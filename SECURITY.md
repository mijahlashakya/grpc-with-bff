# gRPC / protobuf on the wire — WAAP security validation

This document answers, with reproducible evidence from the code in this repo:

1. Why do human-readable strings show up in a gRPC payload when the format is
   "binary"?
2. Does adding gRPC to a WAAP validation cycle actually buy anything, or is it
   covered by existing REST tests?
3. Why do regex / signature WAF rules fail against gRPC even though some strings
   are visible?
4. The actual protobuf serialization process and algorithms.
5. Reproduction steps and the options you have.

Every claim below is produced by a script in `tools/`. Run them yourself.

---

## 0. TL;DR

- **Strings are visible because protobuf stores `string`/`bytes` fields as raw,
  untransformed UTF-8.** The "binary" in "binary format" refers to the *framing*
  (field tags, integers, lengths), not to the text. Text is not re-encoded,
  compressed, or obfuscated by protobuf itself. So `"admin' OR '1'='1"` travels
  as the literal bytes `61 64 6d 69 6e 27 ...`.
- **It is not that "the computer converts binary to ASCII for the proxy."** The
  bytes on the wire *are* the UTF-8 bytes of the string. Nothing converts them.
  Numbers/bools/enums/field-names, by contrast, *are* binary-encoded and look
  like gibberish — that is the part that trips text tooling.
- **Yes, gRPC needs its own WAAP validation.** It is a distinct decode pipeline
  (HTTP/2 → gRPC deframing → decompression → protobuf parse). A signature-first
  WAF that inspects the raw body has **false negatives** (split fields, gzip,
  non-contiguous attack bytes, streaming) and **false positives** (framing bytes
  coincidentally matching rules). REST test coverage does not exercise any of
  this.
- The durable answer for detection is: **decode first, then apply rules on
  decoded field values — ideally schema-aware, per field.**

---

## 1. Why strings are visible even though protobuf is "binary"

### The mechanism

Protobuf encodes each field as a **key (tag) + value**. The key is a varint:

```
key = (field_number << 3) | wire_type
```

There are these wire types:

| wire type | name             | used by                                   | value encoding |
|-----------|------------------|-------------------------------------------|----------------|
| 0 | varint             | int32/64, uint32/64, sint*, bool, enum    | base-128 varint |
| 1 | 64-bit             | fixed64, sfixed64, double                 | 8 bytes little-endian |
| 2 | length-delimited   | string, bytes, embedded message, packed repeated | varint length + that many raw bytes |
| 5 | 32-bit             | fixed32, sfixed32, float                  | 4 bytes little-endian |

A `string` is **wire type 2**: a length varint, then exactly that many bytes of
**raw UTF-8**. Protobuf does not escape, quote, or encode the text — it copies
the UTF-8 bytes verbatim. For ASCII text those bytes are ASCII, so they appear
in the ASCII column of any hexdump.

### Proof (`tools/waap_evasion.py`, scenario A)

```
00000000  08 01 12 10 61 64 6d 69 6e 27 20 4f 52 20 27 31  |....admin' OR '1|
00000010  27 3d 27 31 1a 06 77 69 64 67 65 74              |'='1..widget|
```

- `08 01` = field #1 (`id`), varint, value 1.
- `12 10` = field #2 (`sku`), wire type 2, **length 0x10 = 16 bytes**.
- Next 16 bytes = `admin' OR '1'='1` verbatim. No quotes-as-delimiters, no
  escaping — the length prefix `10` replaces any delimiter.
- `1a 06 77 69 64 67 65 74` = field #3 (`name`), length 6, `widget`.

So: **string values leak, everything structural does not.** The field *name*
`sku` never appears anywhere on the wire — only the number `2`. Integers are
varints, floats/doubles are little-endian IEEE-754, booleans are one byte, enums
are varints. Those are the "gibberish" bytes.

### Correcting the "computer converts binary to ASCII" idea

The proxy is not seeing a converted view. There is no conversion step. The
string was stored as its UTF-8 byte sequence at serialization time, and that
exact sequence is what crosses the socket. A hexdump tool renders any byte in
the printable ASCII range as its character purely for display — but the byte was
already `0x61` (`a`) on the wire. Contrast a number: `132` is stored as `84 01`
(varint), and no display tool will ever show that as "132" without decoding.

---

## 2. Does gRPC need its own WAAP validation cycle?

**Yes, and it is not redundant with REST testing.** Two independent reasons:

### 2a. The attack surface is reachable but differently framed

String fields do carry injection payloads (SQLi, XSS, cmd injection, path
traversal, SSRF URLs, etc.), exactly as JSON bodies do. So the *classes* of
attack are the same. But whether a WAF *sees* them depends on a decode pipeline
that REST traffic never requires:

```
HTTP/2 framing  ->  HPACK header decode  ->  gRPC length-prefix deframing
   ->  decompression (grpc-encoding)  ->  protobuf parse  ->  field values
```

A REST WAF ruleset validated against JSON/HTTP-1.1 exercises none of steps 1–5.
If your WAAP has not implemented them, gRPC traffic is effectively **uninspected
passthrough** — it fails *open*.

### 2b. Signature rules on the raw body are wrong in both directions

`tools/waap_evasion.py` demonstrates each of these against a crude but
representative regex WAF:

| Scenario | Result | Why |
|----------|--------|-----|
| A. SQLi in one plaintext string field | **caught** | value is contiguous raw UTF-8 |
| B. SQLi split across two string fields | **missed (FN)** | a length prefix + new tag byte land in the middle of the attack, so it is not contiguous in the raw bytes; only a decoder that joins fields recovers it |
| C. SQLi under `grpc-encoding: gzip` | **missed (FN)** | body is DEFLATE-compressed; attack bytes do not exist in the compressed stream at all |
| D. benign 39-char name | **false block (FP)** | the length-prefix varint is `0x27`, the ASCII code for `'`; a lone-quote rule fires with no quote character in the data |
| E. field reordering | breaks position rules | decoder keys on field *number*, not byte position; encoders may emit fields in any order |
| F. schema-less decode | partial | a decoder recovers string values but cannot know field #3 is `name` vs `comment` without the `.proto`, so it cannot apply per-field policy |

Scenario B on the wire:

```
00000000  08 01 12 0a 61 64 6d 69 6e 27 20 4f 52 20 1a 06  |....admin' OR ..|
00000010  27 31 27 3d 27 31                                |'1'='1|
```

The attack `admin' OR '1'='1` is present *as characters* but interrupted by
`1a 06` (the tag+length of the next field) at offset 14. `grep` for the full
string finds nothing.

**Conclusion:** adding gRPC to the validation cycle tests a genuinely different
code path in the WAAP. Skipping it means you have not tested whether the product
can decode gRPC at all, and "it blocks SQLi in JSON" tells you nothing about
whether it blocks the same SQLi in a protobuf field.

---

## 3. Why regex rules fail even on the visible strings

Summarizing the mechanisms (all reproducible in scenario B–F):

1. **No text delimiters.** JSON gives a WAF quotes, colons, braces to anchor on.
   Protobuf replaces all of them with binary length prefixes. Anchored patterns
   (`"user":"..."`) have nothing to anchor to.
2. **Length-prefix framing splits payloads.** A value that spans fields, or a
   message split across HTTP/2 DATA frames, is not contiguous. Regex is
   contiguity-dependent.
3. **Compression.** `grpc-encoding: gzip|deflate|snappy` makes the body opaque.
   Without decompression the WAF sees entropy.
4. **HPACK.** Even the HTTP/2 *headers* (including `:path`, which selects the
   RPC method) are HPACK-compressed against a stateful dynamic table. A stateless
   or first-packet-only inspector cannot read them reliably.
5. **Framing-byte collisions → false positives.** varints, lengths, and IEEE-754
   bytes are arbitrary. Any short signature eventually matches benign traffic
   (scenario D).
6. **Field order and unknown fields.** Position-based assumptions are unsafe;
   unknown/extension fields pass through opaquely.
7. **Streaming.** One HTTP/2 stream carries many messages over time, breaking
   the 1-request/1-response model most WAF rules assume.

The fix is architectural, not a better regex: **deframe and decode, then run
detection on decoded field values.**

---

## 4. The actual serialization process and algorithms

### 4a. End-to-end path of one RPC

```
application object (Product)
   │  protobuf serialization (generated SerializeToString)
   ▼
protobuf message bytes            e.g. 119 bytes
   │  gRPC message framing:  [1-byte compressed flag][4-byte big-endian length][bytes]
   ▼
gRPC length-prefixed message      124 bytes
   │  (optional) compression per grpc-encoding, sets the compressed flag
   ▼
HTTP/2 DATA frame(s)              9-byte frame header + payload, may split
   │  HTTP/2: HEADERS (HPACK) carries :method/:path/:scheme/content-type/grpc-*
   ▼
TCP (normally inside TLS)
```

Response ends with an HTTP/2 **trailers** HEADERS frame carrying `grpc-status`
and `grpc-message` — status lives in trailers, not the body, which is another
thing a body-only inspector misses.

### 4b. Protobuf field encoding, algorithm by algorithm

**Tag / key.** `key = (field_number << 3) | wire_type`, written as a varint.
Field #2 string → `(2<<3)|2 = 0x12`.

**Varint (wire type 0).** Base-128, little-endian groups of 7 bits. Each byte's
high bit (MSB) is a *continuation* flag: 1 = more bytes follow, 0 = last byte.

```
encode 300:
  300 = 0b100101100
  split into 7-bit groups (LSB first): 0101100  0000010
  add continuation bits:              10101100 00000010
  = 0xAC 0x02
```

Verify in this repo: `id=1001` → `e9 07`. `0xe9 = 1110 1001` → drop MSB →
`110 1001`; `0x07 = 0000 0111` → `000 0111`. Little-endian: `0000111 1101001`
= `0b1111101001` = 1001. ✓

**Signed varints (`sint32`/`sint64`) use ZigZag** so small-magnitude negatives
stay small: `zigzag(n) = (n << 1) ^ (n >> 31)` (or `>>63` for 64-bit). Maps
0,-1,1,-2,2 → 0,1,2,3,4. Plain `int32`/`int64` do NOT zigzag; a negative
`int32` is sign-extended to 10 bytes. (This repo uses `int32`/`int64`, so the
decoder's "signed-zigzag would be…" annotation is informational, not applied.)

**64-bit (wire type 1) / 32-bit (wire type 5).** Fixed 8 or 4 bytes,
little-endian. `double`/`fixed64`/`sfixed64` → type 1; `float`/`fixed32`/
`sfixed32` → type 5. `double 649.99` → `52 b8 1e 85 eb 4f 84 40` (IEEE-754
little-endian). Note `float` (32-bit) loses precision: `123.4` round-trips as
`123.4000015258789`.

**Length-delimited (wire type 2).** varint length, then that many raw bytes.
Used by `string` (raw UTF-8), `bytes` (raw), embedded messages (recursively
serialized protobuf), and **packed repeated** scalar fields.

**Packed repeated.** By default in proto3, repeated *scalar* fields are packed:
one wire-type-2 field whose payload is the concatenated values with no per-element
tags. Repeated *strings/messages* are NOT packed — they appear as repeated
separate fields with the same tag (see `tags` in this repo: three separate
`field #8` entries).

**Defaults are omitted.** proto3 does not serialize a scalar field equal to its
default (0, false, "", empty). Consequence for security and correctness:
**"absent" and "zero/empty" are indistinguishable** on the wire unless the field
is marked `optional` (which adds presence tracking). A WAF cannot tell "client
omitted `is_admin`" from "client sent `is_admin=false`".

**No self-description.** The wire carries field *numbers* and wire *types* only —
never names, never the message type. The `.proto`, compiled into both peers, is
the only thing mapping number→name→type. This is why `tools/walkthrough.py`
section 6 can parse a `Product` as a `ListResponse` without error.

### 4c. gRPC message framing algorithm

Each message inside a DATA frame:

```
byte 0      : compressed flag (0 = identity, 1 = compressed per grpc-encoding)
bytes 1..4  : uint32, BIG-endian, length of the message that follows
bytes 5..   : the (possibly compressed) protobuf message
```

Note the deliberate mismatch: the gRPC length prefix is **big-endian**, while
protobuf's own varints are little-endian. A parser must handle both.

### 4d. Compression

Set by the `grpc-encoding` header (`identity`, `gzip`, `deflate`, `snappy`, or
custom). When active, the per-message compressed flag is 1 and the message bytes
are the compressed stream. gzip/deflate are DEFLATE (LZ77 + Huffman). This is
independent of, and layered above, any TLS.

### 4e. HTTP/2 and HPACK

gRPC runs over HTTP/2. Headers are compressed with **HPACK**: a static table of
common headers, a per-connection dynamic table, and Huffman string coding.
`:path = /package.Service/Method` selects the RPC. Because the dynamic table is
stateful across frames on a connection, an inspector must track connection state
to decode later headers — first-packet or stateless inspection is insufficient.

---

## 5. Reproduce it

```bash
python3.13 -m venv .venv
./.venv/bin/pip install -r requirements.txt

# self-contained, no servers:
./run.sh walkthrough        # byte-by-byte JSON vs protobuf, 6 parts
./.venv/bin/python tools/waap_evasion.py   # the 6 WAAP scenarios above
./run.sh compare            # size table, raw + gzipped

# live wire capture through a transparent tap:
./run.sh demo               # boots both servers + both taps, one call each
# or manually, 4 terminals: ./run.sh rest / grpc / tap-rest / tap-grpc
#   then: ./run.sh grpc-call get 1001
```

To reproduce a specific evasion by hand:

```bash
./.venv/bin/python - <<'PY'
import sys, gzip; sys.path[:0]=['gen','.']
import catalog_pb2 as pb
from tools.protoscope import hexdump
# split a SQLi string across two fields:
m = pb.Product(id=1, sku="admin' OR ", name="'1'='1")
print(hexdump(m.SerializeToString()))
print("contiguous attack present:", b"admin' OR '1'='1" in m.SerializeToString())
PY
```

---

## 6. Options for actually validating / inspecting gRPC

Ordered roughly from most to least capable.

### Option A — schema-aware decode at the WAAP (best detection)

Give the WAAP the `.proto` (or a compiled `FileDescriptorSet`, or use server
**reflection**). It can then decode to named fields and apply **per-field
policy**: "`Product.name` is a label, reject SQL metacharacters; `search.query`
is free text, apply different rules." This is the only option that eliminates the
schema-less blind spot in scenario F.

- Pros: precise, low false positive, field-typed validation, can enforce schema
  conformance itself (unexpected fields, type mismatches, size/recursion limits).
- Cons: needs schema distribution and versioning; must track `.proto` changes;
  more compute per request.

### Option B — schema-less protobuf decode + generic rules

Deframe HTTP/2, decompress, and protobuf-parse without the schema (as
`tools/protoscope.py` does), then run detection on all recovered string/bytes
values (joined per field). Catches scenarios B and F's *values*; still cannot do
per-field policy.

- Pros: no schema needed; works on any protobuf; kills the "split field" and
  "raw framing" evasions.
- Cons: cannot distinguish fields semantically; binary fields still ambiguous;
  must still decompress and reassemble.

### Option C — terminate and normalize at a gateway/proxy

Put an application-aware proxy (Envoy, or a gRPC-transcoding gateway) in front
that terminates HTTP/2+TLS, optionally transcodes gRPC↔JSON, and hands a
normalized form to the WAAP. Envoy has gRPC-aware filters and a gRPC-JSON
transcoder.

- Pros: reuses JSON inspection paths; centralizes HTTP/2/HPACK/TLS handling.
- Cons: transcoding needs the schema too; adds a hop; not all methods
  transcodable; streaming semantics may be flattened.

### Option D — enforce constraints instead of (or with) signatures

Validate structurally rather than by pattern: max message size, max recursion
depth, max repeated-field count, required `grpc-encoding` allowlist, allowed
methods (`:path`), field presence/type/range via schema (`protoc-gen-validate` /
`buf validate`). Mitigates decompression bombs, deep-nesting DoS, and unexpected
methods regardless of payload content.

- Pros: cheap, robust against content-level evasion, good DoS posture.
- Cons: does not by itself catch injection *content*; pair with A or B.

### Option E — mTLS / auth / rate-limit as compensating controls

If deep inspection is not feasible, reduce exposure: mutual TLS, per-method
authz, per-client rate limits, and strict `grpc-timeout`/size caps. Does not
inspect payloads but shrinks the reachable surface.

### What NOT to rely on

- Raw-body regex/signatures (fails per section 2b/3).
- First-packet or stateless HTTP/2 inspection (HPACK dynamic table, streaming).
- Assuming TLS-terminated traffic is inspectable without also doing the gRPC
  deframing + decompression + protobuf parse steps.

### Testing checklist for a WAAP's gRPC support

Use this repo to probe a product:

- [ ] Does it decode protobuf at all, or pass the body through opaquely?
- [ ] Does it catch an injection payload in a single string field? (scenario A)
- [ ] Does it still catch it when split across fields? (scenario B)
- [ ] Does it decompress `grpc-encoding: gzip` before inspecting? (scenario C)
- [ ] Does it avoid false-blocking benign framing bytes? (scenario D)
- [ ] Does it handle server-streaming (many messages, one stream)?
- [ ] Does it decode HPACK to read `:path` and enforce method allowlists?
- [ ] Does it enforce size/recursion/decompression limits (DoS)?
- [ ] Does it read `grpc-status` from trailers, not just the body?
