# Lane G: /revoke client-bound (A-REV4-1)

- 实现 SHA: `1bcd2dfad6da47885440c9f296a244304460de00`
- 修复: `/revoke` 必须带 `client_id`（缺失 400 `invalid_client`，不撤销）；store 原子校验 token 记录 client_id 与请求方一致才 family revoke；错误 client 与未知 token 同为 200 no-op，不泄露存在性/归属；正确 client 仍整族撤销。Rev4 旧测试已更新带 client_id。
- 测试: `tests/test_gateway_lane_g_revoke.py` 3 测（缺失/错误无泄漏/跨 client 隔离+owner 撤销）+ Rev4 7 测 = **10 passed**，原始输出 `evidence/lane_g_revoke_tests.txt`。
- 清单: `evidence/MANIFEST_LANE_G.sha256`；源码+测试在 `impl-snapshot/` 与实现逐字节一致。
- 状态如实: 非生产，未改生产；CI/PG 状态不变；confidential client 认证、Streamable HTTP/Inspector、G0/Tunnel 仍开放。

## Revision 2 (confidential client authentication)

- 实现 SHA: `f7fdcd8caf881a2c3d5ad33bb63bd966d167d91e`（push 后 ls-remote 回读一致）
- 回应复审 `REVIEWS/LANE_G_A_REV4_1_REVOKE_REVIEW_20261211.md` 唯一阻塞（confidential-client authentication 未实现）：
  - client registry 明确区分 `type: public|confidential`（缺省 public 向后兼容；配 `client_secret_hash` 即 confidential）；confidential 无合法 sha256 哈希配置时构造期 fail-closed 报错，绝不静默降级。
  - confidential 认证 = HTTP Basic `client_secret_basic`：服务端以 sha256 哈希 + `secrets.compare_digest` 常量时间校验，身份只取自已验证凭据；表单 `client_id` 与认证身份不一致 → 400 `invalid_client` 不撤销（防伪造表单）。
  - 无 Basic 凭据时表单 `client_id` 仅标识 public client；confidential client 无凭据 → 401 `invalid_client` + `WWW-Authenticate: Basic`，不撤销；错误 secret → 401 不撤销。
  - 认证后仍由 store 在原子事务内比对 token 行 `client_id` 整族撤销；跨 client 凭据与未知 token 同为 200 空响应不泄漏。`/token` 同步同一认证（confidential 仅凭表单 id 不能换 token）。发现文档宣告 `token/revocation_endpoint_auth_methods_supported: [client_secret_basic, none]`。
  - 顺修 Rev1 遗留：Lane A / A-Rev2 两处旧测试 `g.revoke(tok)` 未带 client_id（Rev1 后已红，stash 验证为既有失败），补 owner client_id。
- 测试: Lane G 10 测（原 public 3 + confidential 缺凭据/错 secret/伪造表单/正确凭据整族撤销/跨 client 不泄漏/token 端点需认证/误配置 fail-closed 7）+ Rev4 7 + Lane A/Rev2 回归 = **29 passed**，原始输出 `evidence/lane_g_rev2_tests.txt`；全 gateway 套件 42 passed（本地）。新 confidential 测试在 Rev1 代码上应红（无 type/Basic 逻辑，缺凭据会直接撤销）。
- 清单: `evidence/MANIFEST_LANE_G_REV2.sha256`；源码+测试在 `impl-snapshot/` 与实现逐字节一致。
- 状态如实: 非生产，未改生产；CI 已绿（run 48710369593，主线报告），本轮 push 将再触发；PG PARTIAL（SQLite/TestClient，无 PG 证据）；Streamable HTTP/Inspector、G0/Tunnel 仍开放，不属本轮范围。
