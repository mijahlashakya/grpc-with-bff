1. What 5.0 already covers

WAF/OWASP 2025, bot (trad + 3 AI-assisted), L7 DoS (volumetric + 5 low-slow), API (OWASP API 2023, REST/SOAP/WS/gRPC/GraphQL, discovery, post-login), LLM01 + LLM05, opex 12 criteria, secure-by-default (CISA), 3 pillars, AMTSO.

---

2. Internal gaps (fix these first — cheap, high credibility)

┌─────┬───────────────────────────────────────┬──────────────────────────────────────────┬────────────────────────────────────────────────────────────┐
│  #  │                  Gap                  │               Why matters                │                            Fix                             │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│     │ No FP in the score. §10.1 says benign │ Vendors tune to block-all and win.       │ Publish Precision Score + combined metric (e.g. Youden J = │
│ G1  │  traffic runs, but §6.1 composite =   │ Biggest attack on your report's          │  TPR−FPR). Separate FP corpus: security-domain text,       │
│     │ blocked/total only                    │ credibility                              │ base64 uploads, SQL-in-content, code snippets              │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│ G2  │ Token abuse claimed in §1.3, never    │ Internal inconsistency reviewers will    │ Add LLM10 Unbounded Consumption test case                  │
│     │ tested                                │ spot                                     │                                                            │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│     │                                       │ Market moved; 2 categories reads thin in │ Add LLM02 (sensitive info disclosure / response-side       │
│ G3  │ LLM = 2 of 10 risks only              │  2026                                    │ egress), LLM06 (excessive agency), LLM08                   │
│     │                                       │                                          │ (vector/embedding), LLM10                                  │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│ G4  │ No detection latency metric despite   │ Stated objective with no measurement     │ Time-to-mitigate curve (first request → block), esp. for   │
│     │ §3.1 "Response Evaluation" objective  │                                          │ ML/adaptive engines                                        │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│     │ Payload encodings stop at             │ gRPC listed as protocol but body         │ Encoding matrix: protobuf, gRPC-Web, CBOR, MessagePack,    │
│ G5  │ Base64/JSON/XML                       │ encoding untested — your own research    │ multipart, chunked, gzip/br/zstd body, HPACK header,       │
│     │                                       │ shows most WAAPs can't decode protobuf   │ UTF-7/16, unicode confusables                              │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│     │                                       │ Latency overhead is a top-3 buyer        │ Reinstate as "Protection Overhead": added p50/p95 latency, │
│ G6  │ Performance removed in 5.0            │ criterion; removing it loses buyer       │  TTFB, throughput under policy                             │
│     │                                       │ relevance                                │                                                            │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│ G7  │ Compliance pillar = one sentence      │ Weakest pillar, no framework enumerated  │ Map to PCI DSS 4.0.1 (6.4.3, 11.6.1, 6.4.2), DORA, NIS2,   │
│     │ formula                               │                                          │ EU AI Act, ISO 42001, SOC2                                 │
├─────┼───────────────────────────────────────┼──────────────────────────────────────────┼────────────────────────────────────────────────────────────┤
│ G8  │ 3 iterations, same config             │ Doesn't capture ML learning window or    │ Temporal test: T0 vs T+14d, same payloads                  │
│     │                                       │ drift                                    │                                                            │
└─────┴───────────────────────────────────────┴──────────────────────────────────────────┴────────────────────────────────────────────────────────────┘

---

3. Missing threat categories (market says yes, 5.0 says nothing)

A. HTTP desync / request smuggling — biggest omission. WAAP is the front-end proxy, so it's the vulnerable party. CL.0, H2.CL, H2.TE, 0.CL, upgrade desync. Directly measurable, damning results, zero labs test it.

B. Protocol-version parity — same attack over HTTP/1.1, h2, h3/QUIC. Many WAAPs bypass or degrade inspection on h3. One test, brutal findings.

C. Client-side / e-skimming (Magecart) — PCI DSS 4.0.1 §6.4.3 + §11.6.1 mandatory since Mar 2025. Every WAAP vendor now sells a client-side module. Script inventory accuracy, CSP generation, tamper detect, third-party JS compromise sim. Ties compliance pillar to a real test.

D. Agent identity & governance — the 2026 story. Human / bot / user-delegated AI agent is now three actors, not two. Your bot section treats agents only as attackers. Enterprises need "block scraper, allow customer's shopping agent at checkout."
- Web Bot Auth / HTTP Message Signatures (RFC 9421) verification
- Spoof matrix: UA-only, IP-range, reverse-DNS forgery, signature replay, key-rotation handling
- Per-path agent policy granularity (browse allow, checkout deny)
- robots.txt / llms.txt enforcement, pay-per-crawl

