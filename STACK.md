# WAAP onboarding stack for gRPC

A runnable multi-service app whose whole purpose is to give a WAAP a realistic
place to sit and inspect gRPC traffic. It answers the practical question from
`SECURITY.md`: *how do you actually put a WAAP in front of gRPC when browsers
can't speak gRPC?*


## Configuration (.env)

All host-published ports and the two domains are in `.env` (copy from
`.env.example`). Change any HOST port that collides with your existing hosts;
`docker compose` and `run-stack.sh` both read it.

| var | default | what |
|-----|---------|------|
| `WEB_DOMAIN` | `web.example.com` | browser-facing BFF (hop 1, HTTP/JSON) |
| `GRPC_DOMAIN` | `api-grpc.example.com` | WAAP gRPC hop -> origin (hop 2) |
| `WEB_PORT` | `8000` | BFF web app, host port |
| `WAAP_VIEWER_PORT` | `8090` | WAAP capture viewer, host port |
| `WAAP_GRPC_PORT` | `50051` | self-hosted WAAP gRPC listen, host (local run) |
| `SERVER_GRPC_PORT` | `50052` | origin gRPC, host (public-origin model) |
| `WAAP_MODE` | `observe` | `observe` \| `block` |
| `WAAP_ENDPOINT` / `WAAP_AUTHORITY` | `api-grpc.example.com:443` | cloud WAAP edge (cloud overlay) |

Override inline too: `WEB_PORT=9100 docker compose up -d` or
`WEB_PORT=9100 ./run-stack.sh up`.

## Topology

```
                         HTTP (JSON or protobuf-bytes)        gRPC / HTTP2 / protobuf         gRPC
  ┌─────────┐   POST /api/<rpc>   ┌───────────────────┐   :50051         ┌────────┐   :50052   ┌────────────────┐
  │ Browser │ ──────────────────► │ client container  │ ───────────────► │  WAAP  │ ─────────► │ server         │
  │ web app │ ◄────────────────── │ (BFF: web + gRPC  │ ◄─────────────── │  slot  │ ◄───────── │ container      │
  └─────────┘      JSON result    │  client)          │                  └────────┘            │ (gRPC backend) │
                                  └───────────────────┘                       │                └────────────────┘
     :8000 web app                        :8000                     capture viewer :8090
```

- **Browser** cannot originate native gRPC (no HTTP/2 frame/trailer control from
  `fetch`/XHR). So it talks plain HTTP to the client container.
- **Client container (BFF)** serves the web app and is the gRPC *client*. It
  translates each browser request into a gRPC call. Its gRPC upstream is the
  **WAAP**, not the server.
- **WAAP slot** sits between client and server containers — the correct place
  for a WAAP appliance/product. Here it is a transparent inspecting proxy
  (`services/waap/inspector.py`) that decodes and records the gRPC traffic.
- **Server container** is the real gRPC backend.

This is exactly the "client container translates JSON→gRPC" design from the
brief. The gRPC hop the WAAP inspects is client-container → server.

## The two browser encodings

The web app has an encoding switch:

| mode | browser sends | Content-Type | who serializes protobuf |
|------|---------------|--------------|-------------------------|
| **JSON** | a JS object as JSON | `application/json` | the BFF |
| **protobuf-bytes** | the request message, serialized in-browser | `application/x-protobuf` | the browser (`web/proto.js`, hand-written encoder, no library) |

Either way the **BFF makes the same outbound gRPC call**, so the WAAP sees
identical gRPC traffic. The protobuf-bytes mode demonstrates the "if the browser
supports binary protobuf serialization, use it" path; the JSON mode is the
universal fallback. (Note: this browser-side protobuf is *application-level*
binary, not gRPC-Web — full native gRPC from a browser still requires a proxy
like Envoy for gRPC-Web framing/trailers.)

## Run it

### Local, no Docker

```bash
python3.13 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./run.sh proto                 # ensure stubs exist

./run.sh stack                 # starts server + WAAP + BFF (Ctrl-C to stop)
# in another terminal:
./run.sh attack                # drives benign + malicious traffic
open http://127.0.0.1:${WEB_PORT}     # web app (default 8000)
open http://127.0.0.1:${WAAP_VIEWER_PORT}  # WAAP viewer (default 8090)
./run.sh stack-down            # stop
```

### Docker Compose (containers)

```bash
docker compose up --build
open http://localhost:${WEB_PORT}     # web app
open http://localhost:${WAAP_VIEWER_PORT}  # WAAP viewer
```

Ports: web app `8000`, WAAP viewer `8090`. The gRPC ports (`50051` WAAP,
`50052` server) stay on the internal `grpcnet` bridge — the WAAP is the front
door to the server.

## What the WAAP slot does

`services/waap/inspector.py` is a **placeholder for a real WAAP**. It performs
the full decode pipeline a WAAP needs (documented in `SECURITY.md` §4):

