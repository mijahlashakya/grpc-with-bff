# Configuring F5 Distributed Cloud (XC) WAAP for gRPC/protobuf

F5's cloud WAAP is **F5 Distributed Cloud (XC)**. The inspection point is an
**HTTP Load Balancer (LB)** object with an **App Firewall (WAF)** attached; it
forwards to an **Origin Pool**. gRPC is just HTTP/2 + protobuf, so the whole job
is: make the LB speak HTTP/2 end-to-end and forward to your server.

## First: fix the mental model

Your statement:
> client server in front of waap, origin behind waap; client initiates traffic
> to the **origin** server on a public IP / public domain.

Two parts right, one wrong:

- ✅ Origin (your gRPC server) sits **behind** the WAAP.
- ✅ The client (your BFF) sits **in front** and initiates the traffic.
- ❌ The client does **NOT** connect to the *origin's* public IP/domain. It
  connects to the **WAAP's** public domain. That domain lives on the **F5 XC
  HTTP Load Balancer**, not on your origin.

The **public domain belongs to the LB (F5 XC edge)**. DNS for it points at F5 XC.
The **origin does not need to be public at all** if you use a Customer Edge site
(private connectivity). It only needs a public endpoint if you deliberately pick
the "Public DNS name / Public IP of origin" pool type — and then you firewall it
to F5's source ranges.

Corrected path:

```
 BFF (client)  --gRPC over TLS-->  api-grpc.example.com          -->  Origin Pool (your server)
                                   (DNS -> F5 XC edge = LB VIP)     50052, HTTP/2
                                   [ F5 XC WAAP inspects here ]
```

- `api-grpc.example.com` is configured **on the F5 XC HTTP LB**.
- Origin pool member = your server. It is reached only by F5 XC, never directly
  by the client.

## Map to the containers in this repo

| repo container | F5 XC role |
|----------------|-----------|
| **server** (`:50052`) | **Origin Pool member** (the backend/origin behind the WAAP) |
| **client / BFF** | the gRPC client; `GRPC_TARGET = api-grpc.example.com:443`, `GRPC_TLS=1` |
| self-hosted `waap` | **removed** — F5 XC HTTP LB + App Firewall replaces it |

You already have this wiring: `docker-compose.cloud.yml` sets the BFF to point at
`${WAAP_ENDPOINT}` over TLS and drops the local `waap`.

---

## Configuration guide (F5 XC Console)

### Prereqs
- An F5 XC tenant.
- A domain you control, e.g. `example.com`, with the ability to add DNS records
  (or delegate a subdomain to F5 XC).
- Your gRPC server reachable by F5 XC — via a **Customer Edge (CE) site**
  (private, preferred) **or** a public origin endpoint (locked down by firewall).

### Step 1 — Origin Pool (your server)

Console → **Multi-Cloud App Connect → Manage → Load Balancers → Origin Pools →
Add Origin Pool**.

- **Name:** `catalog-grpc-origin`
- **Origin Servers → Add Item → Select Type:**
  - **Private origin (preferred):** *"IP address / DNS name of Origin Server on
    given Sites"* or *"K8s Service Name of Origin Server on given Sites"*, then
    pick your **CE site** and network (Inside/Outside). Origin needs **no public
    IP**.
  - **Public origin:** *"Public DNS Name of Origin Server"* (min DNS TTL 900s) or
    *"Public IP of Origin Server"*. Use this only if the server is intentionally
    public; then firewall it to F5 XC egress ranges.
