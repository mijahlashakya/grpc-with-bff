"""Schema-less protobuf reader + byte-level explainer.

This is the "what a proxy/WAF sees" view: no .proto file, just tag bytes.
It proves the point that on the wire a protobuf message is field *numbers* and
wire *types* -- the field names never travel.
"""
import struct

WIRE_TYPES = {
    0: "varint(int32/int64/bool/enum)",
    1: "64-bit(double/fixed64)",
    2: "length-delimited(string/bytes/message/packed)",
    3: "start-group(deprecated)",
    4: "end-group(deprecated)",
    5: "32-bit(float/fixed32)",
}


def read_varint(buf, i):
    """Returns (value, new_index, raw_bytes)."""
    start = i
    result = 0
    shift = 0
    while True:
        b = buf[i]
        result |= (b & 0x7F) << shift
        i += 1
        if not (b & 0x80):
            break
        shift += 7
    return result, i, buf[start:i]


def zigzag(n):
    return (n >> 1) ^ -(n & 1)


def looks_like_text(b):
    if not b:
        return False
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return all(c == "\n" or c == "\t" or 0x20 <= ord(c) < 0x7F for c in s)


def parse(buf, depth=0, out=None):
    """Recursively decode a protobuf buffer with no schema."""
    out = [] if out is None else out
    i = 0
    n = len(buf)
    while i < n:
        try:
            key, i, key_raw = read_varint(buf, i)
        except IndexError:
            break
        field_no = key >> 3
        wt = key & 0x07
        entry = {
            "depth": depth,
            "field": field_no,
            "wire_type": wt,
            "wire_name": WIRE_TYPES.get(wt, "unknown"),
            "key_bytes": key_raw,
        }
        if wt == 0:
            val, i, raw = read_varint(buf, i)
            entry.update(value=val, raw=raw,
                         hint=f"={val} (signed-zigzag would be {zigzag(val)})")
        elif wt == 1:
            raw = buf[i:i + 8]
            i += 8
            entry.update(value=struct.unpack("<d", raw)[0], raw=raw,
                         hint=f"double={struct.unpack('<d', raw)[0]}")
        elif wt == 2:
            ln, i, len_raw = read_varint(buf, i)
            raw = buf[i:i + ln]
            i += ln
            entry["len_bytes"] = len_raw
            entry["raw"] = raw
            if looks_like_text(raw):
                entry.update(value=raw.decode(), hint=f'string="{raw.decode()}"')
            else:
                entry.update(value=raw, hint=f"submessage-or-bytes ({ln} bytes)")
                try:
                    entry["children"] = parse(raw, depth + 1)
                except Exception:
                    entry["children"] = []
        elif wt == 5:
            raw = buf[i:i + 4]
            i += 4
            entry.update(value=struct.unpack("<f", raw)[0], raw=raw,
                         hint=f"float={struct.unpack('<f', raw)[0]:.4f}")
        else:
            entry.update(value=None, raw=b"", hint="unsupported group wire type")
            break
        out.append(entry)
    return out


def render(entries, indent=0):
    lines = []
    for e in entries:
        pad = "  " * (indent + e["depth"])
        key_hex = e["key_bytes"].hex(" ")
        raw_hex = e.get("raw", b"").hex(" ")
        if len(raw_hex) > 60:
            raw_hex = raw_hex[:60] + " ..."
        lines.append(
            f"{pad}tag {key_hex:<6} -> field #{e['field']:<2} wt={e['wire_type']} "
            f"{e['wire_name']:<44} {e['hint']}"
        )
        lines.append(f"{pad}          bytes: {raw_hex}")
        if e.get("children"):
            lines.extend(render(e["children"], indent))
    return lines


def hexdump(data, width=16, prefix=""):
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off:off + width]
        hexpart = " ".join(f"{b:02x}" for b in chunk).ljust(width * 3 - 1)
        asciipart = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        lines.append(f"{prefix}{off:08x}  {hexpart}  |{asciipart}|")
    return "\n".join(lines)
