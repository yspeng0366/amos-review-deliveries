# Lane A Gateway Revision 3 独立复审

日期：2026-12-11  
固定交付 commit：`05862708029ce854a726fe79a8e3e5043aa49908`  
实现快照声明：`ade38df1c3c854838df9d752b38646fa97809557`  
审查对象：`parallel/LANE_A_GATEWAY_REPORT.md` Revision 3 节及该固定 commit 中的 Gateway 源码、Rev1/Rev2/Rev3 测试、manifest 和原始测试输出。  
Verdict：**REVISE**

## 1. 结论

Revision 3 对 Revision 2 的三个明确阻塞项作出了实质修复：工具级 OAuth scope 检查已经接入实际 dispatch 路径；授权码与 refresh grant 均要求 client_id 并精确匹配；授权码/consent 单次消费与 refresh token 标记使用 SQLite `BEGIN IMMEDIATE` 跨进程串行化。新增的负向测试和八进程竞争测试方向正确。

交付快照报告 19 项测试通过，证据文件与源码、测试均已包含在固定交付包内。对照本次交付 commit 查询，GitHub Actions push workflow runs 为 0，combined status 也为空，因此 CI 仍是 **BLOCKED**；测试证据是交付包内的本地运行记录，不等于 CI 通过。

本轮仍发现刷新令牌生命周期存在可利用的并发窗口，以及撤销端点未按 token family 联动撤销的问题。故不能对 Gateway/OAuth 整体给 PASS。

## 2. Revision 2 阻塞项复核

### A-REV2-1：scope enforcement — 已关闭

`TOOL_SCOPES` 为七个工具分别指定 scope；`/mcp` 的 `tools/call` 将已验证 token scope 传给 `call_tool()`，在 Hub 请求前检查，不足时返回 403。新增测试覆盖只读 token 无法 create/cancel/download、cancel-only 无法读取、create scope 不允许 cancel，并断言拒绝请求没有到达 mock Hub。

### A-REV2-2：client_id 必须绑定 — 已关闭

`exchange()` 和 `refresh()` 均先拒绝缺失 client_id，并执行精确匹配。测试覆盖缺失与错误 client_id；错误 client_id 不消耗授权码/refresh token，正确 client_id 随后仍可兑换/刷新。

### A-REV2-3：跨进程单次消费 — 基本关闭

`pop_code()`、`pop_consent()`、`rotate_refresh()` 使用 `BEGIN IMMEDIATE`，并在同一事务内执行读取和删除/CAS 更新。八个独立进程分别竞争 code、consent nonce 和 refresh token，测试断言每组恰好一个成功者。SQLite 同文件写锁足以覆盖该实现的跨进程竞争模型。

注意：这证明的是 store 层的单次消费/CAS，不证明 refresh endpoint 从旧 token 消费到新 token 签发的整个生命周期原子。

## 3. 必须修复的阻塞项

### A-REV3-1：refresh rotation 与新 token 签发不是同一事务，存在 family-revocation 竞态

当前 `Gateway.refresh()` 顺序为：

1. `peek_refresh()` 查询 client 绑定；
2. `rotate_refresh()` 在独立 `BEGIN IMMEDIATE` 事务中将旧 refresh 标记 used 并提交；
3. 检查结果后调用 `_mint()`；
4. `_mint()` 又通过两个独立 `_x()` 操作分别插入新 access 与 refresh 记录。

第二个并发请求可在第一个请求完成第 2 步后、完成第 3/4 步前进入 `rotate_refresh()`。它会把旧 token 识别为 reuse，并撤销当时已存在的 family access/refresh 记录；但第一个请求随后仍会插入新的 access/refresh 记录。结果是：重放触发了 family revoke，然而新签发的 token 在撤销之后落库，可能继续有效。

当前跨进程测试只直接调用 `OAuthStore.rotate_refresh()`，断言一个 store-level winner；没有并发请求 `POST /token` 的端到端测试，也没有断言 replay 后 family 中任何 token 都不能继续使用。

**要求：** 将 refresh token 消费、重用检测/整族撤销、replacement access+refresh 的写入收敛到同一个数据库事务/原子 store 方法；并新增多进程或多连接端到端测试，真实并发调用 refresh endpoint，断言最终状态符合唯一成功且重放后整族均失效，不存在迟到插入的有效 token。不能只增加锁在单个 Gateway 进程内。

