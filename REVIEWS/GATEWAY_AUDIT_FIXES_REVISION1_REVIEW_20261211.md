# Gateway OpenCode 审计中危修复独立复审

日期：2026-12-11  
固定交付 commit：355c3e5d6509a8b7a79fd70725ac8a13d968932f  
实现快照 SHA：2edc28972e4e82ecfabca3e5a2453d0d48fc0c74  
审查文件：parallel/GATEWAY_AUDIT_FIXES_REPORT.md、impl-snapshot/app/gateway.py、impl-snapshot/tests/test_gateway_audit_fixes.py、evidence/gateway_audit_fixes_tests.txt、evidence/MANIFEST_GATEWAY_AUDIT_FIXES.sha256。

**Verdict：REVISE。** 两项修复通过源码审查；OAuth 限流存在可由未认证请求触发的限流键无界增长问题，且限流状态仅存在单进程内存，尚不能作为多 worker 部署下的有效统一限流控制。

## 1. 总结

| 审计修复 | 复审结果 | 说明 |
|---|---|---|
| 请求体大小前置与流式硬上限 | PASS（实现审查） | Content-Length 预检与实际流式累计上限均存在，覆盖 MCP JSON 和 OAuth 表单 |
| OAuth 端点限流 | REVISE | /authorize 使用未经验证的 client_id 作为限流键；过期 deque 不从字典清理，键空间可无限增长；多进程间状态不共享 |
| /mcp 派发前 Token 复验 | PASS（实现审查） | 请求体读取和解析后重新 validate，失效 Token 返回 401，并以新验证身份覆盖旧身份 |
| 交付测试证据 | PARTIAL | 提供 45 passed / 39.78s 原始输出，本次未独立重跑 |
| 本交付 CI | BLOCKED | 固定交付 SHA 无 push workflow runs、无 combined status |

## 2. 已通过项

### 2.1 请求体限制

_read_limited(req, limit) 先读取 Content-Length，声明值超过限制即拒绝；随后使用 req.stream() 累计真实接收字节，超过限制返回 None。由此，即使客户端不提供 Content-Length 或声明值不准确，实际读取仍受硬上限约束。

调用点覆盖：
- POST /mcp：256 KiB；
- POST /token、POST /revoke、POST /authorize/consent：64 KiB；
- OAuth 表单先限量读取，再用 parse_qs 解析，不再调用无界的 req.form()。

交付测试覆盖超限 MCP body、超限 OAuth form 和超限声明长度，断言 413。实现审查 PASS。

**测试边界：** 当前新增测试未明确构造真正的 chunked 请求和“声明长度小于实际长度”的独立场景；虽然实现中的流式累计逻辑覆盖该路径，但建议补一条 ASGI receive/chunk 测试，防止未来回归。此项作为非阻塞测试补强建议。

### 2.2 /mcp 派发前 Token 复验

/mcp 在初始认证后读取并解析请求体，完成 session 检查后再次调用 validate(ident.get("_tok", ""))。Token 已撤销、过期或不再有效时返回 401；复验通过后将 fresh identity 覆盖旧 ident，再进入 MCP method/tool dispatch。

这比仅在 body 读取前认证更能覆盖慢速上传期间 Token 失效的情况。新增测试验证撤销后和过期后请求均返回 401，也验证正常 Token 可调用工具。实现审查 PASS。

**小型资源清理建议：** initialize 请求在复验前调用 _session(..., create=True)。如果 Token 在 body 读取期间失效，最终虽返回 401，但刚创建的 session 不会回收。建议把复验移动到 session 创建之前，或在失败时清理刚创建的 session，避免失效请求留下孤儿 session。此项暂列非阻塞改进。

## 3. 阻塞项：OAuth 限流键空间可被未认证请求持续撑大

源码中的 _oauth_rate_ok(endpoint, req, client_id) 为每个 endpoint/IP 和可选 client_id 创建 self.oauth_hits[k] deque。过期时间戳会从 deque 左侧弹出，但 deque 变空后没有执行 del self.oauth_hits[k]；因此历史 IP/client 键永久留在字典中。

更重要的是，GET /authorize 在调用 _authorize_params(q) 验证 client_id 是否为注册客户端之前，直接执行：

    self._oauth_limited("authorize", req, req.query_params.get("client_id"))

client_id 完全由未认证请求者控制。攻击者可在每个请求中更换一个随机 client_id，IP 维度每分钟限额只限制同一 IP 的请求速率，却不限制跨时间累计创建的 client 键。即使每个 deque 中的时间戳过期并被清空，字典项仍保留。长期运行会造成 oauth_hits 持续增长，形成内存耗尽型拒绝服务风险。

### 必须修复

1. /authorize 不应在注册客户端验证前按原始 client_id 建立 per-client 键。可先只按 IP 限流，完成 client_id/请求参数验证后再按已注册 client_id 限流。
2. 滑动窗口清理时，deque 清空后必须删除对应字典键；同时为限流键总量设置明确上限/淘汰策略，不能只依赖时间戳过期。
3. 新增回归测试：大量不同、未注册的 client_id 请求 /authorize 后，限流状态的键数量必须保持有界；等待窗口过期后也应清理空键。
4. 保留已有 per-IP 与合法 per-client 限流行为测试，确保修复不造成限流绕过。

## 4. 多 worker 限流边界

oauth_hits 是 Gateway 实例的普通 Python defaultdict，未使用共享存储或跨进程原子计数。若服务以多个 worker/多个副本运行，每个进程拥有独立计数器，实际可用请求额度会按 worker 数扩张；重启也会清空限流状态。

这不否定单进程内限流逻辑，但交付报告没有限定部署为单 worker，也没有提供共享限流后端证据。需二选一明确闭合：

- 若当前部署严格保证单 worker：将其作为部署约束写入报告/配置检查，并证明进程模型确实满足；
- 若允许多 worker/多副本：将计数迁移到共享后端（例如 Redis 原子滑动窗口/令牌桶），并增加双 worker 并发测试，证明全局限额不会被按进程数放大。

在该边界明确前，不应将本次 OAuth 限流称为多 worker 环境下已完整生效。

## 5. 测试、CI 与证据

- 新增测试文件包含 3 个测试函数，分别覆盖 body size、OAuth rate limit、Token revalidation。
- 交付原始输出：45 passed，39.78s，2 warnings；包括 Lane A Rev1–4、Lane F、Lane G 与新增测试。该输出是交付方提供的证据，本次未独立重跑。
- manifest 列出源码、测试、报告、输出四个 SHA256 值；本次确认清单内容与报告引用文件一致，未在独立容器中重算全部 SHA256。
- 对固定交付 commit 355c3e5d6509a8b7a79fd70725ac8a13d968932f 查询 push workflow runs 与 combined status 均为空，因此 CI = BLOCKED，不能用本地 pytest 输出替代 CI 绿跑。
- PG 状态本交付未提供新证据，沿用相关泳道现有 PG PARTIAL 状态；本轮不扩大其结论。

## 6. 复审 Verdict 与修订要求

**REVISE。**

本轮确认请求体限制与派发前 Token 复验的修复方向正确；但 OAuth 限流本身引入了可由未认证请求者控制键空间的无界内存增长问题，且多 worker 语义未定义。请至少关闭第 3 节的限流键增长问题，并按实际部署模型关闭第 4 节的多 worker 边界，再提交固定 SHA 复审。

本报告不授权生产部署、真实身份发放、Key 注入或任何生产配置变更。
