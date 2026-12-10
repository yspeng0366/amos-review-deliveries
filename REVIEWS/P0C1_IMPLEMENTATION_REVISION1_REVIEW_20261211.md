# P0-C1 实施独立复审报告

- 日期：2026-12-11
- 审查仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`f4b51cca16e230ff51c085ee88675fb3d747a505`
- 交付报告：`P0C1_DELIVERY_REPORT.md`（blob `b3179d7aabf787f589a204205846190dba219708`）
- 实现快照：实现仓 `yspeng0366/amos-hub-impl` HEAD `8017f422543d27db2e0b756740219f31ba4325f0`；交付快照位于 `impl-snapshot/`
- 证据文件：`evidence/p0c1_tests.txt`（blob `372b89976dd0de17826a3620365857cda6aad3dc`）
- 方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`

## Verdict

**NEEDS REVISION — P0-C1 主体代码与基础测试已交付，但尚未满足 Rev5 §6/§10 的关键并发与运行验收条件；发现租约状态写入缺少统一行锁/条件更新、跨进程及 scanner 测试证据与报告描述不符，以及启动配置/连接池预算门禁未接入。P0-C1 不予验收通过。**

本报告只针对上述固定 commit，不审查 master 后续漂移。

## 1. 阻塞项

### C1-R1：租约状态变更没有按合同串行化，取消/result 竞态未被可靠定版

位置：
- `impl-snapshot/app/lease.py`：`validate_lease()`
- `impl-snapshot/app/p0c_api.py`：ack、renew、progress、result、release、cancel-ack
- `impl-snapshot/app/p0b_api.py`：ChatGPT cancel

代码检查发现：
- `validate_lease()` 使用 `db.get(Task, task_id)` 读取任务，没有 `SELECT ... FOR UPDATE`。
- 通过校验后，多个端点直接修改 ORM 对象并提交；没有以 task_id + owner + lease_id + fencing_token + 合法状态为条件的 compare-and-swap UPDATE。
- ChatGPT 的 `cg_cancel()` 经 `own_task()` 普通查询后直接写入 `cancel_requested`/终态，也没有与 Muse result/cancel-ack 共用同一任务行锁。

因此，两个并发事务可能都基于同一旧状态完成校验，再分别写入结果或取消状态；“先提交者胜、后到者 409”的合同语义尚未由代码结构保证。当前 SQLite cancel 流测试是顺序调用，PG-16 取消/result 并发测试没有出现在交付证据中。

**要求：**
1. 所有 lease-bound 状态变更及 ChatGPT cancel 对同一 task 使用一致的行锁协议（或等价可靠 CAS），在锁内重新校验状态、owner、lease、fencing、execution 和 deadline。
2. 确保事件、receipt、outbox 与状态变更在同一事务提交。
3. 补真实 PostgreSQL 多进程/独立连接竞态测试：cancel-ack vs result、强制取消 vs result、release/renew vs reclaim；每组断言恰一方成功、另一方冲突，终态唯一且 fencing 不回退。

### C1-R2：PG-21 至 PG-24 的实际测试没有覆盖交付报告声称的跨进程/真实进程场景

位置：`impl-snapshot/tests/pg_p0c_scenarios.py`、`evidence/p0c1_tests.txt`。

逐项核对：
- **PG-21** 标注“cross-process rate limit”，但代码只在当前测试进程中对同一个 `db` 顺序调用 `check_claim_rate()` 五次；没有启动第二进程，也没有并发 barrier。
- **PG-22** 长轮询槽位测试在同一进程内顺序调用 `acquire_slots()`，没有独立进程同时抢占，也没有真实 HTTP 长轮询连接/断开场景。
- **PG-23** 混合 G 测试只在同一进程修改环境变量、调用 `ensure_config()` 与 `change_g()`。没有启动第二个配置不同的实例；切换前已释放 PG-22 的槽位，没有验证“存量请求持槽时 draining→归零→切换”；也没有验证变更进程中途崩溃或排空超时恢复。
- **PG-24** 直接调用 `app.scanner.run_once(db)` 两次。没有启动 `app.scanner.main()` 真实进程，没有验证 ≤30 秒 deadline SLA、进程 kill/restart、双 scanner advisory-lock 单例或重启后不重复裁定。

所以 evidence 中“PG-21 cross-process”“PG-23 mixed-G rejection + drain switch”“PG-24 scanner adjudication idempotent”这些标签超出了实际测试覆盖。它们可作为单进程/函数级测试结果保留，但不能计为 Rev5 要求的 PG 多进程和 scanner 真实进程验收通过。

**要求：**
1. PG-21 使用两个独立 OS 进程/连接，共享同一 principal 与小阈值，证明总量限额不会因进程分离而翻倍。
2. PG-22 增加真实并发槽位竞争和 HTTP 长轮询等待、超限、断开释放测试。
3. PG-23 使用两个真实独立实例/进程验证双向混合 G 启动拒绝；在旧 G 槽位确实被持有时执行缩容/扩容；覆盖 draining 中途 kill、排空超时及恢复，并采样证明任一时刻活跃数不超过当时生效 G。
4. PG-24 启动真实 scanner 进程，使用短间隔/短 deadline 注入验证 ≤30 秒裁定；kill 后重启，验证不重复裁定；启动第二 scanner 验证 advisory-lock 单例。
5. 更新 evidence 标签，只把真正完成的场景标为 PASS；未执行的保持 BLOCKED/PARTIAL，不得沿用过宽的 PASS 描述。

### C1-R3：集群 G 启动门禁与连接池预算校验没有接入应用启动

位置：
- `impl-snapshot/app/api.py`：`_startup()`
- `impl-snapshot/app/rate_limit.py`：`ensure_config()`、`assert_pool_budget()`
- `impl-snapshot/app/db.py`：`create_engine()`

代码检查发现：
- API startup 只调用 `init_db()` 和启动 audit outbox deliverer；没有调用 `ensure_config()`，也没有调用 `assert_pool_budget()`。
- `ensure_config()` 目前只会在第一次长轮询请求发现配置行缺失时，由该请求递归调用；这不是 Rev5 规定的实例启动 fail-fast 门禁。
- `assert_pool_budget()` 定义了预算公式，但仓库中未见调用点。
- `db.py` 的 `create_engine(DATABASE_URL, ...)` 没有把 `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` 配置应用到实际 Engine。当前 helper 默认预算值（pool 20 + overflow 10）并不代表实际连接池配置。SQLAlchemy QueuePool 默认值通常为 pool_size=5、max_overflow=10，低于 Rev5 对默认 G=16、R=7 的 `pool_size >= 7`、`pool_size + max_overflow >= 23` 要求。

运行时 `acquire_slots()` 对配置行的检查可阻止不匹配实例成功占用长轮询槽位，但它不能替代方案要求的启动拒绝，也不能证明普通 API/scanner 保留连接预算。

**要求：**
1. 在应用启动路径中完成配置单行初始化/读取和本地 G 一致性校验；draining 或不一致时实例启动失败。
2. 将 pool_size/max_overflow 的环境配置真正传入 `create_engine()`，并在启动时按当前集群 G + R=7 验证实际 Engine pool 配置。
3. 增加启动测试：G 不匹配、draining、pool_size 不足、总连接预算不足均必须 fail-fast；合法配置可启动。测试需覆盖真实 PostgreSQL 配置行。

## 2. 已确认完成或方向正确的部分

- 交付包含 P0-C1 独立实现快照、manifest、迁移 007、API、租约核心、限流/槽位模块及测试文件。
- SQLite 新增 P0-C1 测试记录为 8 passed；全套记录为 274 passed、5 skipped、2 failed，随后修正 offline guard 后仅报告针对 `test_alembic_url.py + test_p0c_claim.py` 的 10 passed。尚未提供修正后全套回归的重新运行记录。
- PG16 临时库迁移 up→down 006→up 的执行入口存在，交付记录声称迁移和 PG 新增场景整体测试通过；本报告不把这项摘要扩张为完整 migration 独立验收，后续应保留原始逐步输出。
- claim 同请求 ID 的双进程场景（PG-20）和并发 claim 无双领（PG-19）确有独立子进程代码，方向与方案一致。
- 迁移 007 的 task_type nullable 回填、claim_requests、lease_receipts、rate_limit_buckets、long_poll_config、long_poll_slots 等结构已纳入快照。
- CI 无 workflow runs、无 status checks：**CI BLOCKED**。PostgreSQL 覆盖只能标记 **PARTIAL**，不能写成整体 PG PASS。
- 未发现 C2 Artifact 上传、生产迁移/部署、R11 或 M2-1B 被纳入本次交付；保持原范围边界。

## 3. 下一轮交付要求

请提交 P0-C1 Revision 2，至少关闭 C1-R1、C1-R2、C1-R3；同时补齐修正后全套 SQLite 回归结果与 PG 原始输出。保持 P0-C1 范围，不扩展到 C2 或其他阶段，固定 SHA 后暂停复审。

## 4. 授权边界

**P0-C1：NEEDS REVISION，不予验收通过。**

- 不得将本版合并为已验收的 P0-C1。
- 不得执行生产部署、生产迁移或在生产数据库运行 migration 007。
- 不得启动 P0-C2 Artifact 上传、R11、M2-1B、P0-D/E/F 或 Provider onboarding。
- 本轮复审不撤销既有方案设计 PASS；但方案 PASS 不等于实现 PASS。
- 修订后仍须固定 SHA 独立复审；在 C1 获得 PASS 前，保持当前交付状态，不推进下游阶段。
