# 跨主机多副本共享后端复审 Revision 2

- Verdict: **PASS（限定范围：MR-R1-1 namespace 容量竞态修复及 PG 双连接验证）**
- 固定交付 commit: `ae06705a708205bd0ebdc015383f489f54429372`
- 报告: `parallel/MULTI_REPLICA_REPORT.md` Revision 2
- 实现 SHA: `7c8f260964ed3631f66e39c2afe198a3e0afd3b2`
- 实现分支: `agent/multi-replica-shared-backend`
- 日期: 2026-12-11

## 1. Verdict

**MR-R1-1 已关闭。** Rev2 在每个 namespace 的容量检查与 key 分配前获取 namespace 级 PostgreSQL transaction advisory lock，再按排序获取 per-key advisory locks。该锁序对同一 namespace 的所有 `allow()` 调用一致，使不同新 key 的容量检查和占位串行化；在事务内完成 prune、count、容量判定和插入，保留 all-or-nothing 与满额 fail-closed 行为。

本次 PASS 仅接受这一项修复及交付的隔离 PG 双实例行为证据；不是生产多副本部署验收。

## 2. 固定 SHA 下核查

检查文件：
- `parallel/MULTI_REPLICA_REPORT.md`
- `evidence/MANIFEST_MULTI_REPLICA_REV2.sha256`
- `evidence/multi_replica_rev2_tests.txt`
- `impl-snapshot/app/gateway_shared.py`
- `impl-snapshot/tests/test_multi_replica.py`

### 修复实现

`PgSlidingWindow.allow()` 首先执行：

```sql
SELECT pg_advisory_xact_lock(hashtext('gw_rate_ns:' || namespace))
```

然后按排序获取各 key 的 advisory transaction lock。所有同 namespace 请求共享同一容量门，不同 key 不能再同时读取同一个剩余容量并双双插入。锁随事务结束释放。实现快照与 Rev2 说明一致。

### PG 测试证据

交付日志记录 PostgreSQL 16.2、隔离数据库 `amos_h3_test`：

- `test_two_replicas_one_gateway`：跨副本 OAuth code/token/refresh reuse family revoke、MCP session、事件回放、限流和删除。
- `test_limiter_concurrent_exact`：同 key 并发限流仍恰好放行 limit 次。
- `test_limiter_capacity_race_distinct_new_keys`：预置 7/8 个 key，两个独立 limiter/连接竞争不同新 key；恰好 1 成功、1 拒绝，最终 key=8、hit=8。
- `test_limiter_capacity_race_multikey_no_partial`：两个多 key 请求竞争最后槽位；恰好 1 成功、1 拒绝，最终 key=8、hit=9，失败方新 key 无残留。

完整矩阵 **4 passed / 4.16s / EXIT=0**。容量竞态两项测试另有 **10 轮**重复记录，每轮均为 2 passed。Gateway + platform + integration 回归 **66 passed / 15.40s / EXIT=0**。报告还提供旧实现上的反例：distinct-new-key 竞态 3/3 轮双双放行，支持新测试确实覆盖了原阻塞路径。

审查方检查了源码、测试和原始日志，但没有在独立环境重新启动 PostgreSQL 复跑；manifest 内容已读取，未独立重算全部文件 SHA256。交付仓该 commit 的 push workflow runs 与 combined status 均为空，因此 CI 为 **BLOCKED / 无可见记录**，不宣称 CI PASS。

## 3. 保留的生产前置项（不属于本轮 blocker）

1. **生产入口尚未接线**：`gateway_main.py` 仍需在获批后读取 DSN、构造并注入 `PgBackend`；当前证据来自测试中显式注入 shared backend。
2. **Session TTL 清理**：当前主要依赖访问时惰性过期，生产接线前需落实定时清理、事件表回收及过期 SSE 终止。
3. **跨副本 SSE 容量**：当前通过约 0.25 秒 PG polling；生产前需压测延迟、连接数、查询负载及断连恢复。
4. **数据库运维**：DDL/migration ownership、连接池与超时、最小权限、备份恢复和清理策略尚需部署方案。
5. **部署拓扑**：副本数、负载均衡、共享 DSN/secret 注入与监控尚未生产验证。

上述项目必须在生产部署前另行关闭；本次 PASS 不替代部署审批。

## 4. 最终裁定

**PASS（限定范围）。** Rev1 的唯一代码阻塞 MR-R1-1 已由 namespace advisory transaction lock 修复，且有不同新 key 争抢最后容量槽位、multi-key 无部分写入的真实 PG 测试和十轮重复证据。已验证的跨副本 OAuth/session/事件/限流行为无需因该问题返工。

实现仍在独立分支，待按项目流程合并；本报告不授权生产入口接线、生产 DSN/密钥注入、migration 或生产部署。项目整体仍为 **PARTIAL**。