1. Parse HTTP/2 frames (DATA/HEADERS/SETTINGS/…).
2. **Stateful HPACK decode** (`tools/hpack.py`) to resolve `:path` → RPC method,
   including indexed references from the dynamic table on reused connections.
3. Deframe gRPC (strip the 5-byte length prefix per message).
4. Decompress (`grpc-encoding: gzip|deflate`) when the compressed flag is set.
5. Protobuf decode — **schema-aware** (field names, via the compiled `.proto`)
   when the method is known, else **schema-less** (field numbers).
6. Run a demo signature ruleset (SQLi/XSS/path/cmdi) on **decoded field values**.

Outputs:
- **stdout** — live decoded view of every message.
- **`waap_capture.jsonl`** — one JSON record per gRPC message (offline analysis).
- **viewer** — `http://…:8090/` HTML (auto-refresh), `/api` for JSON.

### observe vs block

`WAAP_MODE=observe` (default) records verdicts without altering traffic.
`WAAP_MODE=block` marks offending requests `action: BLOCK` in the capture. Note:
this placeholder relays transparently, so `block` is a **detection verdict**, not
true inline enforcement. Real inline blocking means buffering the message until
inspected and emitting an HTTP/2 `RST_STREAM` / gRPC error on a hit — that is the
job of the actual WAAP product you drop into this slot.

## Onboarding a real WAAP

Replace the `waap` service with the product. Contract:

- **Listen** on `:50051` for plaintext HTTP/2 gRPC from the client container.
- **Forward** to `server:50052`.
- Give it the `.proto` (or a `FileDescriptorSet`, or use server reflection) for
  schema-aware, per-field policy (see `SECURITY.md` §6 option A).

Nothing in the client or server changes — only the middle box.

## TLS termination (future add-on)

Today the client↔WAAP↔server hops are plaintext so inspection is trivial to
demonstrate. Production gRPC is TLS. The planned add-on:

```
client --TLS--> [ WAAP: terminate TLS, inspect cleartext, re-originate TLS ] --TLS--> server
```

The WAAP terminates the client's TLS (needs a server cert the client trusts),
inspects the decrypted gRPC exactly as above, then opens its own TLS connection
to the server. Wiring points already in place:

- `server.py` uses `add_insecure_port`; swap for `add_secure_port` +
  `ssl_server_credentials`.
- `bff.py` uses `grpc.insecure_channel`; swap for `grpc.secure_channel` +
  `ssl_channel_credentials` pointing at the WAAP's cert.
- `inspector.py` proxies raw TCP; add a TLS-terminating socket on the listen
  side and a TLS client socket on the upstream side, decoding in between.

Until then: plaintext, fully working, fully inspectable.

## Files

```
services/
  requirements.txt        runtime deps (grpcio, protobuf)
  Dockerfile.base         shared base (reference)
  server/
    server.py             gRPC backend: Get/List/Stream/Search/CreateProduct
    Dockerfile
  waap/
    inspector.py          the WAAP slot: HTTP2+HPACK+gRPC+protobuf decode + rules + viewer
    Dockerfile
  client/
    bff.py                web server + JSON/protobuf-bytes -> gRPC bridge
    web/
      index.html          the browser web app
      app.js              UI logic, JSON vs protobuf-bytes switch
      proto.js            hand-written browser protobuf encoder (no library)
      style.css
    Dockerfile
tools/
  hpack.py                stateful HPACK decoder (RFC 7541) for :path resolution
  attack.py               benign + malicious traffic generator to exercise the WAAP
docker-compose.yml        the 3-container stack + WAAP viewer
run-stack.sh              local (no-Docker) orchestrator
```

The catalog dataset, `.proto`, and the byte-level analysis tools are shared with
the rest of the repo — see `README.md` and `SECURITY.md`.

## RPCs (attack surface)

| RPC | request | notes |
|-----|---------|-------|
| `GetProduct` | `GetRequest{id}` | numeric |
| `ListProducts` | `ListRequest{limit, category}` | numeric |
| `StreamProducts` | `ListRequest` → stream | server streaming |
| `SearchProducts` | `SearchRequest{query, ...}` | **`query` is user-controlled — primary injection surface** |
| `CreateProduct` | `CreateRequest{sku, name, ...}` | **`sku`/`name`/`tags` user-controlled** |

## Production exposure — what is public vs internal

| container | role | published? | maps to public IP + domain? |
|-----------|------|------------|------------------------------|
| **client** (BFF) | browser entry point / web app | **yes — :80 (:443 with TLS)** | **YES. The domain resolves here.** |
| **waap** | inspection, gRPC front door to backend | gRPC port **internal only**; viewer bound to `127.0.0.1` | no (ops-only, via SSH tunnel) |
| **server** | **backend origin** | **no published ports** | no (internal `grpcnet` only) |

- **Public / client-reachable = the `client` (BFF) container.** Point your domain
  A/AAAA record at the host public IP; it resolves to this container.
