# 跨主机多副本共享后端复审 Revision 1

- Verdict: **REVISE**
- 固定交付 commit: `c9fcbd84965cbb8dbe49348a670cc686efcd15e3`
- 报告: `parallel/MULTI_REPLICA_REPORT.md`
- 声明实现 SHA: `58b47789fbe34b536f812333fb79c63a50c20337`
- 实现分支: `agent/multi-replica-shared-backend`
- 日期: 2026-12-11

## 1. 总结

本轮双实例实测证明了重要的跨副本能力：PG 共享 OAuth 状态、会话/事件与工具限流均可跨两个独立 Gateway 实例工作；OAuth refresh reuse 家族吊销、会话跨副本读取/删除、SSE 事件回放均有真实 TCP 场景覆盖。Gateway/platform/integration 回归 66 项亦有 EXIT=0 日志。

但 `PgSlidingWindow.allow()` 对 `max_keys` 的容量检查不是全局原子操作。并发请求不同的新 key 时，各事务只锁各自 key，可能同时通过容量检查并插入，超过配置上限。这违反实现文件声称的 bounded key-space / fail-closed 契约，是必须修复的安全与资源边界问题，因此当前不能接受为完整多副本共享后端实现。

## 2. 已核对交付证据

固定交付 SHA 下检查：
- `parallel/MULTI_REPLICA_REPORT.md`
- `evidence/MANIFEST_MULTI_REPLICA.sha256`
- `evidence/multi_replica_tests.txt`
- `impl-snapshot/app/gateway.py`
- `impl-snapshot/app/gateway_shared.py`
- `impl-snapshot/tests/test_multi_replica.py`
- `impl-snapshot/app/gateway_main.py`

### 已通过的限定行为（交付证据）

1. **OAuth 跨实例**：A 签发 authorization code、B 经 HTTP 兑换；B 签发的 token 可在 A 使用；refresh 在 B 轮换后，旧 refresh 在 A 重放触发 family revoke，新 access 在 A 返回 401。
2. **MCP 会话跨实例**：A 初始化的 session 在 B 使用，七工具列表可读；协议版本受检；B 发出的事件可由 A 持有的 SSE stream 通过 Last-Event-ID 回放；B 删除 session 后 A 返回 404。
3. **限流跨实例**：A/B 交替请求共享预算，结果为 `[200,200,200,429]`。
4. **同 key 并发限流**：20 个线程使用两个 limiter 实例竞争同一 key，limit=5 时恰好 5 次通过。
5. 独立 PG 16.2 测试日志：`test_multi_replica.py` 2 passed / 3.46s / EXIT=0；Gateway + platform + integration regression 66 passed / 16.49s / EXIT=0。

上述日志、源码快照和 manifest 已检查；审查方未在独立环境重新启动 PG 复跑，也未独立重算 manifest 中所有 SHA256。私有实现仓 commit 对象及 Actions 无法在当前连接独立查询。交付仓该固定 SHA 的 push workflow runs 与 combined status 均为空，CI 为 BLOCKED，不得宣称 CI PASS。

## 3. 阻塞项

### MR-R1-1：不同新 key 并发时 max_keys 容量可超限

位置：`impl-snapshot/app/gateway_shared.py` → `PgSlidingWindow.allow()`。

当前逻辑：
- 对本次请求中的 key 排序后，逐个获取 `pg_advisory_xact_lock(hashtext(key))`；
- 删除过期 hit / 无活跃 hit 的 key；
- 查询 namespace 当前 `gw_rate_keys` 总数；
- 计算 new keys，检查 `total + len(new) > max_keys`；
- 通过后插入 key 与 hit。

问题：锁是按请求 key 获取的，没有对 namespace 的容量分配/计数执行全局串行化。假设 namespace 已有 `max_keys - 1` 个 key，两个并发事务分别请求不同的新 key：
- T1 只锁 key-A，读到 total=max_keys-1，判定可插入；
- T2 只锁 key-B，也读到 total=max_keys-1，判定可插入；
- 两边都插入并提交，最终 key 数量为 max_keys+1。

同一 key 的并发测试不会触发该竞态。当前 `test_limiter_concurrent_exact` 只用一个 principal key，未覆盖不同新 key 争抢最后容量槽位。

**要求修复：**
1. 在容量检查与新 key 占位之间增加 namespace 级原子保护（例如先获取 namespace advisory transaction lock，再按稳定顺序获取 key locks；或使用带条件更新/唯一槽位的容量分配表）。确保所有同 namespace 新 key 竞争同一容量门。
2. 保持多 key 请求 all-or-nothing、活跃 key 不驱逐、容量满时新 key fail-closed。
3. 新增真实 PostgreSQL 双连接/多进程测试：预置 namespace 到 max_keys-1，两个独立 Gateway/limiter 同时提交不同新 key；必须恰好一个成功、另一个拒绝，最终 key 数量不超过 max_keys。
4. 再增加多 key 混合请求竞争最后槽位的测试，并确认失败事务不留下部分 hit/key。
5. 报告实际观测到的最终 key 数、成功/拒绝数及完整 EXIT=0 日志。

不得仅通过降低 max_keys、增大容量或仅做单线程测试规避。

## 4. 非本次阻塞但生产接线前必须关闭

1. **部署接线尚未完成**：`gateway_main.py` 当前仍调用 `create_app()`，未读取 DSN/构造 `PgBackend`/传入 `shared_backend`。本次验证是显式注入 shared backend 的隔离测试，不代表当前部署入口已经启用多副本模式。按报告授权边界，生产接线与部署仍需单独批准。
2. **会话 TTL 清理**：`PgSessionStore.get()` 在读取时惰性删除过期 session；没有常驻清理任务。生产接线前应明确清理频率、过期 SSE 终止和事件表回收策略。当前 `events_after()` 只检查 session 是否存在，没有单独检查 expires。
3. **跨副本 SSE**：靠 0.25 秒 PG polling 实现，不是即时推送；应把轮询延迟、PG 连接数/查询负载、断连恢复作为容量测试指标。
4. **数据库运维**：共享表 DDL 当前在 `PgBackend` 初始化时执行；生产接线前应将 schema ownership、migration/versioning、连接池/超时、权限最小化、备份恢复与表清理纳入部署方案。
5. **CI/PG 证据**：本次日志是交付证据，审查方未独立复跑；CI 无可见 workflow/status。

以上生产接线事项不改变本次对双实例行为测试的肯定，但不能被解释为生产 HA 就绪。

## 5. 复审裁定

**REVISE — MR-R1-1 必须关闭后重新复审。**

已证明的 OAuth、session/event 和基本限流跨副本行为无需推倒重做；下一版聚焦修复 namespace 容量竞态并补足 PG 争抢最后容量槽位测试。生产入口接线、TTL 清理、SSE 负载/延迟、DB 运维仍保留为部署前置项，不要与本次代码修复混为一谈。

本报告不授权合并至 master、生产 migration、生产 DSN/密钥注入或部署。
