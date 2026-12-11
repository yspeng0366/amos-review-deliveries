# 泳道 D Cue Revision 4 独立复审

日期：2026-12-11  
固定交付 commit：`e578639e9102b8da665151dfc596c299d17cb11c`  
审查对象：`parallel/lane-d-cue.md` Revision 4、Hub registry/API/schema 快照、verifier/inject 脚本、CAS 与脚本测试、manifest 和原始输出。  
Verdict：**REVISE（verifier 单次 CAS 和 CAS-vs-CAS 竞争通过；D-REV3-1 尚未完全关闭：旧 registry 写入路径仍可与 CAS 发生 lost update）**

## 1. 总结

Revision 4 对 Revision 3 的核心问题做出了正确方向的修复：
- Hub 新增 `POST /agents/{id}/transition`，用 `expected_revision + expected_status` 做条件 UPDATE，再在同一事务替换 capability、写 AuditLog 并提交。
- verifier 的 `set_registry()` 已改成一次 CAS 直达目标状态；409 重新读取，模糊响应继续按服务端观察态对账。
- 旧的 status/capability 写入路径增加了 submit.verified 不变量约束。
- CAS 测试报告 4 passed；脚本测试报告 47 passed。

但关键竞态没有完全消除：旧写入路径 `set_status()`、`replace_capabilities()` 和 API 的普通状态/能力更新仍是“先读 ORM 对象、后按主键写回”的普通更新，没有 expected_revision 条件、行锁或 SQLAlchemy version column。它们可与新 CAS endpoint 并发。当前双进程测试是两个进程都调用 `transition_agent()` 的 CAS-vs-CAS 竞争；第二写入者 interleave 测试则是同一测试线程先完整执行 legacy downgrade，再执行 CAS。没有覆盖 legacy writer 先读取旧 revision、CAS 提交后 legacy writer 再 flush/commit 的危险顺序。

在 PostgreSQL 等允许该交错发生的数据库上，旧 ORM 更新可能按主键覆盖 CAS 已提交的新状态/能力，形成 lost update；revision 也可能被旧对象写回。因而“任意第二写入者都无法覆盖”的结论仍未证明，D-REV3-1 不能判定关闭。

## 2. 分项 Verdict

### D-REV3-1：Hub 服务端原子 CAS — PARTIAL / REVISE

**本轮已通过部分：**
- `transition_agent()` 使用 SQL 条件 `UPDATE`，同时匹配 agent_id、revision、status 且排除 revoked。
- rowcount != 1 时 rollback 并返回 RegistryConflict；API 转为 409，带 current_revision/current_status。
- 状态更新、capability 删除/插入、manifest 校验、AuditLog 和 commit 位于同一数据库事务。
- 新接口拒绝 `submit.verified=true` 且目标 status 非 healthy。
- verifier 的新路径每轮先 GET 最新 registry，再发一次 transition；409 不盲目重试旧写入，而是重新读取。
- CAS-vs-CAS 两个独立进程使用同一 expected revision 时，测试报告恰好一个 WIN、一个 CONFLICT。

**仍然存在的阻塞 D-REV4-1：legacy write paths 未纳入 CAS/锁保护。**

代码检查确认：
- `set_status()` 通过 `db.get(Agent,...)` 读取 ORM 对象，修改 status/revision 和 capability，再由 `db.flush()` / commit 写回；没有 WHERE revision = expected_revision。
- `replace_capabilities()` 同样先读取 Agent，再删除/插入 capability 并增加 revision；没有 CAS 条件。
- `update_agent()` 也以普通 ORM 对象更新并递增 revision。
- 现有 `POST /agents/{id}/status`、`PUT /agents/{id}/capabilities` 等旧 API 路径仍可调用这些 service 方法。
- 新 CAS 测试的两个独立进程都调用 `transition_agent()`；`test_second_writer_downgrade_between_read_and_cas` 则在同一 session/线程中先完成 `set_status()`，再调用 CAS。两者都没有覆盖旧写入方持有 stale ORM state、CAS 先 commit、旧写入方后 flush 的并发顺序。

可能的丢失更新时序：
1. Legacy writer 读取 agent revision=N、status=S，并在 ORM session 中保留旧对象。
2. CAS writer 执行条件 UPDATE，revision N→N+1，替换 capabilities 并提交。
3. Legacy writer 根据旧对象执行普通 ORM UPDATE（仅按 agent_id 主键匹配），把旧状态/旧 revision+1 写回；能力行也可能与 CAS 新集合交错。
4. CAS 已提交的状态变更被覆盖，或 revision 无法反映实际写入次数。

这不是对 CAS SQL 本身的否定，而是所有并发写入路径没有统一并发控制。SQLite WAL 的行为也不能替代 PostgreSQL 交错测试；当前测试没有提供 PG 证据。

