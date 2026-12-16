// Minimal protobuf encoder for the request messages this app sends.
// No external library -- proves a browser CAN serialize protobuf binary itself.
// Wire types: 0 varint, 1 64-bit, 2 length-delimited, 5 32-bit.

function varint(n) {
  const out = [];
  n = n >>> 0; // unsigned 32-bit for our field numbers/ints
  while (n > 0x7f) { out.push((n & 0x7f) | 0x80); n >>>= 7; }
  out.push(n & 0x7f);
  return out;
}
function key(field, wire) { return varint((field << 3) | wire); }

function lenDelim(field, bytes) {
  return [...key(field, 2), ...varint(bytes.length), ...bytes];
}
function strField(field, str) {
  return lenDelim(field, Array.from(new TextEncoder().encode(str)));
}
function varField(field, num) {
  return [...key(field, 0), ...varint(num)];
}
function doubleField(field, num) {
  const buf = new ArrayBuffer(8);
  new DataView(buf).setFloat64(0, num, true); // little-endian
  return [...key(field, 1), ...new Uint8Array(buf)];
}

// SearchRequest { string query=1; int32 max_results=2; Category category=3; }
function encodeSearch(o) {
  let b = [];
  if (o.query) b = b.concat(strField(1, o.query));
  if (o.max_results) b = b.concat(varField(2, o.max_results));
  if (o.category) b = b.concat(varField(3, o.category));
  return new Uint8Array(b);
}

// CreateRequest { sku=1; name=2; double price=3; int32 stock=4; Category cat=5; repeated string tags=6; }
function encodeCreate(o) {
  let b = [];
  if (o.sku) b = b.concat(strField(1, o.sku));
  if (o.name) b = b.concat(strField(2, o.name));
  if (o.price) b = b.concat(doubleField(3, o.price));
  if (o.stock) b = b.concat(varField(4, o.stock));
  if (o.category) b = b.concat(varField(5, o.category));
  (o.tags || []).forEach(t => { b = b.concat(strField(6, t)); });
  return new Uint8Array(b);
}

// GetRequest { int32 id=1; }
function encodeGet(o) { return new Uint8Array(o.id ? varField(1, o.id) : []); }
// ListRequest { int32 limit=1; Category category=2; }
function encodeList(o) {
  let b = [];
  if (o.limit) b = b.concat(varField(1, o.limit));
  if (o.category) b = b.concat(varField(2, o.category));
  return new Uint8Array(b);
}

const ENCODERS = { search: encodeSearch, create: encodeCreate, get: encodeGet, list: encodeList };

function hexdump(bytes) {
  let out = [];
  for (let i = 0; i < bytes.length; i += 16) {
    const chunk = bytes.slice(i, i + 16);
    const hex = Array.from(chunk).map(b => b.toString(16).padStart(2, '0')).join(' ').padEnd(47);
    const asc = Array.from(chunk).map(b => (b >= 0x20 && b < 0x7f) ? String.fromCharCode(b) : '.').join('');
    out.push(i.toString(16).padStart(8, '0') + '  ' + hex + '  |' + asc + '|');
  }
  return out.join('\n');
}

window.PROTO = { ENCODERS, hexdump };
