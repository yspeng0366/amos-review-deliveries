# Lane G A-REV4-1 /revoke client binding 独立复审

日期：2026-12-11  
固定交付 commit：843f2983f1bcdab912fbd6514c6206d76498f54a  
审查文件：parallel/LANE_G_REVOKE_REPORT.md、Gateway 源码快照、Rev4 回归测试、Lane G 新增测试、manifest、原始测试输出。  
**Verdict：REVISE（public-client client_id 绑定实现通过；confidential-client authentication 未实现，故 A-REV4-1 总体验收条件未完全满足）**

## 1. 结论摘要

本次实现准确修复了 /revoke 完全不检查调用方身份的问题中的 public-client 部分：
- 缺少 client_id 时返回 HTTP 400 invalid_client，不撤销 token。
- store 在同一原子事务中查找 token 对应的 family 和持久化 client_id，仅在两者相等时撤销整个 token family。
- 错误 client_id 与未知 token 均返回相同的空成功响应，不暴露 token 是否存在或归属哪个 client。
- 正确 client 仍能撤销整个 family，保留 Rev4 对 access/refresh 双向整族撤销的行为。

但原 A-REV4-1 复审要求不只是“请求必须带 client_id”：**public client 要求 client_id；confidential client 必须使用已配置的 client authentication，并且认证身份要与 token 所属 client 匹配。** 当前实现的 client 配置仅包含 redirect_uris，Gateway 没有 confidential/public 类型区分、client secret/认证材料配置，也没有 revoke endpoint 的 client authentication 校验。交付报告自己也将 confidential client authentication 列为仍开放事项。因此本次只能接受 public-client 范围，不能判定 A-REV4-1 完整关闭。

## 2. 已通过部分：public-client 绑定

### 源码检查

OAuthStore.revoke(tok, client_id)：
- 在 _atomic(fn) 事务内执行 token lookup、client_id 比较和 family revoke。
- 查询 access/refresh 两张表中的 token hash，读取 family, client_id。
- token 不存在或 client_id 不匹配时 no-op。
- 匹配后同时更新该 family 的 access 和 refresh revoked 标志。
- Gateway route 对缺少 client_id 返回 400；提供 client_id 后对错误 client/未知 token 均返回相同空响应。

这解决了此前任何调用者只要持有或猜到 token 就能触发整族撤销的问题中的跨 client 混淆/误撤销路径。对 public client 来说，client_id 是标识而不是秘密；服务端仍以 token 记录中的 client_id 做精确绑定。

### 新增测试检查

tests/test_gateway_lane_g_revoke.py 新增三项：
1. 缺少 client_id：400，token 保持有效。
2. 错误 client_id：与未知 token 的状态码和响应体相同，token 保持有效。
3. 两个 client 的 family 隔离：错误 client 不能撤销目标 family；正确 owner client 可以撤销自身 family，另一个 client 的 token 保持有效。

Rev4 七项回归测试也已更新为传入 client_id，继续验证 access revoke 会杀死 refresh、refresh revoke 会杀死 access、幂等性及 family 隔离。

交付的原始输出为 **10 passed / 13.81s**，含一条 Starlette/httpx deprecation warning。测试使用 FastAPI TestClient、MockTransport 和内存 SQLite；本次没有独立重新执行测试。

## 3. 未关闭阻塞：confidential client authentication

当前 Gateway 初始化注释和配置结构为：

clients: {client_id: {redirect_uris: [...]}}

没有：
- public/confidential client 类型；
- confidential client secret 或其他认证凭证的安全配置/哈希存储；
- HTTP Basic 或等效的 client authentication 解析与验证；
- /revoke 将已认证 client principal 与 token row 的 client_id 做绑定的逻辑；
- confidential client 缺少/错误凭证、正确凭证、跨 client 凭证的测试。

当前 route 只检查表单中的 client_id 是否存在，并把这个用户可控字符串传给 store。攻击者可自行填写任意 client_id。对 public client，这符合其不具备可保密凭证的属性；但若某个已配置 client 是 confidential client，仅凭可伪造的 client_id 就不构成客户端认证。

交付报告也明确写明“confidential client 认证……仍开放”。因此这不是推测性扩展，而是本轮验收范围中明确未完成的要求。

**要求：**
- 在 client registry 中明确区分 public/confidential。
- public client：允许以 client_id 标识，并严格匹配 token row 的 client_id。
- confidential client：要求配置的 client authentication（例如 HTTP Basic client authentication 或项目选定的等效机制）；认证失败时不得执行 revoke。
- 服务端必须从已验证的认证结果取得 client_id，不得信任未认证表单字段作为 confidential client 身份。
- 认证通过后，仍须在 store 事务内将 token row 的 client_id 与已认证 client_id 比较；错误/未知 token 的响应保持不泄漏。
- 补测试：confidential client 缺少凭证、错误凭证、伪造表单 client_id、正确凭证撤销自身 token、跨 client 凭证不得撤销他人 token；并保留 public-client 现有测试。

## 4. CI、PG 与范围状态

- 固定交付 SHA：843f2983f1bcdab912fbd6514c6206d76498f54a
- 实现快照 SHA（报告声明）：1bcd2dfad6da47885440c9f296a244304460de00
- Manifest 声明源码、两份测试及测试输出的 SHA-256；本次检查了 manifest 与对应交付文件。
- 测试证据：10 passed / 13.81s，未独立重跑。
- Push workflow runs：0；combined status entries：0。CI **BLOCKED**。
- 本轮测试为 SQLite/TestClient/MockTransport；没有 PostgreSQL 证据，PG 状态 **PARTIAL**。
- 交付明确为非生产；未改生产、未连接真实 ChatGPT/MCP 客户端。
- Streamable HTTP/Inspector、G0/Tunnel 等其他 Gateway 验收项仍保持原状态，不属于本次 A-REV4-1 修复范围。

## 5. 最终 Verdict

**REVISE（A-REV4-1 部分关闭，未完全关闭）。**

| 验收项 | 结论 |
|---|---|
| 缺失 client_id 拒绝 | PASS |
| public-client token/client_id 精确绑定 | PASS |
| wrong-client 与 unknown-token 响应不泄漏 | PASS |
| 正确 client 仍可整族撤销 | PASS |
| confidential-client authentication | REVISE / 未实现 |
| CI | BLOCKED |
| PostgreSQL 验证 | PARTIAL |

下一轮不需要重做本次 public-client 逻辑。只需补上 public/confidential 类型区分和 confidential client authentication，并提供相应负向/正向测试；保留本轮原子 family revoke 与不泄漏响应行为。

本次 verdict 不构成 Gateway 整体验收、真实 ChatGPT 连接、生产部署或其他 Provider onboarding 授权。