- **Port:** `50052` (your server's gRPC port).
- **TLS to origin (Origin Servers TLS):**
  - Off if the origin is plaintext behind a CE tunnel (fine for this repo today).
  - On if the origin serves TLS (the future TLS add-on).
- **Other Settings → HTTP Protocol Configuration → HTTP/2.**
  This is the critical gRPC toggle: the pool must talk **HTTP/2 to the origin**.
  Note F5 documents enabling **HTTP/2 to origin via the API/`vesctl`** (GUI may
  show it only for TLS pools) — see Step 6.
- **Health check:** optional; a gRPC health check or a simple TCP check on 50052.

Save.

### Step 2 — App Firewall (WAF) policy

Console → **Web App & API Protection → Manage → App Firewall → Add App Firewall**.

- **Name:** `catalog-waf`
- **Enforcement Mode:** start in **Monitoring** (observe, like our local
  observe mode), switch to **Blocking** after tuning.
- Keep default signature sets; add gRPC/API-appropriate exclusions later.

Save. (Attached to the LB in Step 3.)

### Step 3 — HTTP Load Balancer (the WAAP front door)

Console → **Multi-Cloud App Connect → Manage → Load Balancers → HTTP Load
Balancers → Add HTTP Load Balancer**.

- **Name:** `catalog-grpc-lb`
- **Domains:** `api-grpc.example.com`
- **Load Balancer Type:** **HTTPS with Automatic Certificate** (F5 provisions a
  managed cert for `api-grpc.example.com`) — or HTTPS with a custom cert you upload.
  - HTTPS is required: **frontend HTTP/2 is negotiated via ALPN during the TLS
    handshake and is enabled by default on an HTTPS LB.** (Plain-HTTP LB cannot
    do ALPN, so use HTTPS.)
- **Origins:** Add Item → select `catalog-grpc-origin` (from Step 1).
- **Web Application Firewall:** enable → select `catalog-waf` (from Step 2).
- **(Optional) API Protection:** enable and, if you have it, upload the service's
  API definition. For gRPC, F5's API protection / API discovery works on the
  HTTP/2 API surface; attach an OpenAPI/gRPC schema where supported to get
  per-method validation (the F5 analogue of the schema-aware decode in this
  repo).
- **VIP Advertisement:** **Internet** (public), or specific sites for internal.

Save & Exit. Wait for status **VIRTUAL_HOST_READY** and a valid certificate.

### Step 4 — DNS

Point the LB's domain at F5 XC. The Console shows the exact target for your
tenant; typically one of:

- **CNAME** `api-grpc.example.com` → the F5 XC–provided host (e.g.
  `<tenant>...ac.vh.ves.io`), **or**
- **Delegate** the subdomain's NS to F5 XC (needed for auto-cert on some setups),
  **or**
- **A/AAAA** to the advertised anycast VIP if you were assigned one.

For **HTTPS-Automatic-Certificate**, F5 also needs to validate the domain
(DNS/HTTP challenge) — follow the Console's cert-status instructions.

### Step 5 — Point the client (BFF) at the WAAP

```bash
WAAP_ENDPOINT=api-grpc.example.com:443 \
WAAP_AUTHORITY=api-grpc.example.com \
docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --build
```

This sets `GRPC_TARGET=api-grpc.example.com:443`, `GRPC_TLS=1`. The BFF now does gRPC
over TLS to the F5 XC edge; F5 terminates TLS, inspects, forwards to your origin.

### Step 6 — Ensure HTTP/2 **to origin** (API, if GUI lacks it)

F5 documents enabling HTTP/2 to the origin via API. On the origin pool object set
the HTTP/2 options block, e.g. with `vesctl` or the REST API
(`ves.io.schema.views.http_loadbalancer` / origin pool schema). Conceptually:

```yaml
# origin pool spec excerpt
http2_options:
  enabled: true
# and on the LB, HTTP/2 frontend is on by default for HTTPS (ALPN).
```

Confirm with F5 docs for your tenant version; the GUI is catching up to this.

---

## Origin exposure — the choice you must make

| model | origin has public IP? | how F5 reaches it | when |
|-------|-----------------------|-------------------|------|
| **Customer Edge site (private origin)** | **No** | F5 CE connector/tunnel from your network to XC | **preferred** — origin never exposed |
| **Public origin (DNS name / IP)** | **Yes** | direct over internet | only if origin is meant to be public; **firewall to F5 XC source IPs** |

If you go public-origin, restrict inbound `50052` to F5 XC's published egress
ranges; otherwise anyone can bypass the WAAP by hitting the origin directly —
which defeats the WAAP.

## gRPC-specific gotchas on F5 XC

- **HTTP/2 must be end-to-end.** Frontend HTTP/2 = default on an HTTPS LB (ALPN);
  backend HTTP/2 = the origin-pool HTTP/2 setting. If either downgrades to
  HTTP/1.1, gRPC breaks.
- **HTTPS LB is mandatory** for gRPC (ALPN needs TLS). A plain-HTTP LB will not
  negotiate h2.
- **Streaming + trailers:** gRPC carries status in HTTP/2 trailers and uses long
  streams; XC's HTTP/2 proxy handles these, but test your streaming RPC
  (`StreamProducts`) explicitly.
- **Connection reuse:** XC reuses upstream connections by default; fine for gRPC.
  Only disable if you see cross-request bleed.
- **WAF tuning:** run App Firewall in **Monitoring** first, review events, then
  move to **Blocking** — same observe→block progression as the local inspector.

## Validate

1. `dig api-grpc.example.com` resolves to F5 XC; cert status is valid in Console.
2. From the BFF host: `grpcurl api-grpc.example.com:443 list` (or drive the web app)
   returns catalog data → path works through the WAAP.
3. Send an attack (this repo's `tools/attack.py` pointed at the BFF) → see the
   hit in **XC Console → App Firewall → Security Events / Requests**.
4. Confirm the origin is **not** reachable directly from the internet (public-
   origin model: only from F5 ranges; CE model: not at all).

## Sources
- F5 XC — Create HTTP Load Balancer
- F5 XC — Create Origin Pools
- F5 XC — Configure HTTP/2 Support
- F5 XC — Setting Up API Protection

---

## Two domains, two hops — where the client server lives

A common confusion: "if the domain points at the WAAP, where did the client
server go?" It did not go anywhere. There are **two domains and two hops**, and
only the gRPC one points at the WAAP.

```
 Browser ──HTTPS/JSON──►  web.example.com    ──gRPC/TLS──►  api-grpc.example.com  ──►  origin
                          (client / BFF)                    (F5 XC WAAP)          (server)
   hop 1: NOT gRPC                                hop 2: gRPC / protobuf / HPACK
```

| domain | DNS points at | protocol on this hop | who is the client |
|--------|---------------|----------------------|-------------------|
| `web.example.com` | **the BFF** (client server) | HTTPS + JSON | the browser |
| `api-grpc.example.com` | **F5 XC WAAP** | gRPC / HTTP2 / protobuf | **the BFF** |

- The BFF is **both** a server (to the browser, hop 1) **and** a gRPC client (to
  the WAAP, hop 2). Pointing `api-grpc.example.com` at the WAAP does not remove it —
  only the gRPC domain moves; the app domain still resolves to the BFF.
- The origin (`server`) sits behind the WAAP and is reached only by F5 XC.

### Does the browser do gRPC / protobuf / HPACK?

- **Native gRPC from a browser: not possible.** `fetch`/XHR expose no control
  over HTTP/2 frames or trailers, which gRPC needs. This is exactly why the BFF
  exists.
- **HPACK:** the browser's HTTP/2 stack does HPACK automatically for *all* its
  HTTPS/2 requests — but that compresses **ordinary HTTP headers**, not gRPC. The
  gRPC HPACK that carries `:path=/catalog.Catalog/SearchProducts` happens on the
  **BFF→WAAP** hop, emitted by the BFF's grpc library.
- **protobuf:** the browser serializes protobuf only if JS code does it explicitly
  (this repo's `web/proto.js` demonstrates that). Even then it is app-level bytes
  or **gRPC-Web**, never native gRPC framing.

So on hop 1 there is no gRPC at all; on hop 2 the BFF produces the
gRPC/protobuf/HPACK that the WAAP inspects.

## Alternative: drop the BFF with gRPC-Web (different design)

If you truly want the **browser** to originate protobuf and have the WAAP inspect
it directly, the only browser-viable option is **gRPC-Web**, which is *not* native
gRPC and requires a translator:

```
 Browser (gRPC-Web JS lib) ──h2/TLS──► api-grpc.example.com ──► gRPC-Web↔gRPC translator ──► origin
   serializes protobuf,                 (F5 XC WAAP)          (Envoy sidecar, or an
   browser h2 stack does HPACK                                origin that speaks gRPC-Web)
```

- Browser JS uses a protobuf + gRPC-Web **library** to build the message; the
  browser's h2 stack handles HPACK.
- gRPC-Web frames differ from native gRPC (trailers are sent in the body), so
  **something must translate gRPC-Web ↔ gRPC** — typically an Envoy
  `grpc_web` filter as a sidecar in front of the origin, or an origin that
  natively accepts gRPC-Web.
- F5 XC then inspects gRPC-Web at the edge. More moving parts, and the WAAP sees
  gRPC-Web (not native gRPC) framing.

**Recommendation:** keep the BFF. It gives a clean **native-gRPC** hop
(`BFF → WAAP → origin`) for the WAAP to inspect, with no translator, and the
browser stays on simple HTTPS/JSON. Only go gRPC-Web if a business reason forces
browser-originated protobuf.

## Docker environment for the two-domain model

`docker-compose.cloud.yml` matches this exactly:

```bash
WEB_DOMAIN=web.example.com \
WAAP_ENDPOINT=api-grpc.example.com:443 \
WAAP_AUTHORITY=api-grpc.example.com \
docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --build
```

- **`client` (BFF):** published on `:80` → `web.example.com` (hop 1). Its
  `GRPC_TARGET=api-grpc.example.com:443`, `GRPC_TLS=1` (hop 2, to the WAAP).
- **`server` (origin):** behind the WAAP. Public-origin model publishes `:50052`
  (firewall to F5 ranges); **for a private origin via an F5 Customer Edge site,
  delete the published port** so it has no public exposure.
- **`waap`:** not present — the F5 XC cloud WAAP replaces it.

DNS: `web.example.com` → the BFF host; `api-grpc.example.com` → F5 XC (per Step 4).