### A-REV3-2：/revoke 没有按 token family 联动撤销

`OAuthStore.revoke(tok)` 只分别尝试以同一个 token hash 更新 access 表和 refresh 表；access 与 refresh 是不同随机 token，因此撤销 access token 不会撤销对应 refresh token，后者仍可刷新并签发新的 access token。反过来，撤销 refresh token 也不会撤销同 family 已签发的 access token。现有测试只证明 access token 本身被标记 revoked，没有验证 refresh 不能复活会话或 family 失效。

**要求：** 以 RFC 7009 兼容语义明确实现 access/refresh token 撤销策略；至少按 token family 联动撤销相关 refresh 与 access 记录。补充 HTTP `/revoke` 测试：撤销 access 后不能通过其 refresh token 获取新 access；撤销 refresh 后相关 access 也按既定策略失效；重复撤销保持幂等。若设计决定采用不同策略，需写清协议语义并提供等价的安全证明。

## 4. 非阻塞问题 / 后续验收项

1. `Gateway` 类中额外定义了一个 `peek_refresh()`，但它访问 `self._lock`、`self.db`；这两个属性实际属于 `OAuthStore`，该方法一旦被调用会抛出 AttributeError。目前刷新路径调用的是 `self.store.peek_refresh()`，因此此死代码尚未触发。应删除或改为委托，避免后续误调用。
2. 工具参数 schema 的 `array`/`object` 目前只校验顶层 Python 类型，未校验数组元素、嵌套对象结构和字段边界；`limit` 等整数也没有范围约束。顶层 allowlist 已比 Rev2 安全，但不能将其描述成完整 JSON Schema 验证。建议补充 item/property/range 约束。
3. `FORBIDDEN_ARGS` 中的身份字段被静默剥离，而不是作为非法参数拒绝。当前不会把这些字段转发给 Hub，身份覆盖风险已被阻断；但严格 schema 的行为应保持一致，建议拒绝并记录异常调用，而非静默接受。
4. 仍未实现/证明 MCP Streamable HTTP GET/SSE 生命周期、session/resumption/server-initiated notifications，也没有 MCP Inspector 或真实 MCP client 会话证据。
5. subject_provider 仍是注入接口；真实登录态绑定、生产 OAuth SQLite 文件路径/权限/备份与多实例部署配置未验收。
6. 真实 ChatGPT 平台 G0、Tunnel、Hub 实际联通均未验证；不得据此宣布 ChatGPT↔Hub 链路已打通。
7. CI：本固定交付 commit 的 push workflow runs = 0，combined status = 0 entries，维持 BLOCKED。PG 状态仍 PARTIAL。

## 5. 证据与审查范围

- 固定交付 commit：`05862708029ce854a726fe79a8e3e5043aa49908`
- 实现快照声明：`ade38df1c3c854838df9d752b38646fa97809557`
- Gateway 源码：`impl-snapshot/app/gateway.py`
- 新增测试：`impl-snapshot/tests/test_gateway_lane_a_rev3.py`
- 历史测试：`impl-snapshot/tests/test_gateway_lane_a.py`、`impl-snapshot/tests/test_gateway_lane_a_rev2.py`
- Manifest：`evidence/MANIFEST_LANE_A_REV3.sha256`
- 原始输出：`evidence/lane_a_rev3_tests.txt`
- 交付记录：19 passed，12.06s，1 Starlette/httpx deprecation warning。
- GitHub Actions：push runs 0；combined status entries 0。

## 6. Verdict 与下一步

**REVISE — Revision 3 对 Revision 2 三个指定 blocker 的修复在代码层面基本成立，但 refresh 生命周期的端到端竞态与 family 撤销缺陷仍阻止 OAuth Gateway 验收。**

下一版只需优先关闭 A-REV3-1、A-REV3-2，补齐端到端并发/撤销测试；不需要重做已通过的 scope enforcement、client_id 绑定和单次消费实现。

本报告只审查固定交付快照。未连接真实 ChatGPT、未接入真实 Hub、未创建 Tunnel、未改生产配置、未部署，也不构成生产上线批准。CI 仍 BLOCKED，PG 仍 PARTIAL。
