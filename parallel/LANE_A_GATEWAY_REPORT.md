# Lane A WP-G1/G2 Gateway+OAuth 隔离交付
日期 2026-12-11。基线：交付 2644185，实现 694d8e0。实现 SHA c985a1d5f89cd5691dd97a466e8771a454ac8c50。

## 交付
- `app/gateway.py`：独立 FastAPI Gateway。MCP JSON-RPC over HTTP（initialize/tools/list/tools/call），七工具白名单（create/get/events/result/list_artifacts/download/cancel）映射 Hub `/chatgpt/v1/*`，逐工具超时 10/15/30s、限流、correlation_id、错误透传、下载 base64+sha256、超时 504 gateway_timeout。
- OAuth 2.1 骨架：Protected Resource + AS discovery、authorization_code+PKCE S256、resource 参数校验/回显、token→ChatGPT principal、撤销/过期/错误 audience 拒绝、401 带 WWW-Authenticate resource_metadata。
- 安全：ADMIN token 经 Gateway 403（ST-09）；白名单外工具 404 且不转发（ST-41）；Gateway→Hub 只用最小 ChatGPT service identity（部署时 secret_ref 注入，仓内无秘密）。

## 测试
`pytest tests/test_gateway_lane_a.py -q` → 3 passed（discovery+PKCE+撤销+错误 resource；七工具清单+ADMIN 拒绝+未认证 401；七工具全转发 mock Hub 且无 /admin 路径）。

## 状态与未做
- PARTIAL：骨架级。OAuth code/token 为内存存储，生产须持久化+refresh 策略+真实 authorize 同意页；未做 streaming SSE 长连接、MCP Inspector 实测、真实 ChatGPT 平台连通（G0 资格未实测，Free BLOCKED_BY_PLAN_FREE）。
- 未注册平台、未创建 Tunnel、未改生产、未发放真实身份。CI BLOCKED、PG PARTIAL 不变。
- 回滚：删除 app/gateway.py 与测试即完全回退，Hub 既有路径未改。

## REVISE 补交（2026-12-11，回应 REVIEWS/LANE_A_GATEWAY_REVIEW_20261211.md A-REV1）
- SHA 更正：Lane A 交付提交为 be51dec；指针误报的 607e0e6 实为 Lane D 交付，故复审基线对不上。实现 SHA c985a1d5f89cd5691dd97a466e8771a454ac8c50 不变。
- 源码补齐：`impl-snapshot/app/gateway.py`（sha256 175d2b45…，与 c985a1d 原文件逐字节一致）+ `impl-snapshot/tests/test_gateway_lane_a.py`（sha256 0e1de94a…，自 c985a1d 提取）。
- 证据：`evidence/lane_a_gateway_tests.txt` 原始输出 3 passed + Python/依赖版本；`evidence/MANIFEST_LANE_A.sha256` 清单。
- 复审 §3 开放项不变：OAuth 持久化/refresh/同意页、MCP streaming+Inspector、principal 映射防覆盖、对抗测试，均未做，不宣称生产就绪。CI BLOCKED、PG PARTIAL、未改生产。

## Revision 2 (2026-12-11, impl e80c4123ab76bfaffee0f434a90bd092f31b59e6)

Closes review section 3 items in isolated non-production code:
- Real `GET /authorize` + consent page + `POST /authorize/consent`:
  registered-client/exact redirect_uri allowlist, PKCE S256 mandatory,
  resource/scope validation, single-use consent nonce bound to the
  authenticated subject; subject only from injected subject_provider,
  no provider/unmapped subject -> 503 fail-closed, headers never trusted.
- OAuth subject -> Hub owner mapping server-side
  (subject -> hub_principal_id + hub_token); Hub token selected only by
  access-token subject; owner/principal/token/authorization tool args
  stripped; dual-principal (alice/bob) isolation tested incl. override
  attempts via args and headers.
- Durable OAuth store (SQLite): codes/access/refresh/revocation/consent,
  secrets hashed at rest (SHA-256), expiry+cleanup, refresh rotation
  with reuse detection revoking the token family, restart = reopen file
  (tested), revocation durable (tested).
- MCP/adversarial tests: initialize/ping/unknown method, path-injection
  and SSRF-ish ids rejected before Hub, malformed JSON -32700, oversized
  body 413, non-dict arguments 422, per-principal rate-limit isolation,
  code single-use burned on PKCE failure.
- Evidence: `evidence/lane_a_rev2_tests.txt` 12 passed (3 Rev1 + 9 Rev2),
  manifest `evidence/MANIFEST_LANE_A_REV2.sha256`, source snapshot
  `impl-snapshot/app/gateway.py` + both test files byte-identical to impl.
- Still open (not claimed): real ChatGPT platform connection/G0,
  MCP Inspector/streaming SSE long connection, Tunnel, real identity
  issuance, CI BLOCKED, PG PARTIAL. No production change.

## Revision 3 (2026-12-11, impl ade38df1c3c854838df9d752b38646fa97809557)

Closes Rev2 review blockers A-REV2-1..3 + schema tightening:
- A-REV2-1 scope enforcement: TOOL_SCOPES maps each of the 7 tools to its
  required OAuth scope (create=tasks:create, get/events/result=
  tasks:read-own, list/download artifacts=artifacts:read-own,
  cancel=tasks:cancel-own); /mcp tools/call checks the access token's
  consented scope before dispatch, 403 insufficient_scope, nothing
  reaches Hub. Tests: read-only token cannot create/cancel/download,
  cancel-only cannot read artifacts/tasks, create+artifacts token
  cannot cancel.
- A-REV2-2 client_id mandatory: exchange() and refresh() reject missing
  client_id with invalid_client before consuming code/token, and
  exact-match otherwise; wrong-client refresh presentation does not burn
  the legitimate token (peek-then-CAS). Negative tests for missing and
  mismatched client_id on both grants. Rev1/Rev2 tests updated to the
  new contract.
- A-REV2-3 cross-process atomicity: OAuthStore uses explicit transaction
  control (isolation_level=None, busy_timeout=10000, WAL); pop_code,
  pop_consent and rotate_refresh run under BEGIN IMMEDIATE with
  conditional UPDATE + rowcount assert, serializing writers across
  processes/connections on the same SQLite file. Concurrency tests:
  8 forked processes racing the same code / consent nonce / refresh
  token against one file, exactly one winner each.
- Schema tightening: tools/list advertises additionalProperties:false
  with per-tool property types; call_tool enforces a strict per-tool
  argument allowlist mirroring Hub CreateTask (extra=forbid) with type
  checks (bool is not int); unknown keys 422 unexpected_argument, never
  forwarded.
- Evidence: evidence/lane_a_rev3_tests.txt 19 passed (3 Rev1 + 9 Rev2 +
  7 Rev3), manifest evidence/MANIFEST_LANE_A_REV3.sha256, snapshot
  impl-snapshot/app/gateway.py + three test files byte-identical to impl
  ade38df.
- Still open (not claimed): MCP Streamable HTTP GET/SSE + Inspector /
  real client session, ChatGPT platform G0/Tunnel, production OAuth
  store path/permissions/backup, real subject-provider integration,
  CI BLOCKED, PG PARTIAL. No production change.