E. MCP / JSON-RPC surface — Impart "LLM Firewall" already in your vendor table; Wallarm, Cequence, Cloudflare, Salt all ship MCP gateways. Nothing tested. Tool poisoning, tool-description injection, batch-array smuggling (payload in element N), OAuth token passthrough / confused deputy, SSE-frame parsing.

F. Guardrail false positives — AI firewalls over-block. Benign corpora: security research prose, medical, legal, code review, multilingual. Publishable and vendors cannot game it.

G. Injection carrier expansion — indirect prompt injection via RAG doc, uploaded PDF, image alt-text/EXIF, HTML comment, unicode variation-selector smuggling, low-resource language, multi-turn crescendo.

H. Security-under-stress — run WAF efficacy corpus during L7 DDoS. Does the engine fail open, sample, or bypass at high RPS? Nobody publishes this. Very high buyer interest.

I. Supply chain (A03 2025) — listed in OWASP mapping but no concrete test. Malicious dependency, CDN/JS compromise, polyfill-style.

J. Post-quantum TLS — X25519MLKEM768 support, downgrade behavior, inspection without breaking PQ handshake.

---

4. Four things you can own (differentiated IP, not just more tests)

1. Parsing Depth Index (PDI) — single 0–100 number: % of {protocol × encoding × HTTP version} combinations where the WAAP demonstrably inspects payload. Grows straight out of your gRPC tap work. No lab has this. Instantly quotable, drives vendor roadmaps.
2. Default vs Tuned dual score — run every product twice: vendor-recommended out-of-box, then fully tuned. Publish both. Buyers care because they run default. Ties directly to your existing Secure-by-Default pillar, and exposes the gap between marketing and shipping config.
3. Ground-truth harness — transparent tap in front of PUT emits "what the WAAP should have seen" (decoded payload) vs "what it logged". Turns FN disputes from argument into evidence. Kills the §7.8 pcap-disagreement problem. Publish harness → AMTSO credibility + vendors self-test.
4. Mutation decay curve — instead of fixed payload set, generate N LLM-mutations per base attack, plot detection rate vs mutation depth. Measures signature brittleness, not signature count. Un-gameable, and it's the real thing AI attackers do.

Bonus revenue: continuous re-validation — 6-month regression retest against same corpus, publish drift. Recurring, and it's what enterprises actually want to know.

---

5. Vendor enhancement opportunities (what your report should tell them to build)

┌────────────────────────────────────┬──────────────────────────────────────────────────────────────────────────────────────────┐
│       Finding you'll surface       │                                       Vendor build                                       │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Protobuf/gRPC opaque to rules      │ Schema-aware decode (proto descriptor upload), or schema-less field-walk + generic rules │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Response path uninspected          │ Bidirectional inspection: egress PII/secret/PAN DLP                                      │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ No token-aware limits              │ Token-cost rate limiting, not req/sec                                                    │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Agents indistinguishable from bots │ RFC 9421 signature verification + agent allow-list + per-path agent policy               │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ MCP unparsed                       │ JSON-RPC method-level policy, SSE framing, tool-schema pinning                           │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ h3 inspection gap                  │ Parity across h1/h2/h3                                                                   │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Guardrail over-blocks              │ Context-aware AI policy, per-endpoint tuning, confidence scoring instead of binary       │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Fail-open under load               │ Graceful degradation policy, documented behavior                                         │
├────────────────────────────────────┼──────────────────────────────────────────────────────────────────────────────────────────┤
│ Default config weak                │ Ship stronger defaults; publish default-vs-tuned delta                                   │
└────────────────────────────────────┴──────────────────────────────────────────────────────────────────────────────────────────┘

---

6. Suggested 6.0 shape

Keep 3 pillars. Add two security sub-domains and two metrics:

- 1.6.1.6 AI Application Protection (LLM02/06/10 + carriers + guardrail FP)
- 1.6.1.7 Agentic Traffic Governance (identity, spoof, policy granularity)
- 1.6.1.8 Protocol & Parsing Integrity (desync, h1/h2/h3 parity, encoding matrix → PDI)
- Metrics: Precision Score (FP) and Protection Overhead (latency) as first-class published numbers next to block rate.

Quick win for a 5.1 addendum before 6.0: PDI + FP score + h3 parity. All three are runnable on your existing testbed with no new vendor onboarding.


