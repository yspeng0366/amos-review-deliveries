# P0-C Scheme Revision 5 独立复审报告

- 日期：2026-12-11
- 审查仓库：`yspeng0366/amos-review-deliveries`
- 固定审查 commit：`4161600a87d2166577f6d730701a826a6e1e3e69`
- 审查文件：`P0C_SCHEME.md`
- 文件 blob：`69a6b1d8e13d086941adc5ecf1516a7e34bea51c`
- 前序报告：`REVIEWS/P0C_SCHEME_REVISION4_REVIEW_20261211.md`（审查对象 `fc0d97836f7c01e0f53c3e8613f2b4d01d8301e4`）

## Verdict

**PASS — P0-C 方案设计通过。Revision 5 已充分关闭 R4-1：全局长轮询上限 G 具备数据库集群级权威配置、实例启动/运行期一致性门禁，以及先排空再切换的可恢复协议。**

**授权边界：本 PASS 仅表示方案设计审查通过，不等于 P0-C1/P0-C2 实施授权。** 按方案自身授权条款，P0-C1/P0-C2 编码、migration 007、任何数据库升级仍须用户另行明确批准；生产部署、scanner 常驻部署、R11/M2-1B、P0-D/E/F 与 Provider onboarding 均未获授权。

本报告只审查上述固定 commit，不把 master 后续变化纳入结论。

## 1. Revision 4 阻塞 R4-1：已关闭

Revision 5 在 §4.7、§5.8、§6.22 建立了完整的一致性链：

1. **集群级权威值**：新增单行 `long_poll_config`，以 `active_g` 为全体实例唯一生效值，配套 `config_epoch`、`state`、`pending_g`；`long_poll_slots` 保存取得槽位时的 epoch。进程环境变量只声明期望值，不再独立决定容量。
2. **启动门禁**：实例启动时原子初始化/读取配置行；本地 G 与 `active_g` 不同，或集群处于 `draining`，实例拒绝启动。同 G 实例滚动升级不产生容量分叉。
3. **运行期门禁**：每次取槽在同一短事务中对配置行执行 `FOR SHARE`，验证 `state='active'` 且本地 G 匹配；配置变更以 `FOR UPDATE` 与其互斥。运行期配置不一致的旧实例不能继续按旧 G 取槽。
4. **变更先排空再切换**：先提交 `draining` 并阻止新取槽；等待旧槽位归零；再原子切换 `active_g`、清除 `pending_g`、递增 epoch 并恢复 active；最后以新 G 启动/滚动重启实例。排空超时可恢复旧配置；中途崩溃会持久停留在 draining，不会自动放行混合容量。
5. **并发测试计划**：§6.22 覆盖双向混合 G 启动拒绝、同 G 实例启动、缩容/扩容期间活跃数上界、draining 中途崩溃恢复、排空超时回滚、运行期配置漂移拒绝及旧 epoch 残留处理。

关键竞态也有明确串行化关系：获取事务的 `FOR SHARE` 与变更事务的 `FOR UPDATE` 互斥；进入 draining 后不再产生新槽位；切换前要求槽位归零。因此旧 G 槽位不会与新 G 槽位并存。Revision 4 所举“旧实例持有 4..15、新实例持有 0..3，突破新 G=4”的反例在本版协议下无法成立。

**R4-1：ACCEPTED / CLOSED。**

## 2. 前序已接受项与回归检查

- Revision 4 已关闭的 R3-1 继续成立：global/principal 槽位使用不同 scope 的部分唯一索引；principal 使用真实 ID；长轮询不依赖 advisory-lock key 或 principal hash。
- Revision 2 的连接池预算与 release 重放返回现状设计未见回退。
- D1–D5、A–G 的既有裁定仍保留；本次变更未发现破坏既有协议语义的新增问题。
- `long_poll_config` 与 `long_poll_slots.config_epoch` 已纳入迁移 007 设计、up/down/up 验收范围及 §11 修正对照表。
- 冻结合同中的长轮询等待上限、短事务轮询与连接预算仍被保留；G 的配置一致性属于对既有全局硬上限的必要补强。

## 3. 实施阶段必须保留的验收条件（非本次设计阻塞）

以下是实现验收要求，不构成本轮 NEEDS REVISION：

- §6.22 目前是**测试计划，不是测试结果**。实施交付必须提供真实 PostgreSQL 多进程原始证据，不能用 SQLite 语义测试替代。
- 必须验证配置初始化并发、配置行锁与取槽竞态、draining/切换各崩溃点、超时恢复，以及活跃槽位全程不超过当时生效 G。
- 运维变更工具必须严格执行文档中的顺序，并对重复执行/中途恢复作幂等处理；不得绕过 draining 直接改写 `active_g`。
- CI 仍为 BLOCKED、PostgreSQL 覆盖仍为 PARTIAL；本次设计 PASS 不改变这些状态，也不代表实现或环境验收 PASS。
- migration 007 的 up→down→up、006 基线核对、所有 C1/C2 原有测试矩阵仍须按方案完整交证据。

## 4. 授权结论

**P0-C 方案设计：PASS。**

**P0-C1 实施：NOT AUTHORIZED（等待用户另行明确批准）。**  
**P0-C2 实施：NOT AUTHORIZED（等待用户另行明确批准）。**  
**Migration 007 / 任何数据库升级：NOT AUTHORIZED。**  
**生产环境变更、生产 scanner 部署、R11、M2-1B、P0-D/E/F、Provider onboarding：NOT AUTHORIZED。**

后续若获准启动，只能按方案先交付 P0-C1 固定 SHA，暂停并接受独立复审；C1 通过不自动授权 C2，C2 仍须单独交付复审。

## 5. 下一步

方案层面的 R4-1 已关闭，无需 Revision 6。等待用户对 P0-C1 实施范围作出明确授权；在授权前保持仓库与环境不变。
