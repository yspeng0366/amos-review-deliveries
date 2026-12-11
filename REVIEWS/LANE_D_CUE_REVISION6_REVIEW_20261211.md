# Lane D Revision 6 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`d0ad7a06e995572d6c35de088c6d093f561051ed`
- 交付文件：`parallel/lane-d-cue.md`
- 实现快照声明：`5beb3a98a4d83513a487ad0d2933bfd4dcbf27ae`（仅新增 Rev6 测试，无生产源码变更）
- Verdict：**PASS（限定范围）**

## 结论

Revision 6 充分关闭 Revision 5 的阻塞项 D-R5-1。新测试不再把带旧 `expected_revision` 的冲突测试冒充“旧客户端无 revision 写入”测试，而是真正建立双进程交错：进程 A 先读取并持有旧 ORM 对象，进程 B 提交 CAS 状态迁移，进程 A 随后调用不传 `expected_revision` 的旧式 `set_status`。测试验证旧写入者基于新状态串行完成，而不是把旧 ORM 快照覆盖回去。

SQLite 和 PostgreSQL 16 均有对应通过记录；测试断言覆盖最终状态、submit capability 不变量、revision 精确增量，以及审计 action 集合精确一次。就 D-R5-1 的修复范围，判定 PASS。

## D-R5-1 关闭证据

### 1. 真正的 no-revision legacy writer 交错

文件：`impl-snapshot/tests/test_lane_d_rev6_legacy_interleave.py`

- 子进程 A 先读取 Cue 的旧状态（`unverified`、`submit.verified=false`、旧 revision），输出 READY 后暂停。
- 子进程 B 使用旧 revision 执行 CAS transition，将 Agent 迁移为 `healthy` 并将 submit 标记 verified，完成提交。
- A 恢复后调用 `reg.set_status(db, "cue", "degraded")`，调用中没有传入 `expected_revision`。
- 断言 A 的写入成功，并得到 `degraded`、revision = 初始 revision + 2、`submit.verified=false`。
- 独立 CHECK 子进程核对最终状态，并精确断言审计 action 集合为 `agent.register`、`agent.transition`、`agent.status.degraded`，每项各一次。

这与 Rev5 原有的 stale-`expected_revision` → CONFLICT 测试是不同场景；Rev5 测试仍保留，没有被新测试替代或删除。

### 2. 实现路径核对

固定快照中的 `app/registry.py` 与此前 Rev5 已审查的实现一致：

- `_claim()` 先 `expire_all()`，再通过单条条件 UPDATE 原子递增 revision；有 expected revision 时匹配旧 revision，无 revision 的旧客户端仍执行原子 claim。
- UPDATE 成功后再次 `expire_all()` 并加载新 Agent，后续状态/能力修改基于 fresh row。
- `set_status()` 离开 `healthy` 时，在同一事务内清除 `submit.verified`。
- 状态修改和审计记录在同一事务提交。

Rev6 没有改动生产源码；本轮验收针对新增交错测试对既有实现行为的证明，不扩大为对整个 Registry 的重新验收。

### 3. 测试证据

交付仓提供的原始输出：

- SQLite：**4 passed**，包含 Rev6 no-revision 交错、Rev5 stale-revision 双进程冲突、五类 stale writer 冲突和 sequential no-revision 测试。
- PostgreSQL 16：**2 passed**，包含 Rev6 真 legacy 交错与 Rev5 stale-revision 双进程测试。
- PG 使用 pg_guard 创建隔离临时数据库；证据明确标注非生产环境。

我已读取并检查测试源码、实现快照、原始测试输出和 Rev6 SHA256 manifest。测试是在交付环境执行的证据；当前复审环境没有运行该私有实现仓的能力，因此不把它描述成复审侧独立重跑。

## CI / 全局状态

- 交付仓固定 commit 的 push workflow runs：未发现可访问记录；combined status 为空。
- 本交付明确不宣称 CI PASS。
- 实现仓为私有仓，当前 GitHub 连接器无法独立读取其固定 SHA 和 workflow 运行详情。
- 因此本 verdict 仅接受 D-R5-1 的 SQLite + PG16 定向交错测试证据；不代表 Lane D 全量 CI、全局 PG/CI 或整仓测试通过。全局状态继续以泳道 B/H 的独立证据为准。

## 未覆盖范围与状态

- 本轮 no-revision 双进程交错直接覆盖 `set_status`；其他 mutation entry points 的统一 claim 行为沿用 Rev5 已审实现，不声称 Rev6 对每个入口都重复执行了同类双进程交错。
- Cue 仍为 `unverified`；L1 FAILED、L2–L5 UNVERIFIED。
- 未注入任何 Provider Key，未调用真实 Manus，未改生产 VPS，未执行生产部署。
- Adapter 假传输测试和注入脚本历史审查不因本轮 D-R5-1 通过而自动获得新的真实联通验收。

## 后续建议

D-R5-1 可关闭，不需要再为同一缺口重复设计 Revision 7。下一步应转向真实集成验证的准备与全局 CI/PG 收敛；Cue Key 注入、真实 Manus 调用和生产变更仍需各自的独立授权，不属于本次 PASS。

## 授权边界

本 verdict 仅接受泳道 D Revision 6 的非生产测试交付。未授权密钥注入、真实 Provider 调用、生产配置变更、生产部署、生产迁移、R11、M2-1B 或其他 Provider onboarding。
