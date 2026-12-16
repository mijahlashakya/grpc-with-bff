"""REST client. Prints exactly what came back off the socket."""
import json
import os
import sys
import urllib.request

PORT = os.environ.get("REST_TARGET_PORT", "8080")
path = sys.argv[1] if len(sys.argv) > 1 else "/products"
url = f"http://127.0.0.1:{PORT}{path}"

with urllib.request.urlopen(url) as r:
    raw = r.read()

print(f"GET {url}")
print(f"HTTP {r.status}  Content-Type: {r.headers.get('Content-Type')}")
print(f"body bytes on the wire: {len(raw)}")
print("-" * 70)
print(raw.decode())
print("-" * 70)
data = json.loads(raw)
if isinstance(data, dict) and "products" in data:
    print(f"application parsed {data['total']} products; "
          f"first name = {data['products'][0]['name']!r}")
else:
    print(f"application parsed product {data['id']}: {data['name']!r} @ {data['price']}")