**要求：**
- 将所有 registry mutation 统一到一个 CAS/锁服务；旧 endpoint 也必须携带 expected_revision，或在 service 内使用 `SELECT ... FOR UPDATE` / SQLAlchemy optimistic versioning，不能继续无条件按主键写回。
- 对 `update_agent`、`set_status`、`replace_capabilities`、`transition_agent` 做统一 revision 增量与事务审计。
- 增加真正的双进程交错测试：进程 A 先读取旧对象并暂停；进程 B 完成 CAS commit；进程 A 恢复并尝试旧路径写入。断言 A 必须收到 conflict/retry，而不是覆盖 B；检查 status、capability 集合、revision 和 AuditLog 一致。
- 在 PostgreSQL 上执行同样测试；SQLite 通过不能替代 PG 并发证据。
- API 兼容策略要明确：旧客户端不提供 revision 时，应拒绝并要求回读，或由服务端安全地锁行后更新，不能静默降级为无 CAS 写入。

### D-REV4-2：verifier 单次 CAS — PASS（脚本层、模拟 Hub 范围）

**通过：**
- `set_registry()` 每轮 GET 后只调用 `POST /agents/cue/transition`，同时提交状态和 capability，不再有两次 HTTP 写入之间的窗口。
- 409 时回到循环重新 GET；5xx、408、429 和 transport uncertainty 按模糊结果处理，再读取服务端观察态。
- 终态仍会再 GET 验证目标状态。
- 旧测试矩阵改用 transition endpoint；新增并发写入 interleave 模拟测试。
- 47 项脚本测试输出已交付。

**限制：**
- 脚本测试使用内存假 Hub，不能证明真实 Hub 部署已包含新 endpoint，也不能证明生产 API 的并发语义。
- 依赖真实 Hub 的服务端并发控制，故 D-REV4-1 未关闭前，verifier 单次 CAS 不能提升为端到端并发验收。

### D-REV4-3：旧写入路径不变量 — PASS（顺序路径、非并发保证）

**通过：**
- `set_status()` 离开 healthy 时，在同一事务清除 submit.verified。
- `replace_capabilities()` 拒绝非 healthy 状态下 submit.verified=true。
- CAS transition 同样检查目标 status/capabilities 组合。
- 测试覆盖旧路径顺序调用与非法组合拒绝。

**限制：**
这些检查防止顺序调用制造非法状态，但不能解决前述 stale ORM writer 与 CAS 交错。不要将顺序路径 invariant 测试解释成多写者原子性证明。

### D-REV4-4：注入脚本与安全边界 — PASS（非生产模拟范围）

- inject 脚本保持 Revision 3 已审查的 Key stdin 通道、原子 .env 替换、备份、健康检查、rollback 分级退出码。
- verify 脚本 SHA-256：`c8e347eb2ff2fd26a6243df87617549e91bdf9cf416dc4c0d3e216bcad8b879c`。
- inject 脚本 SHA-256：`5d2253140cf5d84c88119332aa6c3d14e51146a8418b5f0f34d8ea778a271043`（沿用 Rev3）。
- 本轮 47 项脚本测试报告通过，覆盖 CAS conflict、响应丢失、回滚和 Key 不泄露等已有行为。
- 本轮没有注入真实 Key、没有调用真实 Manus、没有触碰生产 VPS；因此只接受为隔离测试结果。

## 3. 测试与交付证据

- 固定交付 SHA：`e578639e9102b8da665151dfc596c299d17cb11c`
- CAS 测试：`evidence/lane_d_rev4_cas_tests.txt`，4 passed / 24.62s。
- 脚本测试：`evidence/lane_d_rev4_script_tests.txt`，47 passed / 17.20s。
- Manifest：`lane-d/MANIFEST_LANE_D_REV4.sha256`，列出两脚本、测试、Hub 源码快照和输出文件 SHA-256。
- 本轮复审检查了固定 SHA 的报告、源码、测试与原始输出；未声称在独立环境重新执行测试或登录实现仓重新核验。
- GitHub push workflow runs：0；combined status entries：0。CI 状态 **BLOCKED**。
- PG 并发证据未提供；本轮 CAS race 是 SQLite 文件 DB。PG 状态保持 PARTIAL。
- Cue 仍 unverified；L1 FAILED、L2–L5 UNVERIFIED。没有真实 Manus 或生产链路证据。

## 4. 最终 Verdict 与下一步

**REVISE。**

| 项目 | 本轮结论 |
|---|---|
| Hub transition CAS endpoint | PASS（CAS-vs-CAS 限定范围） |
| verifier 单次 CAS | PASS（脚本/模拟 Hub 范围） |
| 旧 status/capability 顺序不变量 | PASS（非并发范围） |
| 所有 registry writer 的并发原子性 | REVISE，旧 ORM 写路径未 CAS 化 |
| PostgreSQL 并发证据 | PARTIAL / 未提供 |
| 注入与真实 Cue 验收 | 未授权、未执行 |

下一版只需聚焦一个核心修复，不要重做 verifier：
1. 统一 registry 所有写入口的 CAS/行锁/乐观版本控制，尤其 `update_agent`、`set_status`、`replace_capabilities`。
2. 补 legacy-vs-CAS stale-read 双进程交错测试，并在 PostgreSQL 上执行。
3. 保留现有 transition endpoint、verifier 单次 CAS、47 项脚本测试；只补必要回归。
4. 待复审通过后，再由用户单独授权真实 Key 注入；本轮不构成注入或生产部署授权。

状态保持非生产。当前不应宣称 D-REV3-1 已完全关闭，也不应将 Cue 标记为 verified 或宣称 L1–L5 已验收。
