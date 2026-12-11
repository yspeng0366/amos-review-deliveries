# Lane A Gateway Revision 2 — Independent Review

- Review date: 2026-12-11
- Fixed delivery commit: `5ddeaf8e7a93db5fb991f9aabc039a101012e443`
- Implementation snapshot claimed: `e80c4123ab76bfaffee0f434a90bd092f31b59e6`
- Reviewed: `parallel/LANE_A_GATEWAY_REPORT.md` Revision 2, `impl-snapshot/app/gateway.py`, Rev1 and Rev2 tests, manifest, captured test output.
- Verdict: **REVISE**

## What Revision 2 closes

The Rev1 blockers have meaningful implementation progress:
- `GET /authorize` and `POST /authorize/consent` now exist, with registered client redirect URI allowlisting, PKCE S256, resource/scope syntax validation, single-use consent nonce, and subject binding.
- A configured `subject_provider` supplies the authenticated subject; absent or unmapped identity fails closed. Caller-supplied subject headers are not used.
- Hub bearer selection is based on the OAuth token's subject and a server-side subject map. The tests demonstrate Alice cannot switch to Bob by supplying the tested owner/principal/token arguments or headers.
- OAuth state can be stored in SQLite; access/refresh/code/consent values are stored as SHA-256 hashes. Refresh rotation and family revocation are implemented.
- The delivery includes the source and test files plus a manifest. Captured output reports 12 passed in 8.39s (3 Rev1 + 9 Rev2), using mock Hub transport.

This closes the original absence of an authorize/consent route and the original single-principal hardcoding in the exercised test configuration. It does not establish a production identity provider, live ChatGPT connection, or real Hub integration.

## Blocking findings

### A-REV2-1 — OAuth scopes are issued but never enforced on MCP tools

`_authorize_params()` allows a caller to request any subset of the declared scopes, and the token stores that subset. However, `validate()` merely returns the scope string, and the `/mcp` `tools/call` route never checks it before dispatch. Every valid token can call every whitelisted tool, including task creation and cancellation, regardless of whether it was issued only `tasks:read-own` or `artifacts:read-own`.

This makes the consented scope set informational rather than an authorization boundary.

**Required:** define required scopes per tool and enforce them server-side before `call_tool()`. Add tests proving read-only tokens cannot create/cancel, cancellation scope cannot read unrelated artifacts, and only the appropriate scopes authorize each operation.

### A-REV2-2 — Token endpoint permits omission of client_id

`exchange()` and `refresh()` compare client IDs only when the caller supplies a truthy `client_id`:

```python
(client_id and client_id != c["client_id"])
(client_id and client_id != row["client_id"])
```

The `/token` endpoint passes `f.get("client_id")`, so omitting the parameter bypasses the client binding check for both authorization-code redemption and refresh. PKCE remains required for code redemption, but the OAuth client binding must not silently become optional after being recorded in the authorization transaction.

**Required:** require `client_id` and exact-match it for both grant types (or implement and verify an explicit confidential-client authentication policy). Add negative tests for missing and mismatched client IDs.

### A-REV2-3 — Single-use code, consent nonce, and refresh rotation are not transactionally safe across processes

`OAuthStore.pop_code()` and `pop_consent()` perform SELECT followed by DELETE under a Python `threading.Lock`. That lock protects only threads sharing one store object; it does not serialize separate worker processes or separate store instances. Two processes can both read the same unconsumed row before either deletes it, then both proceed. Similarly, `rotate_refresh()` reads `used=0` and later updates it without a cross-process atomic compare-and-set/transaction boundary.

Consequently, the claimed single-use authorization code/consent nonce and refresh-token reuse detection can race under a multi-worker deployment.

**Required:** implement atomic database-side consume/compare-and-set operations (e.g. a transaction with appropriate write locking and conditional UPDATE/DELETE plus affected-row checks). Add multi-connection concurrency tests against the same SQLite file, or PostgreSQL if that is the intended deployment store.

## Remaining incomplete / important limitations

- **MCP transport compatibility remains unverified.** The implementation is a JSON-RPC POST endpoint with a 202 response for `notifications/initialized`; it does not implement or demonstrate the Streamable HTTP GET/SSE stream lifecycle, server-initiated messages, resumability, or a real MCP Inspector/client session. The delivery explicitly leaves streaming/Inspector open. The prior review's real-client/transport concern is therefore not closed.
- **Tool schemas remain permissive.** `tools/list` advertises `additionalProperties: true`; `call_tool()` forwards arbitrary non-reserved create-task body keys to Hub. The tested identity aliases are stripped, but the gateway does not enforce per-tool strict argument allowlists/types. Use `additionalProperties: false` and explicit field allowlists to avoid relying on undocumented Hub rejection of extra fields.
- **Durability is configuration-dependent.** `OAuthStore` defaults to `:memory:`; the source shown does not establish a production persistent path, permissions, backup/restore, or multi-worker deployment configuration. Restart persistence is tested only when the same explicit SQLite path is manually supplied.
- The subject provider and subject-to-Hub-token map are injected dependencies. Their real authenticated-session integration, secure secret loading/rotation, and mapping lifecycle are not implemented or evidenced in this delivery.
- CI remains BLOCKED and PG PARTIAL as reported. The tests use an in-process FastAPI TestClient and MockTransport, not a deployed Gateway, actual Hub, or ChatGPT MCP client.
- The Rev2 tests do not demonstrate adversarial scope enforcement, missing client ID rejection, or cross-process single-use races.

## Scope and disposition

**REVISE.** Revision 2 substantially improves the Gateway and closes several Rev1 design gaps, but the scope bypass and OAuth transaction races are authorization-critical. The transport/platform integration also remains an explicit open item, so this lane is not ready for production acceptance.

No production deployment, Tunnel registration, real ChatGPT identity issuance, or live Hub/Cue task flow is established by this review. This verdict does not authorize production changes or credential issuance.

## Required next revision

1. Enforce per-tool OAuth scopes and add negative authorization tests.
2. Require and validate client_id on both token grants.
3. Make code/consent consumption and refresh rotation atomic across processes; add concurrency tests.
4. Tighten MCP tool schemas and per-tool argument allowlists.
5. Provide a real MCP client/Inspector transport test and explicitly document the remaining platform/Tunnel/G0 gates.
6. Re-run the suite, include source/test/output and updated manifest at a new fixed SHA, then resubmit for independent review.
