# Deployment guide — gRPC/protobuf app behind F5 Distributed Cloud (XC) WAAP

Consolidated runbook. For the deeper "why", see `SECURITY.md` (wire format),
`STACK.md` (the stack), and `F5-XC-WAAP.md` (F5 field-by-field detail).

---

## 1. What this deploys

Three roles. The self-hosted `waap` container is for dev/staging only; in
production **F5 XC replaces it**.

```
                         ┌──────────────────────────── your infra ───────────────────────────┐
                         │                                                                     │
  Browser ─HTTPS/JSON──► │  client (BFF)  ─gRPC/TLS──►  [ F5 XC WAAP ]  ─gRPC──►  server       │
  web.example.com        │  web.example.com            api-grpc.example.com       (origin)     │
                         │  public, HTTP/JSON          public domain on the LB    internal     │
                         │  (the client server)        (inspection happens here)  no public IP │
                         └─────────────────────────────────────────────────────────────────────┘

   hop 1: browser ↔ BFF          hop 2: BFF ↔ F5 XC ↔ origin
   NOT gRPC, plain JSON          gRPC/protobuf/HTTP2 — INSPECTED
```

| role | container | domain | public? | protocol |
|------|-----------|--------|---------|----------|
| client server (BFF) | `client` | `web.example.com` | yes (browser entry) | HTTPS + JSON |
| WAAP | *(F5 XC, hosted)* | `api-grpc.example.com` | yes (LB VIP) | gRPC / HTTP2 |
| origin | `server` | — (behind WAAP) | no | gRPC / HTTP2 |

**Key facts (do not get these backwards):**
- The **BFF stays**. It is a server to the browser *and* the gRPC client to the WAAP.
- Browsers **cannot** speak native gRPC — that is why the BFF exists.
- `api-grpc.example.com` is the **F5 XC LB domain**, not the origin's. The origin
  is only reached *by F5 XC*.
- Only **hop 2** carries gRPC and is what the WAAP inspects.

---

## 2. Prerequisites

- Docker + Docker Compose on the host that runs `client` and `server`.
- An F5 XC tenant.
- A domain you control (`example.com`) with DNS access.
- Origin reachability for F5 XC — one of:
  - **Customer Edge (CE) site** → private origin, no public IP (**preferred**), or
  - **Public origin** → server published + firewalled to F5 XC source ranges.

---

## 3. Configuration (`.env`)

Copy and edit. Every host port + domain lives here; change any that collides.

```bash
cp .env.example .env
```

| var | default | meaning |
|-----|---------|---------|
| `WEB_DOMAIN` | `web.example.com` | browser-facing BFF |
| `GRPC_DOMAIN` | `api-grpc.example.com` | F5 XC LB (gRPC hop → origin) |
| `WEB_PORT` | `8000` | BFF web app host port |
| `SERVER_GRPC_PORT` | `50052` | origin gRPC host port (public-origin only) |
| `WAAP_ENDPOINT` | `api-grpc.example.com:443` | BFF's gRPC upstream = the F5 XC edge |
| `WAAP_AUTHORITY` | `api-grpc.example.com` | SNI/authority the LB routes on |

---

## 4. Deploy the app containers

Run the BFF (public) and the origin (behind the WAAP). No local `waap` in cloud
mode — F5 XC is the WAAP.

```bash
docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --build
```

Result:
- `client` published on `:80` → serves `web.example.com`; its gRPC upstream is
  `WAAP_ENDPOINT` over TLS.
- `server` is the origin.
  - **Public-origin:** it publishes `SERVER_GRPC_PORT` (50052) — firewall it to
    F5 XC ranges.
  - **Private-origin (CE):** delete the `server` `ports:` mapping so it has no
    public port; the CE connector reaches it internally.

---

## 5. Configure F5 XC (Console)

Full field detail in `F5-XC-WAAP.md`. Sequence:

1. **Origin Pool** (`Multi-Cloud App Connect → Origin Pools → Add`)
   - Origin server: your `server`.
     - Private: *IP/DNS on given Sites* / *K8s Service on given Sites* → pick CE site.
     - Public: *Public DNS Name/IP of Origin Server*.
   - Port: `50052` (`SERVER_PORT`).
   - **Other Settings → HTTP Protocol Configuration → HTTP/2** (mandatory for gRPC).
2. **App Firewall** (`Web App & API Protection → App Firewall → Add`)
   - Mode **Monitoring** first (tune, then switch to **Blocking**).
3. **HTTP Load Balancer** (`Load Balancers → HTTP Load Balancers → Add`)
   - Domain: `api-grpc.example.com`.
   - Type: **HTTPS with Automatic Certificate** (HTTPS required — frontend HTTP/2
     is ALPN-negotiated, on by default).
   - Origins: the pool from step 1.
   - Web Application Firewall: the policy from step 2.
   - (Optional) API Protection: attach the schema for per-method validation.
   - VIP Advertisement: **Internet**.
   - Save → wait for **VIRTUAL_HOST_READY** + valid cert.
4. **HTTP/2 to origin** — if the GUI didn't expose it, set `http2_options.enabled`
   on the origin pool via API/`vesctl`.

---

## 6. DNS

Two records:

| record | target |
|--------|--------|
| `web.example.com` | your host public IP (the `client`/BFF) |
| `api-grpc.example.com` | F5 XC (CNAME to the tenant host shown in Console, or NS delegation) |

For HTTPS-Automatic-Certificate, complete F5's domain-validation challenge.

---

## 7. Validate

```bash
# path resolves through the WAAP:
grpcurl api-grpc.example.com:443 list        # or drive the web app at web.example.com

# attack traffic (from the repo) — then check F5 XC Console:
BFF=http://web.example.com ./.venv/bin/python tools/attack.py
#   XC Console → App Firewall → Security Events   → see SQLi/XSS/path hits

# origin must NOT be reachable directly:
#   public-origin: only from F5 ranges;   private-origin(CE): not at all
```

Checklist:
- [ ] `dig api-grpc.example.com` → F5 XC; LB cert valid.
- [ ] Web app at `web.example.com` returns catalog data (path works end-to-end).
- [ ] Attacks appear in XC Security Events.
- [ ] HTTP/2 negotiated on both hops (no HTTP/1.1 downgrade — breaks gRPC).
- [ ] Streaming RPC (`StreamProducts`) works through the WAAP.
- [ ] Origin has no direct public reachability.

---

## 8. Dev/staging without F5 (self-hosted WAAP)

Same code, the local inspector standing in for F5 XC — validate exactly what F5
should catch before go-live:

```bash
docker compose up -d --build         # includes the self-hosted waap
./run.sh attack                      # or: BFF=http://127.0.0.1:${WEB_PORT} python tools/attack.py
# web app:    http://127.0.0.1:${WEB_PORT}
# WAAP viewer http://127.0.0.1:${WAAP_VIEWER_PORT}
```

---

## 9. Rollback / teardown

```bash
docker compose down                                  # dev
docker compose -f docker-compose.yml -f docker-compose.cloud.yml down   # cloud mode
# In F5 XC: disable the LB or set App Firewall to Monitoring to stop blocking.
```

## 10. TLS end-to-end (future)

Today: browser→BFF is HTTPS (terminate at BFF/reverse proxy); BFF→F5 is TLS
(F5 terminates + inspects); F5→origin is plaintext (private CE) or TLS. To make
F5→origin TLS, enable Origin TLS on the pool and serve TLS from `server`
(`add_secure_port`), and set the BFF origin cert trust. Wiring points are noted
in `bff.py`, `server.py`, and `STACK.md`.
