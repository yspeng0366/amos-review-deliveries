# Lane A Gateway Revision 4 独立复审

日期：2026-12-11  
固定交付 commit：`10fccffb5b6025fe2903ca1f14d3f38feb2249fb`  
实现快照声明：`06ce0f56d5115fae6cd51d6d47177ed503509465`  
审查对象：`parallel/LANE_A_GATEWAY_REPORT.md` Revision 4、Gateway 源码、Rev4 测试、manifest、原始测试输出。  
Verdict：**PASS（仅限 A-REV3-1 / A-REV3-2 两项阻塞修复；不代表 Gateway 生产验收）**

## 1. 总结

Revision 4 实质关闭了 Revision 3 的两个阻塞项：

- Refresh 消费、重放检测/整族撤销、替代 access+refresh 写入被收敛到单个 `BEGIN IMMEDIATE` 事务，消除了“旧 token 已消费、重放已撤销 family、随后迟到插入新活 token”的事务窗口。
- `/revoke` 现在以 family 为单位原子撤销全部 access 与 refresh token，避免 access 被撤销后仍可 refresh 复活，也避免 refresh 被撤销后既有 access 继续有效。

源代码与测试实现相符；新增的七项测试覆盖八进程并发重复 refresh、顺序重放、错误 client_id、双向 family revoke、幂等/未知 token，以及替代 token 插入失败时的事务回滚。交付原始输出为 26 passed / 19.61s。Revision 3 的两个 family-revoke 测试在旧代码失败、原子性测试因缺少新方法报错的回归对照也与代码差异相符。

因此本轮针对 Revision 3 两个 blocker 判定 PASS。此 PASS 是局部实现验收，不是整个 Gateway 或正式通道验收。

## 2. A-REV3-1：Refresh lifecycle 原子性 — PASS

源码 `OAuthStore.refresh_atomic()` 在同一个 `_atomic()` / `BEGIN IMMEDIATE` 事务中执行：

1. 按 refresh token hash 读取记录；
2. 在事务内核对 client_id；
3. 检测 used/revoked 并对整个 family 撤销；
4. 校验过期；
5. 条件更新旧 refresh 的 used 状态并检查 rowcount；
6. 插入新 access 与新 refresh；
7. 提交事务后才把候选 token 返回给调用方。

`_atomic()` 使用 SQLite 显式事务、WAL、busy_timeout 与 `BEGIN IMMEDIATE`，跨进程写入会由 SQLite 文件锁串行化；异常路径执行 ROLLBACK。错误 client_id 在消费前返回，不会 burn 合法 token。旧的两阶段 peek/rotate/mint 路径已从 Gateway.refresh() 移除。

测试证据：
- 八个独立进程同时对同一 refresh token 发起真实 FastAPI `POST /token`，恰有一个 200、其余七个 400；重放检测后原 access、胜者新 access、新 refresh 均失效。
- 顺序 refresh 后 replay 会撤销 replacement pair。
- 错误 client_id 不消费原 token，合法 client 随后仍能成功 refresh。
- 替代 token 插入发生唯一键冲突时，事务回滚；旧 access 仍有效，旧 refresh 仍可正常 refresh。

结论：Revision 3 的 late-mint race 被结构性消除，不依赖 sleep 或竞态时序。

## 3. A-REV3-2：Family-linked revocation — PASS

`OAuthStore.revoke()` 在单个事务中通过 access/refresh hash 查找 family，再同时更新该 family 的全部 access 与 refresh 行为 revoked。

测试覆盖：
- revoke access 后，该 access 失效且原 refresh 不能再换发 token；
- 先轮换再 revoke refresh，旧 access 与新 access 均失效；
- 重复 revoke 幂等；
- 未知 token / 空 token 返回成功式 no-op；
- 其他 family 不受影响。

行为与交付报告所声明的 family-level policy 一致，两个 Revision 3 阻塞均关闭。

## 4. 新发现：生产前仍需关闭的安全与协议事项

以下不推翻本轮对两个指定 blocker 的 PASS，但均不能被误读为生产就绪。

### A-REV4-1：/revoke 未绑定 OAuth client（生产前阻塞）

当前路由只读取表单中的 `token` 并调用 `self.revoke()`；没有要求 `client_id`，也没有验证 token 所属 client 与请求方一致。Rev4 的 family revoke 扩大了单次 revoke 的影响范围：持有某个 family token 的请求可以撤销该 family，但服务端没有 client ownership check。

建议下一版：
- 对 public client 至少要求并验证 client_id 与 token 记录的 client_id 一致；
- confidential client 按配置要求认证；
- 未知 token 仍按 RFC 7009 保持不泄露 token 是否存在的响应行为；
- 增加缺失 client_id、错误 client_id、跨 client revoke 不得影响其他 client、正确 client 可 family revoke 的测试。

此项必须在正式暴露 Gateway 前关闭。

### A-REV4-2：MCP Streamable HTTP 生命周期仍未实现/验证

当前实现仍主要是单次 `POST /mcp` JSON-RPC 请求响应；没有已证明的 Streamable HTTP GET/SSE 长连接、会话生命周期、Inspector 或真实客户端互操作。不能据此宣称 ChatGPT MCP 客户端已能连接。

### A-REV4-3：生产身份与部署证据仍缺失

- `OAuthStore` 默认路径仍为 `:memory:`；生产数据库路径、目录权限、备份/恢复、进程重启和多实例部署配置尚未验收。
- `subject_provider` 仍是注入接口，真实 ChatGPT 登录会话到 subject 的绑定没有证据。
- ChatGPT 平台 G0 / 自定义 MCP 能力 / Tunnel 均未实测；没有真实用户授权、真实身份签发或双向任务 E2E。
- 当前 CI workflow runs 为 0，combined status entries 为 0；CI BLOCKED。
- PG 证据仍 PARTIAL；本轮新增并发测试针对 SQLite WAL，不等于 PostgreSQL 验证。
- Streamable HTTP、nested schema item/range validation、FORBIDDEN_ARGS strip-vs-reject 一致性仍开放。

## 5. 证据核对

- 固定交付 SHA：`10fccffb5b6025fe2903ca1f14d3f38feb2249fb`
- 实现快照 SHA（交付报告声明）：`06ce0f56d5115fae6cd51d6d47177ed503509465`
- 源码：`impl-snapshot/app/gateway.py`
- 新增测试：`impl-snapshot/tests/test_gateway_lane_a_rev4.py`
- Manifest：`evidence/MANIFEST_LANE_A_REV4.sha256`
- 原始测试输出：`evidence/lane_a_rev4_tests.txt`，26 passed / 19.61s。
- Manifest 声明五个快照文件的 SHA256；交付报告称快照与实现仓文件 cmp 字节一致。本次审查基于交付仓固定 SHA，不声称独立登录实现仓或重跑完整测试环境。
- Push workflow runs：0；combined status entries：0。

## 6. 最终结论

**PASS（limited scope）**：A-REV3-1 refresh lifecycle atomicity 与 A-REV3-2 family-linked revoke 两项 Revision 3 阻塞已关闭。Revision 4 的局部修复可以接受并进入下一阶段准备。

**仍不得宣称 Lane A Gateway 正式完成或可生产部署。** A-REV4-1 client-bound revocation、Streamable HTTP/Inspector/真实客户端、生产 OAuth 持久化与真实 subject provider、G0/Tunnel、CI/PG 证据仍未闭合。

本报告不授权平台注册、Tunnel 创建、真实身份发放、生产部署或任何生产配置变更。
