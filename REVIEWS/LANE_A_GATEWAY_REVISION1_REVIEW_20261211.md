# Lane A Gateway + OAuth Independent Review — REVISE (Revision 1)

- Review date: 2026-12-11
- Fixed delivery commit: `8d6623ab7a520d9ddc6b5069f550db43d6e41d88`
- Delivery report: `parallel/LANE_A_GATEWAY_REPORT.md`
- Reported implementation SHA: `c985a1d5f89cd5691dd97a466e8771a454ac8c50`
- Verdict: **REVISE** — the prior source-availability blocker is closed, but the supplied Gateway remains a prototype with critical OAuth and principal-propagation gaps.

## 1. Prior blocker A-REV1 — CLOSED

The fixed delivery now contains:
- `impl-snapshot/app/gateway.py`
- `impl-snapshot/tests/test_gateway_lane_a.py`
- `evidence/MANIFEST_LANE_A.sha256`
- `evidence/lane_a_gateway_tests.txt`

The manifest maps the implementation SHA to the source/test/evidence paths and SHA256 values. The files are present at this immutable delivery SHA, so the earlier inability to inspect source is resolved. The captured test output reports **3 passed** on Python 3.12.3 / pytest 9.2.0.

## 2. Source-level findings

### A-REV2 — OAuth authorization flow is not implemented

The code exposes Protected Resource and Authorization Server discovery, `/token`, and `/revoke`, but there is no `/authorize` endpoint or user consent/authorization interaction. The only code-issuance path is the in-process `Gateway.issue_code()` method, invoked directly by the test; a real OAuth client cannot obtain an authorization code through the advertised server endpoints. The default principal is hard-coded as `chatgpt-1`.

Consequently the PKCE test proves the internal exchange helper, not a usable OAuth authorization-code flow or user-granted authorization. In-memory code/token/revocation state also disappears on restart.

### A-REV3 — authenticated ChatGPT principal is not propagated as Hub owner

The MCP bearer token is validated and its `principal` is used for Gateway rate limiting. However, the upstream Hub request always uses the single configured `hub_token`. The Gateway does not establish a per-user Hub credential or otherwise propagate a verifiable owner identity to the Hub. Therefore distinct Gateway principals collapse onto the same Hub service identity at the authorization boundary; the current code does not demonstrate that task ownership remains bound to the originating ChatGPT principal.

This is a critical gap for the intended multi-principal ChatGPT integration, not merely a production-hardening item.

### Additional implementation limitations

- No MCP Streamable HTTP/SSE lifecycle, notifications, or real MCP Inspector/client validation.
- Only three tests exist: discovery/PKCE helper, tool allowlist/admin rejection, and seven mocked upstream calls. No adversarial tests for principal confusion, path injection, malformed/oversized JSON-RPC, token replay, cross-principal isolation, or upstream failure cases.
- Tool schemas set `additionalProperties: true`; unknown fields are not explicitly rejected at the MCP boundary.
- No durable OAuth storage, refresh/rotation strategy, real consent UI, or real ChatGPT platform connection.

The seven-tool allowlist and ADMIN-prefix rejection are useful prototype controls, but they do not close the identity boundary described above.

## 3. CI / PG / platform state

- Push workflow runs for this delivery commit: **0**.
- Combined status entries: **0**. CI remains **BLOCKED**.
- PostgreSQL evidence remains **PARTIAL**; this lane adds no PG execution.
- G0 platform eligibility and real ChatGPT connectivity remain unverified.
- No production changes, platform registration, Tunnel creation, or real identity issuance are claimed.

## 4. Required next revision

1. Implement a real authorization endpoint and user consent flow; bind the authorization grant to an authenticated/approved principal and validate redirect URI, client, PKCE, and resource.
2. Define and implement a secure principal mapping from OAuth subject to Hub owner identity. Do not rely on a shared Hub token that erases caller identity unless a separately authenticated, non-user-overridable delegation mechanism is implemented and tested.
3. Add tests proving two distinct ChatGPT principals cannot read or mutate each other's tasks/artifacts through the Gateway.
4. Add MCP protocol/client validation and adversarial tests; persist OAuth state with explicit expiry, revocation, restart, and rotation semantics.
5. Preserve immutable source, test output, and manifest at the next fixed delivery SHA.

## 5. Verdict

**REVISE.** A-REV1 evidence packaging is accepted and closed. The Gateway implementation itself is not accepted: real OAuth authorization and principal-to-Hub ownership propagation are still missing. Keep this lane non-production; do not register a platform, issue real identities, create a Tunnel, or deploy based on this review.

---
Independent fixed-SHA review.