- **Backend origin in the WAAP = the `server` container** (`SERVER_HOST_UP=server`,
  `SERVER_PORT_UP=50052`). The WAAP forwards inspected traffic there.
- The gRPC path (`client → waap:50051 → server:50052`) never leaves the internal
  bridge. Only the BFF's HTTP is exposed.

### Make it work publicly

```bash
# 1. Build + run with the production overlay:
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

# 2. DNS: point your domain at the host public IP
#    A    catalog.example.com    ->  <host public IP>

# 3. Firewall: allow only 80/443 inbound. Keep 50051/50052/8090 closed.

# 4. Reach the WAAP viewer without exposing it:
#    ssh -L 8090:127.0.0.1:8090 user@host   then open http://127.0.0.1:8090
```

TLS: terminate at the client/BFF (reverse proxy such as Caddy/Traefik in front,
or the future WAAP TLS add-on). Enable the `443:8443` mapping once certs are
wired. Backend hops (client→waap→server) get TLS in the same add-on; see the TLS
section above.

## Cloud WAAP (hosted, e.g. Cloudflare / Imperva / Akamai / AWS)

A cloud WAAP is a **hosted reverse proxy at the provider's edge**. You do NOT run
it as a container and it does NOT run on the client. You route traffic *through*
it with DNS + an origin setting. It inspects **in transit at the edge**, then
forwards to your origin.

### Where does it inspect? Not the client — the edge.

The browser cannot speak gRPC, so there are two separate hops, and you choose
which one the cloud WAAP guards:

```
          hop 1 (HTTP/JSON)                 hop 2 (gRPC/HTTP2/protobuf)
 Browser ───────────────► client(BFF) ───────────────────────────► server
                                        this hop is what you want inspected
```

- **To inspect the gRPC** (the point of this project), the cloud WAAP must sit on
  **hop 2**. The BFF sends its gRPC to the WAAP's edge hostname; the WAAP
  forwards to the server. The server is the WAAP **origin**.
- Hop 1 (browser→BFF) is ordinary HTTPS/JSON; a cloud WAAP can also guard it, but
  that does not inspect any gRPC.

**So: client-side inspection is not how it works. The WAAP inspects at the cloud
edge, and you point the gRPC client at it.**

### Data path

```
Browser --HTTPS--> client(BFF) --gRPC over TLS--> api-grpc.example.com  --gRPC--> server
                                                  (CLOUD WAAP edge)  (origin, re-originated)
```

### Which container is which, for the cloud WAAP

| container | cloud role |
|-----------|-----------|
| **server** | **origin / backend** the cloud WAAP forwards inspected gRPC to |
| **client** (BFF) | the gRPC **client**; its upstream is the WAAP edge hostname, not the server |
| ~~waap~~ | **removed** — the hosted cloud WAAP replaces the self-hosted proxy |

### Routing steps

1. **DNS.** Create a hostname for the gRPC entry and put it behind the WAAP:
   `api-grpc.example.com` → (CNAME to the WAAP edge, or the WAAP is your DNS and
   proxies it). The web app keeps its own name, e.g. `web.example.com` → BFF.
2. **WAAP origin.** In the WAAP dashboard set the origin/backend for
   `api-grpc.example.com` to your server:
   - **Public origin:** publish server gRPC on a public IP/host and firewall it
     to the WAAP's egress IP ranges only. (`docker-compose.cloud.yml` publishes
     `50052` for this model — lock it down.)
   - **Private origin (preferred):** use the WAAP's connector/tunnel (Cloudflare
     Tunnel, Azure Private Link, etc.) so the server needs no public port.
3. **Enable gRPC/HTTP2 inspection** on that hostname in the WAAP (must support
   end-to-end HTTP/2; some require it toggled on).
4. **Repoint the BFF** at the WAAP edge:
   ```bash
   WAAP_ENDPOINT=api-grpc.example.com:443 \
   docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --build
   ```
   This sets `GRPC_TARGET=api-grpc.example.com:443` and `GRPC_TLS=1`. If the WAAP
   routes by Host/SNI, also pass `WAAP_AUTHORITY=api-grpc.example.com`.
5. **TLS.** The cloud WAAP terminates TLS at the edge (that is how it can inspect),
   presents a cert for `api-grpc.example.com`, and re-originates to the server
   (plaintext behind a private tunnel, or TLS to a public origin). This is the
   SSL-termination piece — now done by the cloud WAAP, not your container.

### Gotchas

- The gRPC now leaves your network to reach the cloud edge and comes back to the
  origin — extra latency and a hard requirement that the WAAP does true HTTP/2
  (not HTTP/1.1 downgrade, which breaks gRPC).
- gRPC **streaming** and **trailers** must be preserved by the WAAP; verify the
  provider supports them.
- The self-hosted `waap` inspector in this repo stays useful as a **local
  pre-prod test** of exactly what a cloud WAAP should catch — run it inline
  (base compose) in staging, then move to the cloud WAAP in prod.
