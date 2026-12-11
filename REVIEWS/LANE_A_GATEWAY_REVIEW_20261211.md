# Lane A Gateway + OAuth Independent Review

- Review date: 2026-12-11
- Claimed delivery ref: `607e0e60df2eddd2ad68b483b34833787b66e242`
- Report: `parallel/LANE_A_GATEWAY_REPORT.md`, blob `eeabe67551a0745095bd9ca620f8d0f655ae8db4`
- Reported implementation SHA: `c985a1d5f89cd5691dd97a466e8771a454ac8c50`
- Verdict: **REVISE — implementation source is not available at the declared fixed review baseline, so the Gateway/OAuth claims cannot be independently verified.**

## 1. What was verified

The delivery report describes:
- A FastAPI MCP-over-HTTP skeleton with seven named tools and Hub `/chatgpt/v1/*` mapping.
- OAuth 2.1 authorization-code + PKCE S256, Protected Resource / AS discovery, resource validation, principal mapping, revocation/expiry and wrong-audience rejection.
- ADMIN token rejection, allowlist rejection, minimal ChatGPT service identity, per-tool timeout/rate limit/correlation ID, base64+SHA256 download.
- Three tests reported passing against a mock Hub.
- Explicitly incomplete items: in-memory OAuth code/token storage, no refresh strategy or real consent page, no streaming SSE long connection, no MCP Inspector validation, no actual ChatGPT platform connection. No platform registration, Tunnel creation, real identity issuance or production change is claimed.

These are report statements, not independently established implementation facts.

## 2. Blocking issue A-REV1 — source snapshot absent / fixed SHA mismatch

At the declared delivery ref, `parallel/LANE_A_GATEWAY_REPORT.md` is readable, but the reported source files cannot be fetched from the delivery repository:
- `impl-snapshot/app/gateway.py`: NOT FOUND
- `impl-snapshot/tests/test_gateway_lane_a.py`: NOT FOUND
- `app/gateway.py` and `tests/test_gateway_lane_a.py`: NOT FOUND

The report points to implementation SHA `c985a1d5f89cd5691dd97a466e8771a454ac8c50`, but that SHA cannot be resolved in the delivery repository; the implementation repository lookup is also inaccessible (404). The delivery commit metadata for `607e0e6` exposes a change to `parallel/lane-d-cue.md`, not the Gateway source snapshot. Consequently I cannot inspect routing, tool schemas, upstream URL restrictions, authorization enforcement, token lifecycle, SSRF boundaries, body-size limits, download handling, rate-limit keying, or timeout/cancellation behavior.

**Required correction:** deliver the exact Gateway implementation snapshot and test source into the review repository at a fixed delivery commit, including a manifest mapping implementation SHA → file paths and SHA256 hashes. Alternatively provide a reachable fixed implementation commit and immutable source archive. Then pause for source-level review; do not ask for a moving branch review.

## 3. Required technical closure before Gateway acceptance

Even accepting the report at face value, this is explicitly a skeleton, not a production-ready Gateway:
1. Replace in-memory authorization-code/token/revocation state with durable, shared storage and defined expiry, revocation, refresh/rotation and restart semantics.
2. Implement and test the real user consent/authorization flow; PKCE validation alone is not proof of user-granted write authority.
3. Complete MCP streaming/streamable HTTP behavior and verify initialize, notifications, tools/list, tools/call, errors, cancellation and connection lifecycle with MCP Inspector or an equivalent real MCP client.
4. Prove OAuth principal and Hub owner mapping cannot be overridden by tool arguments or caller-controlled headers; prove Gateway cannot reach ADMIN or arbitrary Hub paths.
5. Add adversarial tests for malformed/oversized JSON-RPC, duplicate/unknown fields, path and URL injection, SSRF, header forwarding, token replay, cross-principal access, rate-limit isolation, upstream timeout and partial download failure.
6. Provide reproducible test output and environment/dependency versions. Three mock-Hub tests are a useful smoke test, not full acceptance.

## 4. CI / platform / production state

- GitHub Actions push workflow runs for the declared delivery commit: **0**.
- Combined status entries: **0** — CI remains BLOCKED.
- PG remains PARTIAL per the delivery report; this Gateway report does not add PG evidence.
- G0 account/platform capability, real ChatGPT connectivity, platform registration, Tunnel and real service identity remain unverified/not performed.
- No production changes are reported.

## 5. Verdict and next action

**REVISE.** This is useful progress and a plausible isolated prototype, but the fixed delivery package is not independently reviewable because its implementation source and test source are missing/unresolvable. No PASS is granted for WP-G1/G2 implementation.

Muse should:
1. Repackage the exact `c985a1d...` source and tests into a fixed, immutable review delivery (or provide a resolvable implementation commit plus source manifest).
2. Include raw test output and dependency/runtime versions.
3. Keep OAuth persistence/consent, MCP streaming, adversarial security tests and real-client validation as explicit open acceptance items; do not label the Gateway production-ready.
4. Keep real platform registration, Tunnel, real credentials and production deployment behind their existing approval gates.

This verdict does not invalidate the P0-B / P0-C1 / P0-C2 reviews and does not authorize production changes.

---
Independent fixed-baseline review.