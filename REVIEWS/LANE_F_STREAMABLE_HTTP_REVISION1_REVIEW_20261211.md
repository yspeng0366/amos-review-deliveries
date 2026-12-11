# Lane F Streamable HTTP / SSE Revision 1 Review

- Review date: 2026-12-11
- Fixed delivery commit: `26187dc8a6ea046402e575a3a7ae7faf17d7997f`
- Delivery report: `parallel/LANE_F_STREAMABLE_HTTP_REPORT.md`
- Implementation snapshot claimed: `8ba3716070e361db01f510f0845715e95f2d3c1d`
- Verdict: **REVISE**
- Scope: static independent review of the fixed delivery report, gateway source snapshot, test source, manifest and captured test output. The six tests were not independently rerun in this review environment.

## What passes

1. The implementation adds the expected HTTP surface: POST/GET/DELETE `/mcp`, Bearer validation on all three methods, Origin checks, JSON/SSE response selection, notifications with 202 empty response, session ownership checks and DELETE termination.
2. The OAuth access-token principal is used as the session owner; a session identifier belonging to another principal is rejected.
3. The seven-tool allowlist and strict tool argument schema remain intact in the inspected snapshot.
4. The supplied focused test output reports 6 passed. The report is appropriately candid that the Inspector itself was not run, server-initiated notifications are not implemented, and sessions are process-local.
5. No production deployment or real ChatGPT platform connectivity is claimed.

## Blocking findings

### F-1 — Requests can bypass negotiated session and protocol requirements

In `_session()`, a non-initialize request with no `Mcp-Session-Id` returns `(None, None, None)`; POST /mcp then continues and dispatches the RPC. The same handler accepts requests with no `MCP-Protocol-Version` header. This makes the endpoint permissively stateless even after it has implemented session creation, and does not enforce the negotiated Streamable HTTP session contract.

For a server-created session, subsequent client requests must carry the assigned session ID; the server should reject a missing session ID rather than silently dropping into stateless mode. Subsequent requests must also carry the negotiated protocol version. Retain legacy stateless behavior only behind an explicit compatibility mode/endpoint, not as the default Streamable HTTP path.

Required closure:
- After initialize creates a session, a request without `Mcp-Session-Id` is rejected with the protocol-appropriate client error.
- Subsequent requests missing `MCP-Protocol-Version` are rejected (or a documented compatibility mode is explicitly selected).
- Add negative tests for both missing headers, and positive tests for correct session+version.
- Ensure behavior is consistent for POST, GET and DELETE.

### F-2 — GET SSE stream is not a live server-to-client stream

`mcp_stream()` computes `replay` once before creating the generator. The generator emits the priming comment and this fixed replay list, then sleeps and emits heartbeat comments forever. Events appended to `sess["events"]` after the GET stream begins are never observed by that generator. Thus the endpoint is a replay snapshot plus heartbeat, not a live server-to-client stream.

The report correctly says server-initiated notifications are not implemented, but the delivered GET stream should not be described as a functioning live stream. Either implement a concurrency-safe live event subscription/queue with disconnect cleanup and bounded backpressure, or explicitly narrow the supported contract and keep the feature marked incomplete. Add a test that opens GET first, appends/emits an event afterwards, and proves the already-open stream receives it.

### F-3 — SSE initialize response omits the session header

When POST /mcp negotiates an SSE response, `respond()` returns `self._sse(sess, payload)` directly. `_sse()` sets content type and cache control but does not set `Mcp-Session-Id`. If the initialize request asks for `text/event-stream` only, the server creates a session but does not return its identifier in the response headers. A client cannot reliably continue that session.

Required closure: propagate the newly created session ID on the initialize response regardless of whether the response body is JSON or SSE; add a test for initialize with `Accept: text/event-stream`.

### F-4 — Last-Event-ID replay test does not prove replay

The test accepts either the priming `retry:` frame OR an `event: message` frame in the first chunk. Because the priming frame is emitted first, the assertion can pass even if no event is replayed. The test does not establish that the event ID and payload are replayed after the supplied Last-Event-ID.

Required closure: parse the complete SSE stream or deterministic chunks and assert the expected message event ID and JSON-RPC payload are present, and assert events at/before the cursor are absent.

## Operational / evidence limitations

- Session state is an in-process dictionary. It is lost on restart and is not shared between workers/replicas. Sticky routing only masks cross-worker lookup; it does not provide restart recovery. This remains a hard production prerequisite unless session storage is externalized or the deployment is constrained to a single process with explicit availability trade-offs.
- The supplied tests use FastAPI TestClient and MockTransport; no real MCP Inspector interoperability run is supplied. Treat Inspector compatibility as protocol-shape test coverage only, not verified client interoperability.
- The captured output is 6 passed with a Starlette/httpx deprecation warning. The manifest records hashes, but the delivery does not include a successful real CI run. GitHub push workflow runs and combined commit statuses for this delivery are both empty; CI remains **BLOCKED**, not PASS.
- PostgreSQL coverage is not applicable to the new in-memory session implementation and remains **PARTIAL** for the overall Gateway path.
- The claimed implementation SHA and source snapshot are delivery assertions; this review inspected the delivered snapshot and manifest but did not independently fetch the private implementation repository.

## Required next revision

Close F-1 through F-4 with focused tests and updated evidence. Keep the process-local session limitation and real Inspector/ChatGPT connectivity explicitly PARTIAL/BLOCKED. Do not use this verdict as production approval.

## Final verdict

**REVISE.** The delivery is a useful protocol-surface increment and its limitations are disclosed, but it does not yet enforce the full session/protocol request contract, its GET SSE stream is not live, SSE initialize can lose the session identifier, and the replay test can pass without proving replay. CI is BLOCKED and real-client interoperability is unverified.
