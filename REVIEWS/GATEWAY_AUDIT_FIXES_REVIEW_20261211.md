# Gateway OpenCode 审计中危修复独立复审

日期：2026-12-11  
固定交付 commit：355c3e5d6509a8b7a79fd70725ac8a13d968932f  
实现快照 SHA（交付报告声明）：2edc28972e4e82ecfabca3e5a2453d0d48fc0c74  
审查范围：`parallel/GATEWAY_AUDIT_FIXES_REPORT.md`、固定 SHA 的 Gateway 源码、审计修复测试、测试输出与 manifest。  
**Verdict：REVISE（两项修复实现已具备；派发前 token 复验缺少有效竞态测试证据）。**

## 1. 结论摘要

本交付实现了三项 OpenCode 审计中危修复中的核心代码路径：

1. `_read_limited()` 对 Content-Length 先行拒绝，并通过 `Request.stream()` 对实际累计字节数实施硬上限；MCP 请求体限制 256 KiB，OAuth 表单限制 64 KiB。OAuth consent、token、revoke 已改为受限读取后解析。
2. `/authorize`、`/authorize/consent`、`/token`、`/revoke` 接入按 IP 的滑动窗口限流；token/revoke 在客户端认证后再叠加 per-client 限流，超限返回 429 和 Retry-After。
3. `/mcp` 在读取请求体后、处理 JSON-RPC 方法前重新验证 Bearer token，并核对 principal 未变化。

第 1、2 项实现逻辑与报告基本一致。第 3 项虽然源码中已放置二次校验，但交付测试没有真正制造“首次认证成功 → 请求体读取期间撤销/过期 → 派发前复验”的时间窗口。当前测试在发起请求之前就已撤销或过期 token，因此会被入口处的首次 `_auth()` 拒绝；它并不能证明新增的派发前复验正在发挥作用。

因此本轮不能按完整审计修复验收给出 PASS。

## 2. 已通过部分

### 2.1 请求体大小限制：实现通过

源码 `_read_limited()`：
- 先检查 Content-Length，声明长度超过限制直接拒绝；
- 对缺失或未超限的 Content-Length，继续消费 `req.stream()`；
- 按实际累计字节数硬截断，超过限制返回 None；
- `_read_form()` 使用同一硬限制，再以 `parse_qs` 解析。

路由接入覆盖 `/mcp`、`/authorize/consent`、`/token`、`/revoke`。实现本身也覆盖了不可信 Content-Length 场景下的流式硬上限，不依赖客户端诚实声明长度。

测试直接覆盖 MCP 超限、token 表单超限及声明 Content-Length 超限；但没有独立测试 chunked/无 Content-Length 的流式超限，也没有分别覆盖 consent/revoke 表单超限。此为测试覆盖缺口，非本次发现的代码绕过。

### 2.2 OAuth 限流：实现通过，部署范围受限

源码在四个 OAuth 端点前实施 per-IP 滑动窗口；token 与 revoke 在客户端认证成功后再实施 per-client 限流。限流检查发生在 code/token 状态处理之前，超限响应为 429 并带 `Retry-After: 60`。

测试覆盖 token、revoke、authorize 三个端点的限流结果；未单独覆盖 consent 端点及 per-client 维度。

限流状态保存在 Gateway 实例内的内存字典中，不跨进程共享，也不在重启后保留。因此当前实现只提供单进程/单实例级限流，不能将其描述为多 worker 或多副本全局限流。生产多 worker 部署前需接入共享限流存储或明确约束单实例。

### 2.3 MCP token 复验：代码路径存在，竞态测试未证明

源码顺序为：
- 入口 `_auth()` 首次验证 token；
- `_read_limited()` 读取请求体；
- JSON-RPC 解析和 session 处理；
- 再次调用 `self.validate(ident.get("_tok", ""))`；
- 校验失败或 principal 不一致时返回 401；
- 仅使用 fresh identity 继续处理工具调用。

该二次验证的位置能够覆盖请求体读取期间 token 被撤销或过期的场景。

但 `test_mcp_revalidates_token_at_dispatch` 的实际顺序是：先完整发送一次请求，再撤销 token，随后才发起第二次请求；过期测试也在发起请求前就把数据库 exp 设为 0。两种情况下，首次 `_auth()` 就会拒绝请求，测试没有到达新增的派发前复验位置。测试名称和注释声称验证 dispatch revalidation，但执行事实并不支持该结论。

## 3. 阻塞项 GA-R3-1：补齐真正的读取期间撤销竞态测试

需要增加确定性测试，证明二次校验而不是入口首次校验拒绝请求：

1. 使用可控 ASGI receive/body stream 或等价测试 transport，让 `/mcp` 请求在首次 `_auth()` 成功后暂停于请求体读取阶段；
2. 在暂停期间撤销该 access token（另测可选覆盖过期）；
3. 恢复请求体读取；
4. 断言响应为 401；
5. 断言 Hub MockTransport 未收到工具派发请求；
6. 测试应能证明请求确实通过首次认证并进入 body-read 阶段，而不是在入口就被拒绝。

另建议将 session 创建移到二次 token 验证之后，或证明 token 在初始化请求体读取期间失效时不会留下已创建的 session。当前源码先调用 `_session(... create=True)`，随后才进行 fresh token 校验；失效的 initialize 请求可能留下一个无效 session。

## 4. 测试、CI 与证据边界

- 固定交付 SHA：`355c3e5d6509a8b7a79fd70725ac8a13d968932f`。
- 交付原始输出 `evidence/gateway_audit_fixes_tests.txt`：**45 passed / 39.78s**，含 Starlette/httpx 与 multiprocessing fork 弃用警告。
- 本次复审读取了源码、测试、manifest 和原始输出；未在独立运行环境重新执行测试，45 passed 记为交付方证据。
- Manifest 声明列出源码、测试、报告与测试输出 SHA-256；本次未独立重算全部哈希。
- 固定交付 SHA 的 GitHub Actions push workflow runs：0；combined status entries：0。**CI：BLOCKED。**
- 本轮证据未提供 PostgreSQL 执行结果。**PG：PARTIAL。**
- 交付声明为非生产修改；本复审未执行生产部署或密钥注入。

## 5. 最终 Verdict

**REVISE。**

| 验收项 | 结论 |
|---|---|
| MCP / OAuth 请求体大小硬限制 | PASS（实现）；流式超限测试覆盖不足 |
| OAuth 四端点 per-IP 限流接入 | PASS（实现）；consent 测试缺失 |
| token/revoke per-client 限流 | PASS（实现）；测试覆盖缺失 |
| MCP body-read 后派发前 token 复验 | PASS（源码路径存在） |
| 撤销/过期发生在 body-read 期间的竞态测试 | **REVISE / GA-R3-1** |
| 多 worker / 多副本共享限流 | 未实现，非本轮单实例代码验收项 |
| 本固定 SHA CI | BLOCKED |
| PostgreSQL 验证 | PARTIAL |

本 verdict 仅针对 Gateway OpenCode 审计三项中危修复。补齐 GA-R3-1 的确定性竞态测试并处理 initialize session 创建顺序后，可对该交付重新复审；不代表 Gateway 整体验收、MCP Inspector/平台连通性或生产部署批准。
